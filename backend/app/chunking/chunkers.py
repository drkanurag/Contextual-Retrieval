"""Configurable chunking framework with exact cursor-tracked provenance and deterministic IDs."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

from app.core.exceptions import UnsupportedFeatureError
from app.core.hashing import create_chunk_id, sha256_text
from app.parsing.parsers import ParsedDocument, ParsedSection
from app.security.guards import detect_prompt_injection


class ChunkingStrategy(StrEnum):
    FIXED_LENGTH = "fixed_length"
    TOKEN_BASED = "token_based"
    SENTENCE_BASED = "sentence_based"
    PARAGRAPH_BASED = "paragraph_based"
    RECURSIVE_CHARACTER = "recursive_character"
    SEMANTIC = "semantic"
    HIERARCHICAL = "hierarchical"
    SLIDING_WINDOW = "sliding_window"
    OVERLAPPING = "overlapping"
    PARENT_CHILD = "parent_child"
    STRUCTURE_AWARE = "structure_aware"
    LATE_CHUNKING = "late_chunking"


@dataclass
class ChunkDraft:
    chunk_id: str
    document_id: str
    document_version: int
    tenant_id: str
    source_id: str
    parent_chunk_id: str | None
    document_title: str
    section_heading: str
    page_number: int
    source_location: str
    character_start: int
    character_end: int
    chunk_position: int
    original_text: str
    token_count: int
    language: str
    content_hash: str
    is_parent_chunk: bool = False
    contains_prompt_injection_signal: bool = False
    extra_meta: dict = field(default_factory=dict)


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9#\"'(])")


def estimate_tokens(text: str) -> int:
    words = text.split()
    if not words:
        return 0
    return max(len(words), len(text) // 4)


def _split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(text.strip()) if p.strip()]
    return parts if parts else ([text.strip()] if text.strip() else [])


def _split_fixed(text: str, size: int, overlap: int) -> list[str]:
    step = max(1, size - overlap)
    out = []
    for i in range(0, len(text), step):
        seg = text[i : i + size].strip()
        if seg:
            out.append(seg)
        if i + size >= len(text):
            break
    return out


def _split_tokens(text: str, max_tokens: int, overlap_tokens: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    step = max(1, max_tokens - overlap_tokens)
    out = []
    for i in range(0, len(words), step):
        seg = " ".join(words[i : i + max_tokens]).strip()
        if seg:
            out.append(seg)
        if i + max_tokens >= len(words):
            break
    return out


def _split_sentences_grouped(text: str, target_chars: int, overlap_chars: int) -> list[str]:
    sents = _split_sentences(text)
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for s in sents:
        if cur and cur_len + len(s) + 1 > target_chars:
            chunks.append(" ".join(cur).strip())
            overlap_buf: list[str] = []
            ol_len = 0
            for prev in reversed(cur):
                if ol_len + len(prev) > overlap_chars:
                    break
                overlap_buf.insert(0, prev)
                ol_len += len(prev) + 1
            cur = overlap_buf
            cur_len = sum(len(x) + 1 for x in cur)
        cur.append(s)
        cur_len += len(s) + 1
    if cur:
        chunks.append(" ".join(cur).strip())
    return chunks


def _split_paragraphs_grouped(text: str, target_chars: int) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for p in paras:
        if cur and cur_len + len(p) + 2 > target_chars:
            chunks.append("\n\n".join(cur).strip())
            cur = []
            cur_len = 0
        # Preserve table header row across split chunks
        if len(p) > target_chars and "|" in p and "\n" in p:
            lines = p.split("\n")
            header = lines[0]
            block = [header]
            blen = len(header)
            for row in lines[1:]:
                if len(block) > 1 and blen + len(row) + 1 > target_chars:
                    chunks.append("\n".join(block))
                    block = [header]
                    blen = len(header)
                block.append(row)
                blen += len(row) + 1
            if len(block) > 1:
                chunks.append("\n".join(block))
            continue
        cur.append(p)
        cur_len += len(p) + 2
    if cur:
        chunks.append("\n\n".join(cur).strip())
    return chunks


def _split_recursive(text: str, target_chars: int, overlap_chars: int) -> list[str]:
    separators = ["\n\n", "\n", ". ", " "]
    if len(text) <= target_chars:
        return [text.strip()] if text.strip() else []
    for sep in separators:
        if sep in text:
            parts = text.split(sep)
            chunks: list[str] = []
            cur = ""
            for p in parts:
                candidate = (cur + sep + p) if cur else p
                if len(candidate) <= target_chars:
                    cur = candidate
                else:
                    if cur.strip():
                        chunks.append(cur.strip())
                    if len(p) > target_chars:
                        chunks.extend(_split_fixed(p, target_chars, overlap_chars))
                        cur = ""
                    else:
                        tail = cur[-overlap_chars:].strip() if overlap_chars > 0 and cur else ""
                        cur = f"{tail}{sep}{p}" if tail else p
            if cur.strip():
                chunks.append(cur.strip())
            return chunks
    return _split_fixed(text, target_chars, overlap_chars)


def _split_semantic(text: str, target_chars: int) -> list[str]:
    sents = _split_sentences(text)
    if len(sents) <= 2:
        return _split_sentences_grouped(text, target_chars, 0)

    def _tokens(s: str) -> set[str]:
        return {w for w in re.findall(r"[a-z0-9_]{3,}", s.lower())}

    chunks: list[str] = []
    cur = [sents[0]]
    cur_len = len(sents[0])
    prev_tok = _tokens(sents[0])
    for s in sents[1:]:
        tok = _tokens(s)
        union = prev_tok | tok
        jaccard = (len(prev_tok & tok) / len(union)) if union else 1.0
        if (cur_len + len(s) > target_chars) or (cur_len >= target_chars * 0.45 and jaccard < 0.08):
            chunks.append(" ".join(cur).strip())
            cur = [s]
            cur_len = len(s)
        else:
            cur.append(s)
            cur_len += len(s) + 1
        prev_tok = tok
    if cur:
        chunks.append(" ".join(cur).strip())
    return chunks


def _chunk_section(section: ParsedSection, strategy: ChunkingStrategy, size: int, overlap: int) -> list[str]:
    text = section.content.strip()
    if not text:
        return []
    if strategy == ChunkingStrategy.FIXED_LENGTH:
        return _split_fixed(text, size, 0)
    if strategy == ChunkingStrategy.SLIDING_WINDOW:
        return _split_fixed(text, size, max(overlap, size // 4))
    if strategy == ChunkingStrategy.OVERLAPPING:
        return _split_fixed(text, size, max(overlap, 32))
    if strategy == ChunkingStrategy.TOKEN_BASED:
        return _split_tokens(text, max(32, size // 5), max(0, overlap // 5))
    if strategy == ChunkingStrategy.SENTENCE_BASED:
        return _split_sentences_grouped(text, size, overlap)
    if strategy == ChunkingStrategy.PARAGRAPH_BASED:
        return _split_paragraphs_grouped(text, size)
    if strategy == ChunkingStrategy.RECURSIVE_CHARACTER:
        return _split_recursive(text, size, overlap)
    if strategy == ChunkingStrategy.SEMANTIC:
        return _split_semantic(text, size)
    if strategy == ChunkingStrategy.HIERARCHICAL:
        return _split_paragraphs_grouped(text, size)
    if strategy == ChunkingStrategy.PARENT_CHILD:
        return _split_sentences_grouped(text, max(160, size // 2), max(24, overlap // 2))
    if strategy == ChunkingStrategy.LATE_CHUNKING:
        # Refuse to silently spoof true token-level late chunking with sentence splitting
        raise UnsupportedFeatureError(
            "True late chunking requires a long-context token-pooling embedding model (e.g., Jina v3 late chunking). "
            "Select another strategy such as 'structure_aware', 'parent_child', or 'semantic'."
        )
    return _split_paragraphs_grouped(text, size)


def chunk_document(
    *,
    parsed: ParsedDocument,
    document_id: str,
    document_version: int,
    tenant_id: str,
    source_id: str,
    strategy: str | ChunkingStrategy = ChunkingStrategy.STRUCTURE_AWARE,
    chunk_size: int = 512,
    chunk_overlap: int = 64,
) -> list[ChunkDraft]:
    """Chunk a parsed document with deterministic IDs, monotonic offsets, and real parent chunks."""
    strat = ChunkingStrategy(strategy) if not isinstance(strategy, ChunkingStrategy) else strategy
    safe_size = max(64, int(chunk_size))
    safe_overlap = max(0, min(int(chunk_overlap), safe_size - 16))

    drafts: list[ChunkDraft] = []
    pos = 0
    full_text = parsed.full_text
    section_cursor = 0

    sections = parsed.sections or [
        ParsedSection(heading="Document Content", level=1, page_number=1, content=full_text, order_index=0)
    ]

    for section in sections:
        sec_text = section.content.strip()
        if not sec_text:
            continue
        sec_start = full_text.find(sec_text[:60], section_cursor)
        if sec_start == -1:
            sec_start = section_cursor
        sec_end = min(len(full_text), sec_start + len(sec_text))
        section_cursor = sec_start

        parent_id: str | None = None
        if strat in (ChunkingStrategy.PARENT_CHILD, ChunkingStrategy.HIERARCHICAL):
            parent_id = create_chunk_id(document_id, document_version, 100000 + section.order_index, sec_text)
            inj_p, _ = detect_prompt_injection(sec_text)
            drafts.append(
                ChunkDraft(
                    chunk_id=parent_id,
                    document_id=document_id,
                    document_version=document_version,
                    tenant_id=tenant_id,
                    source_id=source_id,
                    parent_chunk_id=None,
                    document_title=parsed.title,
                    section_heading=section.heading,
                    page_number=section.page_number,
                    source_location=f"page {section.page_number}, section '{section.heading}', chars {sec_start}-{sec_end} (parent)",
                    character_start=sec_start,
                    character_end=sec_end,
                    chunk_position=pos,
                    original_text=sec_text,
                    token_count=estimate_tokens(sec_text),
                    language=parsed.language,
                    content_hash=sha256_text(sec_text),
                    is_parent_chunk=True,
                    contains_prompt_injection_signal=inj_p,
                    extra_meta={"strategy": strat.value, "role": "parent"},
                )
            )
            pos += 1

        piece_texts = _chunk_section(section, strat, safe_size, safe_overlap)
        local_cursor = 0
        for piece in piece_texts:
            clean = piece.strip()
            if not clean:
                continue
            # Strictly advance within this section's slice to handle repeated paragraphs accurately
            rel_start = sec_text.find(clean, local_cursor)
            if rel_start == -1:
                rel_start = sec_text.find(clean[:40], local_cursor)
            if rel_start == -1:
                rel_start = local_cursor
            char_start = sec_start + rel_start
            char_end = min(sec_end, char_start + len(clean))
            local_cursor = rel_start + max(1, len(clean) - safe_overlap)

            cid = create_chunk_id(document_id, document_version, pos, clean)
            inj_flag, _ = detect_prompt_injection(clean)
            drafts.append(
                ChunkDraft(
                    chunk_id=cid,
                    document_id=document_id,
                    document_version=document_version,
                    tenant_id=tenant_id,
                    source_id=source_id,
                    parent_chunk_id=parent_id,
                    document_title=parsed.title,
                    section_heading=section.heading,
                    page_number=section.page_number,
                    source_location=f"page {section.page_number}, section '{section.heading}', chars {char_start}-{char_end}",
                    character_start=char_start,
                    character_end=char_end,
                    chunk_position=pos,
                    original_text=clean,
                    token_count=estimate_tokens(clean),
                    language=parsed.language,
                    content_hash=sha256_text(clean),
                    is_parent_chunk=False,
                    contains_prompt_injection_signal=inj_flag,
                    extra_meta={"strategy": strat.value, "role": "child" if parent_id else "leaf"},
                )
            )
            pos += 1

        section_cursor = max(section_cursor, sec_end)

    return drafts

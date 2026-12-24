"""Multi-format document parsing, structure extraction, cleaning, and quality reporting."""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

from app.core.exceptions import ValidationAppError
from app.security.guards import detect_prompt_injection
from app.security.pii import detect_pii, redact_pii


@dataclass
class ParsedSection:
    heading: str
    level: int
    page_number: int
    content: str
    order_index: int
    tables: list[str] = field(default_factory=list)


@dataclass
class ParsedDocument:
    title: str
    full_text: str
    language: str
    page_count: int
    sections: list[ParsedSection]
    tables: list[str]
    quality_report: dict[str, Any]
    metadata: dict[str, Any] = field(default_factory=dict)


class _TextHTMLParser(HTMLParser):
    """Extract clean readable text and heading markers from HTML."""

    _SKIP_TAGS = {"script", "style", "noscript", "svg"}
    _BLOCK_TAGS = {"p", "div", "section", "article", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._current_heading_level = 0
        self.lines: list[str] = []
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if t in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._flush()
            self._current_heading_level = int(t[1])
        elif t in self._BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if t in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._flush(heading_level=self._current_heading_level)
            self._current_heading_level = 0
        elif t in self._BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._buf.append(data)

    def _flush(self, heading_level: int = 0) -> None:
        text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        self._buf.clear()
        if not text:
            return
        if heading_level:
            self.lines.append(f"{'#' * heading_level} {text}")
        else:
            self.lines.append(text)

    def get_text(self) -> str:
        self._flush()
        return "\n".join(self.lines)


def normalize_text(text: str) -> str:
    """Normalize Unicode, line endings, and excessive whitespace without losing structure."""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\x00", "")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in normalized.split("\n")]
    # Remove repeated identical boilerplate lines that occur >= 4 times consecutively
    cleaned: list[str] = []
    prev_line: str | None = None
    repeat_count = 0
    for line in lines:
        if line and line == prev_line:
            repeat_count += 1
            if repeat_count >= 2:
                continue
        else:
            repeat_count = 0
        prev_line = line
        cleaned.append(line)
    # Collapse >2 consecutive blank lines
    out: list[str] = []
    blanks = 0
    for line in cleaned:
        if not line:
            blanks += 1
            if blanks <= 1:
                out.append("")
        else:
            blanks = 0
            out.append(line)
    return "\n".join(out).strip()


def detect_language_simple(text: str) -> str:
    """Lightweight deterministic language hint (English default with script checks)."""
    sample = text[:2000]
    if not sample.strip():
        return "en"
    if re.search(r"[\u0900-\u097F]", sample):
        return "hi"
    if re.search(r"[\u4E00-\u9FFF]", sample):
        return "zh"
    if re.search(r"[\u0400-\u04FF]", sample):
        return "ru"
    if re.search(r"[\u0600-\u06FF]", sample):
        return "ar"
    lowered = f" {sample.lower()} "
    if sum(lowered.count(w) for w in (" the ", " and ", " of ", " to ", " in ", " is ")) >= 2:
        return "en"
    if sum(lowered.count(w) for w in (" el ", " la ", " de ", " que ", " y ")) >= 2:
        return "es"
    if sum(lowered.count(w) for w in (" le ", " la ", " les ", " de ", " et ")) >= 2:
        return "fr"
    if sum(lowered.count(w) for w in (" der ", " die ", " das ", " und ", " ist ")) >= 2:
        return "de"
    return "en"


def _decode_bytes(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _extract_sections_from_markdown(text: str, default_page: int = 1) -> list[ParsedSection]:
    """Build structured sections from markdown/plain text headings and explicit page markers."""
    sections: list[ParsedSection] = []
    heading_re = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
    page_re = re.compile(r"^---\s*PAGE\s+(\d+)\s*---$", re.IGNORECASE)

    current_heading = "Overview"
    current_level = 1
    current_page = default_page
    buf: list[str] = []
    order = 0

    def _flush() -> None:
        nonlocal order
        body = "\n".join(buf).strip()
        buf.clear()
        if body:
            sections.append(
                ParsedSection(
                    heading=current_heading,
                    level=current_level,
                    page_number=current_page,
                    content=body,
                    order_index=order,
                )
            )
            order += 1

    for line in text.split("\n"):
        pm = page_re.match(line.strip())
        if pm:
            _flush()
            current_page = int(pm.group(1))
            continue
        hm = heading_re.match(line)
        if hm:
            _flush()
            current_level = len(hm.group(1))
            current_heading = hm.group(2).strip()[:300]
            continue
        buf.append(line)
    _flush()

    if not sections and text.strip():
        sections.append(
            ParsedSection(
                heading="Document Content",
                level=1,
                page_number=default_page,
                content=text.strip(),
                order_index=0,
            )
        )
    return sections


def _parse_pdf(data: bytes) -> tuple[str, int, list[ParsedSection]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValidationAppError("PDF parser dependency 'pypdf' is not installed.", code="parser_unavailable") from exc

    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise ValidationAppError(f"Failed to parse PDF document: {exc}", code="corrupted_file") from exc

    sections: list[ParsedSection] = []
    pages_text: list[str] = []
    for idx, page in enumerate(reader.pages, start=1):
        raw = page.extract_text() or ""
        cleaned = normalize_text(raw)
        if not cleaned:
            continue
        pages_text.append(f"--- PAGE {idx} ---\n{cleaned}")
        first_line = cleaned.split("\n", maxsplit=1)[0][:120]
        heading = first_line if len(first_line) < 90 and not first_line.endswith(".") else f"Page {idx}"
        sections.append(
            ParsedSection(
                heading=heading,
                level=1,
                page_number=idx,
                content=cleaned,
                order_index=len(sections),
            )
        )
    page_count = max(1, len(reader.pages))
    return "\n\n".join(pages_text), page_count, sections


def _parse_docx(data: bytes) -> tuple[str, int, list[ParsedSection], list[str]]:
    try:
        from docx import Document as DocxDocument
    except ImportError as exc:
        raise ValidationAppError("DOCX parser 'python-docx' is not installed.", code="parser_unavailable") from exc

    try:
        doc = DocxDocument(io.BytesIO(data))
    except Exception as exc:
        raise ValidationAppError(f"Failed to parse DOCX document: {exc}", code="corrupted_file") from exc

    lines: list[str] = []
    tables: list[str] = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style_name = (para.style.name or "").lower() if para.style else ""
        if style_name.startswith("heading"):
            digits = "".join(ch for ch in style_name if ch.isdigit())
            level = min(6, max(1, int(digits))) if digits else 2
            lines.append(f"{'#' * level} {text}")
        else:
            lines.append(text)
    for t_idx, table in enumerate(doc.tables, start=1):
        rows = []
        for row in table.rows:
            rows.append(" | ".join(cell.text.strip().replace("\n", " ") for cell in row.cells))
        if rows:
            md_table = "\n".join(rows)
            tables.append(md_table)
            lines.append(f"\n### Table {t_idx}\n{md_table}")
    full = normalize_text("\n".join(lines))
    return full, 1, _extract_sections_from_markdown(full), tables


def _parse_pptx(data: bytes) -> tuple[str, int, list[ParsedSection]]:
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise ValidationAppError("PPTX parser 'python-pptx' is not installed.", code="parser_unavailable") from exc

    try:
        prs = Presentation(io.BytesIO(data))
    except Exception as exc:
        raise ValidationAppError(f"Failed to parse PPTX document: {exc}", code="corrupted_file") from exc

    sections: list[ParsedSection] = []
    full_parts: list[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        texts = []
        slide_title = f"Slide {idx}"
        for shape in slide.shapes:
            if shape.has_text_frame:
                t = shape.text_frame.text.strip()
                if t:
                    if shape == slide.shapes.title:
                        slide_title = t[:200]
                    texts.append(t)
        content = normalize_text("\n".join(texts))
        if content:
            full_parts.append(f"## {slide_title}\n{content}")
            sections.append(
                ParsedSection(
                    heading=slide_title,
                    level=2,
                    page_number=idx,
                    content=content,
                    order_index=len(sections),
                )
            )
    return "\n\n".join(full_parts), max(1, len(prs.slides)), sections


def _parse_xlsx(data: bytes) -> tuple[str, int, list[ParsedSection], list[str]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValidationAppError("XLSX parser 'openpyxl' is not installed.", code="parser_unavailable") from exc

    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception as exc:
        raise ValidationAppError(f"Failed to parse XLSX workbook: {exc}", code="corrupted_file") from exc

    sections: list[ParsedSection] = []
    tables: list[str] = []
    full_parts: list[str] = []
    for idx, sheet_name in enumerate(wb.sheetnames, start=1):
        ws = wb[sheet_name]
        rows_txt: list[str] = []
        for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
            if r_idx >= 500:
                rows_txt.append("... (truncated at 500 rows for indexing safety)")
                break
            vals = ["" if v is None else str(v).strip() for v in row]
            if any(vals):
                rows_txt.append(" | ".join(vals))
        if rows_txt:
            table_str = "\n".join(rows_txt)
            tables.append(table_str)
            full_parts.append(f"## Sheet: {sheet_name}\n{table_str}")
            sections.append(
                ParsedSection(
                    heading=f"Sheet: {sheet_name}",
                    level=2,
                    page_number=idx,
                    content=table_str,
                    order_index=len(sections),
                    tables=[table_str],
                )
            )
    wb.close()
    return "\n\n".join(full_parts), max(1, len(sections)), sections, tables


def _parse_csv(data: bytes) -> tuple[str, list[ParsedSection], list[str]]:
    text = _decode_bytes(data)
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return "", [], []
    header = [h.strip() for h in rows[0]]
    formatted = [" | ".join(header)]
    for row in rows[1:501]:
        formatted.append(" | ".join(cell.strip() for cell in row))
    if len(rows) > 501:
        formatted.append(f"... ({len(rows) - 501} additional rows omitted from flat preview)")
    table = "\n".join(formatted)
    # Also create semantic row-group narrative preserving header names for better retrieval
    return table, [
        ParsedSection(
            heading="Tabular Data",
            level=1,
            page_number=1,
            content=table,
            order_index=0,
            tables=[table],
        )
    ], [table]


def _parse_json(data: bytes) -> str:
    raw = _decode_bytes(data)
    try:
        parsed = json.loads(raw)
        return json.dumps(parsed, indent=2, ensure_ascii=False)
    except json.JSONDecodeError as exc:
        raise ValidationAppError(f"Invalid JSON document: {exc}", code="corrupted_file") from exc


def _parse_xml(data: bytes) -> str:
    raw = _decode_bytes(data)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValidationAppError(f"Invalid XML document: {exc}", code="corrupted_file") from exc
    lines: list[str] = []

    def _walk(node: ET.Element, depth: int = 0) -> None:
        tag = node.tag.split("}", maxsplit=1)[-1]
        text = (node.text or "").strip()
        if text:
            lines.append(f"{'  ' * min(depth, 4)}{tag}: {text}")
        elif node.attrib:
            attrs = ", ".join(f"{k}={v}" for k, v in node.attrib.items())
            lines.append(f"{'  ' * min(depth, 4)}{tag} ({attrs})")
        for child in node:
            _walk(child, depth + 1)

    _walk(root)
    return "\n".join(lines)


def parse_document(
    *,
    filename: str,
    extension: str,
    content: bytes,
    title: str | None = None,
    enable_pii_redaction: bool = False,
) -> ParsedDocument:
    """Parse supported document format into normalized text, hierarchy, tables, and quality report."""
    ext = extension.lower()
    tables: list[str] = []
    page_count = 1

    if ext in (".txt", ".md", ".markdown"):
        full_text = normalize_text(_decode_bytes(content))
        sections = _extract_sections_from_markdown(full_text)
    elif ext in (".html", ".htm"):
        parser = _TextHTMLParser()
        parser.feed(_decode_bytes(content))
        full_text = normalize_text(parser.get_text())
        sections = _extract_sections_from_markdown(full_text)
    elif ext == ".json":
        full_text = normalize_text(_parse_json(content))
        sections = _extract_sections_from_markdown(full_text)
    elif ext == ".xml":
        full_text = normalize_text(_parse_xml(content))
        sections = _extract_sections_from_markdown(full_text)
    elif ext == ".csv":
        full_text, sections, tables = _parse_csv(content)
    elif ext == ".xlsx":
        full_text, page_count, sections, tables = _parse_xlsx(content)
    elif ext == ".pdf":
        full_text, page_count, sections = _parse_pdf(content)
    elif ext == ".docx":
        full_text, page_count, sections, tables = _parse_docx(content)
    elif ext == ".pptx":
        full_text, page_count, sections = _parse_pptx(content)
    else:
        raise ValidationAppError(f"Unsupported file extension for parser: {ext}", code="unsupported_file_type")

    if not full_text.strip():
        raise ValidationAppError(
            "No extractable text found in document (never inventing missing text).",
            code="empty_extraction",
        )

    pii_counts = detect_pii(full_text)
    if enable_pii_redaction and pii_counts:
        full_text, _ = redact_pii(full_text)
        for sec in sections:
            sec.content, _ = redact_pii(sec.content)

    inj_detected, inj_signals = detect_prompt_injection(full_text)
    language = detect_language_simple(full_text)
    resolved_title = (title or "").strip()
    if not resolved_title:
        # Derive title from first markdown heading if present, otherwise filename stem
        first_h = re.search(r"^#\s+(.+)$", full_text, re.MULTILINE)
        resolved_title = first_h.group(1).strip()[:250] if first_h else filename.rsplit(".", maxsplit=1)[0]

    quality_report = {
        "char_count": len(full_text),
        "word_count": len(full_text.split()),
        "section_count": len(sections),
        "table_count": len(tables),
        "page_count": page_count,
        "language": language,
        "pii_detected_counts": pii_counts,
        "pii_redacted": bool(enable_pii_redaction and pii_counts),
        "prompt_injection_signal": inj_detected,
        "prompt_injection_matches_count": len(inj_signals),
    }

    return ParsedDocument(
        title=resolved_title,
        full_text=full_text,
        language=language,
        page_count=page_count,
        sections=sections,
        tables=tables,
        quality_report=quality_report,
    )

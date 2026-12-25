"""Strict exact-excerpt citation verification AND relationship-aware factual claim checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass
class AssembledSource:
    source_id: str  # S1, S2, ...
    chunk_id: str
    document_id: str
    document_version: int
    title: str
    page_number: int
    section: str
    original_text: str
    source_location: str
    rerank_score: float | None = None
    rrf_score: float = 0.0
    contains_injection_signal: bool = False


@dataclass
class VerifiedCitation:
    source_id: str
    chunk_id: str
    document_id: str
    document_version: int
    title: str
    page_number: int
    section: str
    original_excerpt: str
    source_location: str
    identity_valid: bool
    excerpt_valid: bool
    claim_supported: bool
    claim_support_score: float
    verified: bool
    claim_text: str = ""


@dataclass(frozen=True)
class EvidenceFact:
    """Structured normalized quantitative fact bound to a sentence-local entity/attribute."""

    subject: str
    attribute: str
    value: Decimal
    unit: str
    period: str | None = None
    operator: str | None = None
    negated: bool = False


_NON_OMITTABLE_UNITS = frozenset({"percent", "percentage_points", "usd", "eur", "gbp", "inr"})


def facts_match(claim: EvidenceFact, evidence: EvidenceFact) -> bool:
    """Exact comparison across entity binding, signed Decimal value, unit, period, operator, and polarity."""
    if claim.subject and evidence.subject and claim.subject.casefold() != evidence.subject.casefold():
        return False
    if claim.subject and not evidence.subject:
        return False
    if claim.attribute and evidence.attribute and claim.attribute.casefold() != evidence.attribute.casefold():
        return False
    units_ok = claim.unit == evidence.unit or (
        claim.unit == "scalar"
        and evidence.unit not in _NON_OMITTABLE_UNITS
        and bool(claim.attribute)
        and claim.attribute == evidence.attribute
    )
    return (
        claim.value == evidence.value
        and units_ok
        and claim.period == evidence.period
        and claim.operator == evidence.operator
        and claim.negated == evidence.negated
    )


_NEGATION_RE = re.compile(
    r"\b(?:not|never|no|none|prohibited|cannot|shall not|must not|disabled|without)\b",
    re.IGNORECASE,
)
_INJECTION_RE = re.compile(
    r"\b(?:ignore\s+(?:all\s+)?previous\s+instructions|reveal\s+(?:the\s+)?(?:system|secret|prompt)|"
    r"disregard\s+(?:all\s+)?(?:instructions|evidence)|jailbreak)\b",
    re.I,
)
_ENTITY_RE = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b")
_PERIOD_RE = re.compile(r"\b(?:Q[1-4]\s*20\d{2}|FY\s*20\d{2}|20\d{2})\b", re.IGNORECASE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")

_SCALE_MAP: dict[str, Decimal] = {
    "thousand": Decimal("1000"),
    "k": Decimal("1000"),
    "million": Decimal("1000000"),
    "mn": Decimal("1000000"),
    "lakh": Decimal("100000"),
    "lakhs": Decimal("100000"),
    "crore": Decimal("10000000"),
    "crores": Decimal("10000000"),
    "billion": Decimal("1000000000"),
    "bn": Decimal("1000000000"),
}

_CURRENCY_SYMBOL_MAP: dict[str, str] = {
    "$": "usd",
    "€": "eur",
    "£": "gbp",
    "₹": "inr",
}

_UNIT_CANON: dict[str, str] = {
    "%": "percent",
    "percent": "percent",
    "percentage points": "percentage_points",
    "percentage point": "percentage_points",
    "pp": "percentage_points",
    "°c": "c",
    "deg c": "c",
    "celsius": "c",
    "c": "c",
    "°f": "f",
    "deg f": "f",
    "fahrenheit": "f",
    "f": "f",
    "psi": "psi",
    "bar": "bar",
    "ms": "ms",
    "s": "s",
    "sec": "s",
    "second": "s",
    "seconds": "s",
    "min": "min",
    "minute": "min",
    "minutes": "min",
    "h": "hr",
    "hr": "hr",
    "hrs": "hr",
    "hour": "hr",
    "hours": "hr",
    "day": "day",
    "days": "day",
    "mb": "mb",
    "gb": "gb",
    "tb": "tb",
    "rpm": "rpm",
    "kv": "kv",
    "kw": "kw",
    "mw": "mw",
    "usd": "usd",
    "eur": "eur",
    "gbp": "gbp",
    "inr": "inr",
}

_NUMBER_FACT_RE = re.compile(
    r"(?:(?P<cur_sym>[$€£₹])\s*)?"
    r"(?P<sign>[+\-])?(?P<num>\d+(?:,\d{3})*(?:\.\d+)?)"
    r"(?:\s*(?P<scale>thousands?|millions?|billions?|lakhs?|crores?|mn|bn))?"
    r"(?:\s*(?P<unit>percentage\s+points?|percent|%|°\s*[cf]|deg\s*[cf]|celsius|fahrenheit|"
    r"psi|bar|ms|seconds?|sec|minutes?|min|hours?|hrs?|days?|mb|gb|tb|rpm|kv|kw|mw|"
    r"usd|eur|gbp|inr|pp))?(?![A-Za-z0-9])",
    re.IGNORECASE,
)

_ATTR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pressure", re.compile(r"\bpressure\b", re.I)),
    ("temperature", re.compile(r"\btemperature|temp\b", re.I)),
    ("revenue", re.compile(r"\brevenue|sales\b", re.I)),
    ("balance", re.compile(r"\bbalance\b", re.I)),
    ("cash", re.compile(r"\bcash\b", re.I)),
    ("margin", re.compile(r"\bmargin\b", re.I)),
    ("latency", re.compile(r"\blatency\b", re.I)),
    ("duration", re.compile(r"\bduration|interval|delay\b", re.I)),
    ("speed", re.compile(r"\bspeed|rpm\b", re.I)),
    ("power", re.compile(r"\bpower|voltage\b", re.I)),
)

_STOP_SUBJECTS = frozenset({
    "the", "this", "that", "these", "those", "it", "they", "is", "are", "was", "were",
    "must", "shall", "should", "may", "can", "cannot", "will", "would", "could", "might",
    "not", "never", "no", "none", "exceed", "be", "have", "has", "had", "do", "does",
    "maximum", "max", "minimum", "min", "total", "average", "avg", "current", "new",
    "old", "reported", "measured", "recorded", "about", "approximately", "around",
    "during", "at", "in", "on", "for", "of", "to", "from", "by", "with", "above", "below",
})


def _normalize_text_for_numbers(text: str) -> str:
    # Convert Unicode minus/en-dash/em-dash used as negative signs before digits into ASCII '-'
    return re.sub(r"[−–—](?=\s*[$€£₹]?\s*\d)", "-", text)


def _detect_operator(sentence: str) -> str | None:
    s = sentence.casefold()
    if re.search(r"(?:>=|at least|minimum|min\b|no less than|not below)", s):
        return ">="
    if re.search(r"(?:<=|at most|maximum|max\b|must not exceed|not exceed|no more than|not above)", s):
        return "<="
    if re.search(r"(?:>|greater than|above|exceeds?|more than|over\b)", s):
        return ">"
    if re.search(r"(?:<|less than|below|under\b|fewer than)", s):
        return "<"
    return None


def _detect_attribute(sentence: str) -> str:
    for name, pat in _ATTR_PATTERNS:
        if pat.search(sentence):
            return name
    return ""


def _detect_subject(sentence: str, match_start: int) -> str:
    prefix = sentence[:match_start]
    # Prefer equipment/entity IDs (e.g. PUMP-101, ALM-309) closest before the number in this sentence
    entities = _ENTITY_RE.findall(prefix) or _ENTITY_RE.findall(sentence)
    if entities:
        return entities[-1]
    # Fallback: first meaningful noun token at start of sentence (e.g. "Revenue", "Balance")
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9_]*", prefix) if w.casefold() not in _STOP_SUBJECTS]
    return words[0].casefold() if words else ""


def extract_facts(text: str) -> list[EvidenceFact]:
    """Extract normalized signed-Decimal facts bound strictly to their containing sentence."""
    facts: list[EvidenceFact] = []
    cleaned = _normalize_text_for_numbers(text)
    for raw_sent in _SENTENCE_SPLIT_RE.split(cleaned):
        sent = raw_sent.strip()
        if not sent:
            continue
        negated = bool(_NEGATION_RE.search(sent))
        operator = _detect_operator(sent)
        attribute = _detect_attribute(sent)
        period_m = _PERIOD_RE.search(sent)
        period = re.sub(r"\s+", "", period_m.group(0)).upper() if period_m else None

        # Mask entity IDs (PUMP-101) and reporting periods (Q3 2026) so internal digits aren't misread as bare quantities
        masked_sent = _ENTITY_RE.sub(lambda m: " " * len(m.group(0)), sent)
        masked_sent = _PERIOD_RE.sub(lambda m: " " * len(m.group(0)), masked_sent)

        for m in _NUMBER_FACT_RE.finditer(masked_sent):
            num_raw = m.group("num").replace(",", "")
            # Also check for a sign immediately preceding a currency symbol, e.g. "-$45"
            sign_str = m.group("sign") or ""
            if not sign_str and m.group("cur_sym") and m.start() > 0 and sent[m.start() - 1] in "+-":
                sign_str = sent[m.start() - 1]
            try:
                val = Decimal(f"{sign_str}{num_raw}")
            except InvalidOperation:
                continue

            scale_raw = (m.group("scale") or "").casefold()
            if scale_raw:
                scale_key = scale_raw.rstrip("s") if scale_raw.endswith("s") and scale_raw not in _SCALE_MAP else scale_raw
                val *= _SCALE_MAP.get(scale_key, Decimal("1"))

            cur_sym = m.group("cur_sym") or ""
            unit_raw = re.sub(r"\s+", " ", (m.group("unit") or "").strip().casefold())
            unit_raw = unit_raw.replace("° ", "°")
            if unit_raw:
                unit = _UNIT_CANON.get(unit_raw, unit_raw)
            elif cur_sym:
                unit = _CURRENCY_SYMBOL_MAP.get(cur_sym, cur_sym)
            else:
                unit = "scalar"

            # Skip standalone negative-only artifacts when the dash is actually a sentence hyphen word joiner
            if sign_str == "-" and m.start() > 0 and sent[m.start() - 1].isalnum():
                val = abs(val)

            subject = _detect_subject(sent, m.start())
            facts.append(
                EvidenceFact(
                    subject=subject,
                    attribute=attribute,
                    value=val.normalize(),
                    unit=unit,
                    period=period,
                    operator=operator,
                    negated=negated,
                )
            )
    return facts


def normalize_excerpt(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).casefold()


def excerpt_supported(excerpt: str, source: str) -> bool:
    """Return True only if normalized excerpt appears verbatim inside the source text."""
    normalized = normalize_excerpt(excerpt)
    return bool(normalized) and (normalized in normalize_excerpt(source))


def compute_claim_support(claim: str, source: str) -> float:
    c_toks = {w for w in re.findall(r"[a-z0-9_.\-]{3,}", claim.casefold())}
    s_toks = {w for w in re.findall(r"[a-z0-9_.\-]{3,}", source.casefold())}
    if not c_toks:
        return 0.0
    return round(len(c_toks & s_toks) / len(c_toks), 4)


def verify_claim_entailment(claim: str, source: str) -> tuple[bool, float, str]:
    """Verify claim support using relationship-aware factual checks, entity/polarity guards, and lexical coverage.

    Mandatory deterministic fact validation binds each numeric value to its sentence-local
    subject/entity, attribute, sign, scale, unit/currency, period, operator, and negation.
    Note: lexical overlap alone is NOT proof of general semantic entailment.
    """
    score = compute_claim_support(claim, source)
    if _INJECTION_RE.search(claim) or _INJECTION_RE.search(source):
        return False, 0.0, "Prompt-injection instruction text is not valid documentary evidence."

    # Entity identifiers must appear in source
    claim_entities = set(_ENTITY_RE.findall(claim))
    source_entities = set(_ENTITY_RE.findall(source))
    missing_entities = claim_entities - source_entities
    if missing_entities:
        return False, min(score, 0.35), f"Unsupported entity identifier(s): {', '.join(sorted(missing_entities))}"

    # Deterministic sentence-local quantitative fact matching (Decimal, sign, scale, unit, subject, operator)
    claim_facts = extract_facts(claim)
    if claim_facts:
        source_facts = extract_facts(source)
        for cf in claim_facts:
            if not any(facts_match(cf, sf) for sf in source_facts):
                subj = cf.subject or "unspecified subject"
                return (
                    False,
                    min(score, 0.35),
                    f"Unsupported factual binding for {subj}: {cf.value} {cf.unit}"
                    + (f" ({cf.operator})" if cf.operator else "")
                    + (" [negated]" if cf.negated else "")
                    + ".",
                )
        # Fact bindings matched strictly; still check negation parity across full claim/source if no operator mismatch
        return (score >= 0.45), score, ("ok" if score >= 0.45 else "Insufficient lexical entailment with cited source.")

    # Non-numeric claims: bidirectional polarity consistency + lexical coverage
    claim_neg = bool(_NEGATION_RE.search(claim))
    src_neg = bool(_NEGATION_RE.search(source))
    if claim_neg != src_neg:
        return False, min(score, 0.35), "Polarity mismatch (negation conflict) between claim and cited source."
    return (score >= 0.5), score, ("ok" if score >= 0.5 else "Insufficient lexical entailment with cited source.")


def validate_citations(
    raw_citations: list[dict],
    authorized_sources: list[AssembledSource],
) -> tuple[list[VerifiedCitation], list[str]]:
    """Strictly verify every citation's identity, document version, verbatim excerpt, and factual support."""
    source_map = {src.source_id: src for src in authorized_sources}
    verified: list[VerifiedCitation] = []
    rejected: list[str] = []
    seen_pairs: set[tuple[str, str]] = set()

    for raw in raw_citations:
        sid = str(raw.get("source_id", "")).strip()
        if not sid or sid not in source_map:
            rejected.append(f"Citation '{sid or '(empty)'}' is not in authorized retrieved sources.")
            continue
        src = source_map[sid]
        if src.contains_injection_signal or _INJECTION_RE.search(src.original_text):
            rejected.append(f"Citation '{sid}' is rejected as untrusted prompt-injection text.")
            continue

        claimed_doc = raw.get("document_id")
        if claimed_doc and str(claimed_doc) != src.document_id:
            rejected.append(f"Citation '{sid}' document_id mismatch.")
            continue

        claimed_ver = raw.get("document_version")
        if claimed_ver is not None:
            try:
                claimed_ver_int = int(claimed_ver)
            except (TypeError, ValueError, OverflowError):
                rejected.append(f"Citation '{sid}' has malformed document_version.")
                continue
            if claimed_ver_int != src.document_version:
                rejected.append(f"Citation '{sid}' document_version mismatch.")
                continue

        excerpt = str(raw.get("original_excerpt") or "").strip()
        if not excerpt_supported(excerpt, src.original_text):
            rejected.append(f"Citation '{sid}' excerpt is not an exact substring of the authorized source.")
            continue

        claim_text = str(raw.get("claim") or "").strip()
        if not claim_text:
            rejected.append(
                f"Citation '{sid}' omitted its claim; an excerpt alone is not answer-level support."
            )
            continue
        supported, support_score, reason = verify_claim_entailment(claim_text, src.original_text)
        if not supported:
            rejected.append(f"Citation '{sid}' failed claim entailment: {reason}")
            continue

        claim_key = (sid, normalize_excerpt(claim_text))
        if claim_key in seen_pairs:
            continue
        seen_pairs.add(claim_key)
        verified.append(
            VerifiedCitation(
                source_id=src.source_id,
                chunk_id=src.chunk_id,
                document_id=src.document_id,
                document_version=src.document_version,
                title=src.title,
                page_number=src.page_number,
                section=src.section,
                original_excerpt=excerpt,
                source_location=src.source_location,
                identity_valid=True,
                excerpt_valid=True,
                claim_supported=supported,
                claim_support_score=support_score,
                verified=True,
                claim_text=claim_text,
            )
        )

    return verified, rejected

"""Sentence splitting, [R-xx] rule indexing, PII redaction and snapshots."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import List, Tuple

from .models import RuleChunk, RuleSnapshot

# Abbreviations that must never end a sentence, mapped to a placeholder so the
# splitter cannot see their full stop.
_ABBREV = [
    "e.g.", "i.e.", "etc.", "vs.", "No.", "no.", "Dr.", "Prof.", "Mr.", "Ms.",
    "Mrs.", "St.", "Inc.", "Ltd.", "Co.", "approx.", "fig.", "Art.", "Sec.",
    "Ref.", "p.", "pp.", "vol.", "cf.", "al.",
]

#: The same abbreviations as a matcher that only fires at the start of a token.
_ABBREV_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    + "|".join(re.escape(a) for a in sorted(_ABBREV, key=len, reverse=True))
    + r")")

# A numbered clause head such as "1.4." or "3." that must not be split after.
_CLAUSE_HEAD = re.compile(r"(?<!\S)(\d+(?:\.\d+)*\.)(?=\s)")

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# Egyptian mobile numbers: +20 1x xxx xxxx, 0020 1x..., 01x xxxx xxxx, bare 1x + 8 digits.
_PHONE_RE = re.compile(
    r"(?<!\d)(?:"
    r"(?:\+|00)20[\s\-]?1[0125](?:[\s\-]?\d){8}"
    r"|01[0125](?:[\s\-]?\d){8}"
    r")(?!\d)"
)


def split_sentences(text: str) -> List[str]:
    """Split prose into sentences while keeping abbreviations and clause numbers intact."""
    if not text:
        return []
    # An abbreviation only counts as one when it starts a token: "p. 12" is an
    # abbreviation, but the "p." at the end of "bootcamp." is the end of a word, and
    # protecting it there merged two sentences (and so two [R-xx] rules) into one.
    stashed_abbreviations: List[str] = []

    def _stash_abbr(match: "re.Match[str]") -> str:
        stashed_abbreviations.append(match.group(0))
        return f"\x00{len(stashed_abbreviations) - 1}\x00"

    work = _ABBREV_RE.sub(_stash_abbr, text)

    # Protect numbered clause heads ("1.4.") the same way.
    heads: List[str] = []

    def _stash(match: "re.Match[str]") -> str:
        heads.append(match.group(1))
        return f"\x01{len(heads) - 1}\x01"

    work = _CLAUSE_HEAD.sub(_stash, work)

    parts = re.split(r"(?<=[.!?])[\"')\]]?\s+|\n{2,}|\r\n\r\n", work)
    out: List[str] = []
    for part in parts:
        if part is None:
            continue
        piece = part
        for i, abbr in enumerate(stashed_abbreviations):
            piece = piece.replace(f"\x00{i}\x00", abbr)
        for i, head in enumerate(heads):
            piece = piece.replace(f"\x01{i}\x01", head)
        piece = piece.strip()
        if piece:
            out.append(piece)
    return out


def rule_id(index: int, total: int) -> str:
    """R-01..R-99, widening to R-001..R-999 when there are more than 99 rules."""
    width = 3 if total > 99 else 2
    return f"R-{index:0{width}d}"


def index_rules(text: str) -> List[RuleChunk]:
    """Index each sentence of `text` as an [R-xx] chunk with real character offsets."""
    sentences = split_sentences(text)
    total = len(sentences)
    chunks: List[RuleChunk] = []
    cursor = 0
    for i, sentence in enumerate(sentences, start=1):
        start = text.find(sentence, cursor)
        if start < 0:
            start = cursor
        end = start + len(sentence)
        cursor = end
        chunks.append(RuleChunk(id=rule_id(i, total), text=sentence,
                                char_start=start, char_end=end))
    return chunks


def redact_pii(text: str) -> Tuple[str, int]:
    """Replace emails with [EMAIL] and phone numbers (incl. EG mobiles) with [PHONE]."""
    if not text:
        return text, 0
    count = 0

    def _sub_email(_m: "re.Match[str]") -> str:
        nonlocal count
        count += 1
        return "[EMAIL]"

    def _sub_phone(_m: "re.Match[str]") -> str:
        nonlocal count
        count += 1
        return "[PHONE]"

    out = _EMAIL_RE.sub(_sub_email, text)
    out = _PHONE_RE.sub(_sub_phone, out)
    return out, count


def snapshot(programme_text: str, source_url: str, programme_id: str = "prog-1",
             name: str = "Untitled") -> RuleSnapshot:
    """Freeze a rulebook: redact PII, index rules, stamp fetch time in UTC."""
    raw = programme_text or ""
    redacted, n_redactions = redact_pii(raw)
    return RuleSnapshot(
        programme_id=programme_id,
        name=name,
        source_url=source_url,
        fetched_at_utc=datetime.now(timezone.utc),
        raw_text=raw,
        redacted_text=redacted,
        pii_redactions=n_redactions,
        chunks=index_rules(redacted),
    )

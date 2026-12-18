"""THRESHOLD=0.60 citation verifier.

A quote passes when it is anchored to a real [R-xx] chunk AND either the
overlap ratio clears 0.60 or it appears verbatim (>=15 normalised chars) inside
that chunk. Long rules quoted as a short clause therefore pass; a fabricated
quote, or a wrong chunk id, still fails visibly.
"""
from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Dict, List, Mapping, Tuple

THRESHOLD = 0.60
MIN_VERBATIM_CHARS = 15


def norm(text: str) -> str:
    """Lowercase and collapse all whitespace so formatting differences do not count."""
    return " ".join(str(text or "").lower().split())


def overlap_ratio(quote: str, source: str) -> float:
    """SequenceMatcher ratio on normalised lowercase text."""
    a, b = norm(quote), norm(source)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


@dataclass
class VerifiedItem:
    item: Any
    quote_id: str
    verbatim_quote: str
    verified: bool
    ratio: float
    reason: str

    @property
    def id(self) -> str:
        return str(_get(self.item, "id", "?"))

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "quote_id": self.quote_id,
                "verbatim_quote": self.verbatim_quote,
                "verified": self.verified, "ratio": round(self.ratio, 4),
                "reason": self.reason}


def _get(item: Any, key: str, default: Any = None) -> Any:
    if isinstance(item, Mapping):
        return item.get(key, default)
    return getattr(item, key, default)


def verify_item(item: Any, source_map: Mapping[str, str]) -> VerifiedItem:
    """Verify one extracted requirement/hard rule against its claimed chunk."""
    quote_id = str(_get(item, "quote_id", "") or "").strip()
    verbatim = str(_get(item, "verbatim_quote", "") or "").strip()

    if not quote_id or quote_id.upper() == "UNKNOWN":
        return VerifiedItem(item, quote_id, verbatim, False, 0.0, "NO_QUOTE")
    if quote_id not in source_map:
        return VerifiedItem(item, quote_id, verbatim, False, 0.0, "NO_QUOTE")

    source = source_map[quote_id]
    ratio = overlap_ratio(verbatim, source)
    if ratio >= THRESHOLD:
        return VerifiedItem(item, quote_id, verbatim, True, ratio, "OVERLAP_OK")

    n_verbatim = norm(verbatim)
    if len(n_verbatim) >= MIN_VERBATIM_CHARS and n_verbatim in norm(source):
        return VerifiedItem(item, quote_id, verbatim, True, ratio, "VERBATIM_SUBSTRING")

    return VerifiedItem(item, quote_id, verbatim, False, ratio, "LOW_OVERLAP")


def verify_all(items: List[Any], source_map: Mapping[str, str]
               ) -> Tuple[List[VerifiedItem], List[VerifiedItem]]:
    """Return (verified, dropped) preserving input order."""
    verified: List[VerifiedItem] = []
    dropped: List[VerifiedItem] = []
    for item in items or []:
        result = verify_item(item, source_map)
        (verified if result.verified else dropped).append(result)
    return verified, dropped

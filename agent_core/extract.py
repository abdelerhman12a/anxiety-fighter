"""Strict-schema extraction with a 3-tier cascade: free LLM -> Ollama -> regex.

Nothing here raises to the caller: a 429, a timeout, a missing key or invalid
JSON all cascade down to the deterministic parser and set `degraded=True`.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .models import Evidence, HardRule, Requirement, RuleChunk, RuleSnapshot
from .verify import VerifiedItem, verify_all

MAX_CHUNKS = 60
TIMEOUT_SECONDS = 15
TEMPERATURE = 0.1

EXTRACTION_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["requirements", "hard_rules"],
    "properties": {
        "requirements": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "text", "quote_id", "verbatim_quote", "kind",
                             "weight", "evidence"],
                "properties": {
                    "id": {"type": "string"},
                    "text": {"type": "string"},
                    "quote_id": {"type": "string", "description":
                                 "[R-xx] chunk id, or \"UNKNOWN\" if not attributable"},
                    "verbatim_quote": {"type": "string", "minLength": 1},
                    "kind": {"type": "string", "enum": ["general", "legal"]},
                    "weight": {"type": "integer", "enum": [1, 2, 3]},
                    "evidence": {"type": "string",
                                 "enum": ["VERIFIED", "PARTIAL", "UNCLEAR", "MISSING"]},
                    "note": {"type": "string"},
                    "hours_to_fix": {"type": "number", "minimum": 0},
                },
            },
        },
        "hard_rules": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "text", "quote_id", "verbatim_quote", "satisfied"],
                "properties": {
                    "id": {"type": "string"},
                    "text": {"type": "string"},
                    "quote_id": {"type": "string"},
                    "verbatim_quote": {"type": "string", "minLength": 1},
                    "satisfied": {"type": ["boolean", "null"]},
                    "unclear_reason": {"type": "string"},
                },
            },
        },
    },
}

_LEGAL_RE = re.compile(r"\bGDPR\b|data protection|legal|terms|liabilit|"
                       r"insurance|tax|privacy|intellectual property|ip ", re.I)
_HARD_RE = re.compile(r"must be|must have|is not eligible|only eligible|"
                      r"incorporated|eligib|deadline|will be disqualified|"
                      r"applicants must", re.I)
_GENERAL_RE = re.compile(r"\brequire|should|provide|submit|describe|budget|"
                         r"team|traction|prototype", re.I)
_DEADLINE_RE = re.compile(r"deadline|submit(?:ted)? (?:by|before)|no later than", re.I)
#: Cost and enrolment are two of the five exclusion categories: a sentence that states a
#: fee or an enrolment rule must never be dropped, or Tier 3 is blind to what produces FAIL.
_COST_RE = re.compile(r"\bfees?\b|\bcosts?\b|\btuition\b|\bdeposit\b|co-?financ|\bpayable\b",
                      re.I)
_ENROL_RE = re.compile(r"enrol", re.I)


@dataclass
class ExtractionResult:
    requirements: List[Requirement] = field(default_factory=list)
    hard_rules: List[HardRule] = field(default_factory=list)
    tier_used: int = 3
    degraded: bool = True
    truncated: bool = False
    verified: List[VerifiedItem] = field(default_factory=list)
    dropped: List[VerifiedItem] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not self.requirements and not self.hard_rules


def build_prompt(chunks: Sequence[RuleChunk]) -> Tuple[str, bool]:
    """Prompt builder. Truncates at 60 chunks and reports that it did."""
    chunk_list = list(chunks or [])
    truncated = len(chunk_list) > MAX_CHUNKS
    chunk_list = chunk_list[:MAX_CHUNKS]
    body = "\n".join(f"[{c.id}] {c.text}" for c in chunk_list)
    prompt = (
        "You extract grant eligibility rules. For each rule return JSON matching "
        "the schema exactly.\n"
        "Every requirement needs quote_id (a [R-xx] id from the list) and "
        "verbatim_quote (text copied from that chunk). If you cannot attribute a "
        "rule to a chunk, use quote_id \"UNKNOWN\".\n"
        "kind is 'general' or 'legal'. weight is 1, 2 or 3. evidence is "
        "VERIFIED, PARTIAL, UNCLEAR or MISSING.\n\n"
        f"RULES:\n{body}\n\n"
        f"SCHEMA:\n{json.dumps(EXTRACTION_SCHEMA, sort_keys=True)}"
    )
    return prompt, truncated


def _http_json(url: str, payload: Dict[str, Any], headers: Dict[str, str]) -> Dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, method="POST",
                                     headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.loads(response.read().decode("utf-8"))


def _valid(data: Any) -> bool:
    return (isinstance(data, dict)
            and isinstance(data.get("requirements"), list)
            and isinstance(data.get("hard_rules"), list))


def _parse_json_text(text: str) -> Optional[Dict[str, Any]]:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        match = re.search(r"\{.*\}", text or "", re.S)
        if not match:
            return None
        try:
            return json.loads(match.group(0))
        except ValueError:
            return None


def _tier1(prompt: str) -> Optional[Dict[str, Any]]:
    gemini = os.environ.get("GEMINI_API_KEY")
    groq = os.environ.get("GROQ_API_KEY")
    if gemini:
        model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{model}:generateContent?key={gemini}")
        payload = {"contents": [{"parts": [{"text": prompt}]}],
                   "generationConfig": {"temperature": TEMPERATURE,
                                        "responseMimeType": "application/json"}}
        raw = _http_json(url, payload, {})
        text = raw["candidates"][0]["content"]["parts"][0]["text"]
        data = _parse_json_text(text)
        return data if _valid(data) else None
    if groq:
        url = "https://api.groq.com/openai/v1/chat/completions"
        payload = {"model": os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
                   "temperature": TEMPERATURE,
                   "response_format": {"type": "json_object"},
                   "messages": [{"role": "user", "content": prompt}]}
        raw = _http_json(url, payload, {"Authorization": f"Bearer {groq}"})
        data = _parse_json_text(raw["choices"][0]["message"]["content"])
        return data if _valid(data) else None
    return None


def _tier2(prompt: str) -> Optional[Dict[str, Any]]:
    base = os.environ.get("OLLAMA_BASE_URL")
    if not base:
        return None
    url = base.rstrip("/") + "/api/generate"
    payload = {"model": os.environ.get("OLLAMA_MODEL", "llama3"),
               "prompt": prompt, "stream": False,
               "options": {"temperature": TEMPERATURE}}
    raw = _http_json(url, payload, {})
    data = _parse_json_text(raw.get("response", ""))
    return data if _valid(data) else None


def call_llm(prompt: str, tier: int = 1,
             force_fallback: bool = False) -> Tuple[Dict[str, Any], int]:
    """Return (payload, tier_used). Never raises; tier 3 means 'use the parser'."""
    if force_fallback:
        return {}, 3
    if tier <= 1:
        try:
            data = _tier1(prompt)
            if data:
                return data, 1
        except (urllib.error.URLError, urllib.error.HTTPError, KeyError, IndexError,
                ValueError, TypeError, TimeoutError, OSError):
            pass
    if tier <= 2:
        try:
            data = _tier2(prompt)
            if data:
                return data, 2
        except (urllib.error.URLError, urllib.error.HTTPError, KeyError, IndexError,
                ValueError, TypeError, TimeoutError, OSError):
            pass
    return {}, 3


def deterministic_parse(chunks: Sequence[RuleChunk]) -> Dict[str, Any]:
    """Regex/keyword extractor. Safe on empty input: returns empty lists."""
    requirements: List[Dict[str, Any]] = []
    hard_rules: List[Dict[str, Any]] = []
    for chunk in chunks or []:
        text = (chunk.text or "").strip()
        if not text:
            continue
        is_legal = bool(_LEGAL_RE.search(text))
        is_cost = bool(_COST_RE.search(text))
        is_enrolment = bool(_ENROL_RE.search(text))
        is_hard = bool(_HARD_RE.search(text) or is_cost)
        if not (is_hard or _GENERAL_RE.search(text) or is_legal or is_enrolment):
            continue
        weight = 3 if is_hard else (2 if (_GENERAL_RE.search(text) or is_enrolment) else 1)
        base = {"text": text, "quote_id": chunk.id, "verbatim_quote": text,
                "source": "regex"}
        if is_hard:
            hard_rules.append({**base, "id": f"H-{chunk.id}",
                               "satisfied": None,
                               "unclear_reason": "TIER3_UNASSESSED"})
        requirements.append({
            **base,
            "id": f"Q-{chunk.id}",
            "kind": "legal" if is_legal else "general",
            "weight": weight,
            "evidence": "UNCLEAR",
            "note": "Tier-3 deterministic parse — evidence not assessed",
            "hours_to_fix": 2.0 if weight >= 3 else 1.0,
        })
    return {"requirements": requirements, "hard_rules": hard_rules, "source": "regex"}


def _evidence(value: Any) -> Evidence:
    if isinstance(value, Evidence):
        return value
    try:
        return Evidence[str(value).upper()]
    except (KeyError, AttributeError):
        return Evidence.UNCLEAR


def _build(result: ExtractionResult, data: Dict[str, Any],
           source_map: Dict[str, str]) -> None:
    raw_reqs = [r for r in (data.get("requirements") or []) if isinstance(r, dict)]
    raw_hards = [h for h in (data.get("hard_rules") or []) if isinstance(h, dict)]

    verified_reqs, dropped_reqs = verify_all(raw_reqs, source_map)
    verified_hards, dropped_hards = verify_all(raw_hards, source_map)
    result.verified = verified_reqs + verified_hards
    result.dropped = dropped_reqs + dropped_hards

    for item in verified_reqs:
        raw = item.item
        try:
            result.requirements.append(Requirement(
                id=str(raw.get("id") or item.quote_id),
                text=str(raw.get("text") or item.verbatim_quote),
                quote_id=item.quote_id,
                kind=str(raw.get("kind", "general")),
                weight=int(raw.get("weight", 1)),
                evidence=_evidence(raw.get("evidence", "UNCLEAR")),
                note=str(raw.get("note", "")),
                hours_to_fix=float(raw.get("hours_to_fix", 1.0)),
            ))
        except (ValueError, TypeError):
            continue
    for item in verified_hards:
        raw = item.item
        satisfied = raw.get("satisfied")
        reason = str(raw.get("unclear_reason", "") or "")
        if satisfied is None and not reason:
            reason = "UNASSESSED_BY_EXTRACTOR"
        try:
            result.hard_rules.append(HardRule(
                id=str(raw.get("id") or item.quote_id),
                text=str(raw.get("text") or item.verbatim_quote),
                quote_id=item.quote_id,
                satisfied=None if satisfied is None else bool(satisfied),
                unclear_reason=reason,
            ))
        except ValueError:
            continue


def build_extraction(snapshot: RuleSnapshot, data: Dict[str, Any],
                     tier_used: int = 1, degraded: bool = False) -> ExtractionResult:
    """Verify an extraction payload that came from somewhere else, then build the models.

    The public door onto the same `[R-xx]` citation check `extract_rules` runs: every
    item is checked against its own chunk, and an item whose quote is not in that chunk
    lands in `.dropped` instead of becoming a Requirement or a HardRule. Use it for a
    payload produced outside the tier cascade (a recorded extraction replayed offline,
    or a response the caller already holds).
    """
    if not _valid(data):
        raise ValueError(
            "extraction payload must be a dict with 'requirements' and 'hard_rules' lists"
        )
    chunks = list(getattr(snapshot, "chunks", []) or [])
    result = ExtractionResult(tier_used=int(tier_used), degraded=bool(degraded))
    _build(result, data, {c.id: c.text for c in chunks})
    result.raw = dict(data)
    return result


def extract_rules(snapshot: RuleSnapshot,
                  force_fallback: bool = False) -> ExtractionResult:
    """Tier 1 -> Tier 2 -> Tier 3. Falls through when a tier yields nothing usable."""
    chunks = list(getattr(snapshot, "chunks", []) or [])
    source_map = {c.id: c.text for c in chunks}
    prompt, truncated = build_prompt(chunks)
    result = ExtractionResult(truncated=truncated)

    data, tier = call_llm(prompt, tier=1, force_fallback=force_fallback)
    if tier < 3 and _valid(data):
        _build(result, data, source_map)
        if not result.empty:
            result.tier_used = tier
            result.degraded = tier >= 3
            result.raw = data
            return result

    parsed = deterministic_parse(chunks)
    prior_dropped = list(result.dropped)
    result.requirements.clear()
    result.hard_rules.clear()
    _build(result, parsed, source_map)
    result.dropped = prior_dropped + list(result.dropped)
    result.tier_used = 3
    result.degraded = True
    result.raw = parsed
    return result

"""Five deterministic hard-exclusion checkers.

No LLM, no guessing: a rule that no checker recognises becomes
satisfied=None with unclear_reason="NO_CHECKER" and therefore CONDITIONAL.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .models import HardRule

AMBIGUITY_MARKERS = (
    "may ", "might", "subject to", "at the discretion", "case-by-case",
    "case by case", "where applicable", "typically", "generally", "can be",
)

_ENTITY_RE = re.compile(
    r"incorporat|legal entit|registered (?:company|business|entity)|"
    r"registered|operating history|commercial regist|companies house",
    re.I)
_GEO_RE = re.compile(
    r"member state|horizon europe|associated countr|resident|residenc|"
    r"national|geograph|based in|located in|\bMENA\b|\bEU\b|\bEEA\b", re.I)
_AGE_RE = re.compile(r"\d{1,2}\s*(?:-|to|–|and)\s*\d{1,2}\s*years?|"
                     r"between\s*(?:the\s*ages?\s*of\s*)?\d{1,2}\s*and\s*\d{1,2}|"
                     r"at least\s*\d{1,2}|minimum(?:\s*age)?\s*(?:of\s*)?\d{1,2}|"
                     r"under\s*\d{1,2}|aged?\s*\d{1,2}", re.I)
_ENROL_RE = re.compile(r"enrol|student|university|school|matriculat", re.I)
_DEADLINE_RE = re.compile(r"deadline|submit(?:ted)? (?:by|before)|clos(?:e|ing)|no later than|cut-?off", re.I)
_COST_RE = re.compile(r"\bfee\b|fees|cost|tuition|deposit|co-?financ|budget|paid", re.I)
_MONEY_RE = re.compile(r"(?:EUR|€|\$|USD|EGP|GBP)\s?([\d][\d,\.]*)", re.I)

EU_COUNTRIES = {
    "austria", "belgium", "bulgaria", "croatia", "cyprus", "czechia", "denmark",
    "estonia", "finland", "france", "germany", "greece", "hungary", "ireland",
    "italy", "latvia", "lithuania", "luxembourg", "malta", "netherlands",
    "poland", "portugal", "romania", "slovakia", "slovenia", "spain", "sweden",
}
MENA_COUNTRIES = {
    "egypt", "morocco", "algeria", "tunisia", "libya", "jordan", "lebanon",
    "syria", "iraq", "saudi arabia", "uae", "united arab emirates", "qatar",
    "kuwait", "bahrain", "oman", "yemen", "palestine", "sudan",
}


def _ambiguous(rule: HardRule) -> Optional[str]:
    low = (rule.text or "").lower()
    for marker in AMBIGUITY_MARKERS:
        if marker in low:
            return f"AMBIGUOUS_RULE_TEXT: contains {marker.strip()!r}"
    return None


def _result(rule: HardRule, satisfied: Optional[bool], reason: str = "") -> HardRule:
    return HardRule(id=rule.id, text=rule.text, quote_id=rule.quote_id,
                    satisfied=satisfied, unclear_reason=reason)


_UNINCORPORATED_VALUES = {"", "none", "individual", "unincorporated", "unregistered",
                        "student team", "informal", "no entity"}
_UNINCORPORATED_MARKERS = ("unincorporat", "unregist", "student team", "individual",
                           "informal", "no entity", "not registered", "not incorporated")


def _is_unincorporated(entity: str) -> bool:
    """True for a team with no registered legal entity.

    Matches the short values the profile form offers and the fuller ones a human types
    ("unincorporated student team" is the panel's own default), because a rule that
    demands an incorporated entity has to be able to reject exactly that team.
    """
    if entity in _UNINCORPORATED_VALUES:
        return True
    return any(marker in entity for marker in _UNINCORPORATED_MARKERS)


def check_entity(profile: Any, rule: HardRule) -> HardRule:
    """Requires a registered/incorporated legal entity with operating history."""
    amb = _ambiguous(rule)
    if amb:
        return _result(rule, None, amb)
    entity = str(getattr(profile, "entity_type", "") or "").strip().lower()
    unincorporated = _is_unincorporated(entity)
    negated = bool(re.search(r"must not|not be|no (?:need|requirement)", rule.text, re.I))
    if unincorporated:
        return _result(rule, True if negated else False)
    if "operating history" in rule.text.lower():
        months = float(getattr(profile, "months_operating", 0) or 0)
        need = 12.0
        m = re.search(r"(\d+)[\s-]*month", rule.text, re.I)
        if m:
            need = float(m.group(1))
        if months < need:
            return _result(rule, False)
    return _result(rule, True)


def check_geography(profile: Any, rule: HardRule) -> HardRule:
    """Country/region eligibility from the profile's stated country."""
    amb = _ambiguous(rule)
    if amb:
        return _result(rule, None, amb)
    country = str(getattr(profile, "country", "") or "").strip().lower()
    text = rule.text.lower()
    if not country:
        return _result(rule, None, "NO_PROFILE_COUNTRY")
    if country in text:
        return _result(rule, True)
    if re.search(r"member state|horizon europe|associated countr|\bEU\b|\bEEA\b", rule.text, re.I):
        return _result(rule, country in EU_COUNTRIES)
    if "mena" in text:
        return _result(rule, country in MENA_COUNTRIES)
    return _result(rule, None, "NO_CHECKER")


def _age_bounds(text: str) -> Tuple[Optional[int], Optional[int]]:
    m = re.search(r"(\d{1,2})\s*(?:-|to|–|and)\s*(\d{1,2})\s*years?", text, re.I)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"between\s*(?:the\s*ages?\s*of\s*)?(\d{1,2})\s*and\s*(\d{1,2})", text, re.I)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"(?:at least|minimum(?:\s*age)?(?:\s*of)?)\s*(\d{1,2})", text, re.I)
    if m:
        return int(m.group(1)), None
    m = re.search(r"under\s*(\d{1,2})", text, re.I)
    if m:
        return None, int(m.group(1)) - 1
    m = re.search(r"aged?\s*(\d{1,2})", text, re.I)
    if m:
        return int(m.group(1)), int(m.group(1))
    return None, None


def check_age_enrolment(profile: Any, rule: HardRule) -> HardRule:
    """Age band and student/enrolment requirements."""
    amb = _ambiguous(rule)
    if amb:
        return _result(rule, None, amb)
    age = int(getattr(profile, "age", 0) or 0)
    text = rule.text
    low, high = _age_bounds(text)
    if low is not None and age < low:
        return _result(rule, False)
    if high is not None and age > high:
        return _result(rule, False)
    if _ENROL_RE.search(text):
        enrolled = bool(getattr(profile, "enrolled_student", False))
        if re.search(r"must (?:be|remain) (?:an? )?(?:enrolled|student)", text, re.I):
            return _result(rule, enrolled)
        if not enrolled:
            return _result(rule, False)
    return _result(rule, True)


def check_deadline(hours_left: float, blockers_open: int = 0) -> HardRule:
    """Submission is possible only with time left and no unresolved blocker."""
    satisfied = float(hours_left) > 0.0 and int(blockers_open) == 0
    reason = "" if satisfied else (
        "DEADLINE_PASSED" if float(hours_left) <= 0.0 else "OPEN_BLOCKERS")
    return HardRule(id="R-DEADLINE", text="Submission window", quote_id="R-DEADLINE",
                    satisfied=satisfied, unclear_reason=reason)


def check_cost(rule: HardRule, monthly_budget: float = 0.0) -> HardRule:
    """Any fee the rule states must fit inside the founder's monthly budget."""
    amb = _ambiguous(rule)
    if amb:
        return _result(rule, None, amb)
    amounts = _MONEY_RE.findall(rule.text or "")
    if not amounts:
        if re.search(r"free|no (?:fee|cost)|fully funded", rule.text or "", re.I):
            return _result(rule, True)
        return _result(rule, None, "NO_FEE_AMOUNT")
    fee = max(float(a.replace(",", "")) for a in amounts)
    return _result(rule, float(monthly_budget) >= fee)


def _route(rule: HardRule) -> str:
    text = rule.text or ""
    if _DEADLINE_RE.search(text):
        return "deadline"
    if _COST_RE.search(text):
        return "cost"
    if _ENTITY_RE.search(text):
        return "entity"
    if _GEO_RE.search(text):
        return "geography"
    if _AGE_RE.search(text) or _ENROL_RE.search(text):
        return "age_enrolment"
    return "none"


def apply_exclusions(profile: Any, programme: Any,
                     now_utc: Optional[datetime] = None) -> List[HardRule]:
    """Route every hard rule to one checker. Unmatched -> satisfied=None / NO_CHECKER."""
    rules: Sequence[HardRule] = list(getattr(programme, "hard_rules", []) or [])
    out: List[HardRule] = []
    deadline_utc = getattr(programme, "deadline_utc", None)
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if deadline_utc is not None:
        if deadline_utc.tzinfo is None:
            deadline_utc = deadline_utc.replace(tzinfo=timezone.utc)
        hours_left = max(0.0, (deadline_utc - now).total_seconds() / 3600.0)
    else:
        hours_left = 0.0
    budget = float(getattr(profile, "monthly_budget", 0.0) or 0.0)

    for rule in rules:
        amb = _ambiguous(rule)
        if amb:
            out.append(_result(rule, None, amb))
            continue
        route = _route(rule)
        if route == "deadline":
            blockers = sum(1 for r in out if r.satisfied is False)
            base = check_deadline(hours_left, blockers)
            out.append(HardRule(id=rule.id, text=rule.text, quote_id=rule.quote_id,
                                satisfied=base.satisfied,
                                unclear_reason=base.unclear_reason))
        elif route == "cost":
            out.append(check_cost(rule, monthly_budget=budget))
        elif route == "entity":
            out.append(check_entity(profile, rule))
        elif route == "geography":
            out.append(check_geography(profile, rule))
        elif route == "age_enrolment":
            out.append(check_age_enrolment(profile, rule))
        else:
            out.append(_result(rule, None, "NO_CHECKER"))
    return out

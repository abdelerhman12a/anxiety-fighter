"""Budget plan: an allocation across cost categories, each line quoted, totals reconciled.

Given an award amount and the fund's eligible and ineligible cost categories, this
module proposes how the money could be split. Every line carries the `[R-xx]`
sentence that allows it. A category the rulebook never mentions is marked as such
rather than being treated as allowed, and a category the rulebook rules out gets
zero.

This is a plan for a human to edit. `BudgetPlan.is_commitment` is always False:
nothing here spends money, reserves anything or claims the funder agrees.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

#: An amount next to a currency, in either order: "10,000 EUR", "EUR 10,000", "€5,000".
MONEY_RE = re.compile(
    r"(?:(?P<sym>EUR|€|\$|USD|EGP|GBP|CHF)\s?(?P<pre>\d[\d.,]*))"
    r"|(?:(?P<post>\d[\d.,]*)\s?(?P<sym2>EUR|€|USD|EGP|GBP|CHF))",
    re.I,
)
_CURRENCY_LABEL = {"€": "EUR", "$": "USD", "EUR": "EUR", "USD": "USD",
                   "EGP": "EGP", "GBP": "GBP", "CHF": "CHF"}

#: Words that turn an amount into an award rather than a fee.
AWARD_MARKERS = re.compile(
    r"award|grant of|grant is|prize|stipend|funding of|budget of up to|up to|"
    r"maximum|max\.?|seed capital|financial support|endowment",
    re.I)
#: Words that turn an amount into a cost the applicant pays.
COST_MARKERS = re.compile(
    r"\bfee\b|fees|tuition|deposit|co-?financ|payable|at your own expense|"
    r"self-funded|contribution from the applicant",
    re.I)
#: Sentences that state a budget rule without naming a category.
GENERAL_BUDGET_RE = re.compile(
    r"\bbudget\b|\bcost categor|\bline by line\b|\bexpenditure\b|\bspending plan\b",
    re.I)
#: Sentences that rule a cost out.
INELIGIBLE_RE = re.compile(
    r"ineligible|not (?:an )?eligible|does not cover|will not (?:be )?funded|"
    r"cannot be funded|not reimburs|non-?eligible|unallowable",
    re.I)

#: Cost categories a grant rulebook tends to name, with the words that signal each.
#: Every pattern is word-bounded: "currently enrolled" is not a rent cost.
CATEGORY_PATTERNS: Dict[str, str] = {
    "personnel": r"\bsalar(?:y|ies)\b|\bstaff costs?\b|\bpersonnel\b|\bwages?\b|"
                 r"\bpayroll\b|\bhiring costs?\b",
    "equipment": r"\bequipment\b|\bhardware\b|\bmachinery\b|\binstruments?\b|"
                 r"\bcapital costs?\b",
    "software": r"\bsoftware\b|\bsubscriptions?\b|\bcloud credits?\b|\bhosting\b|"
                r"\bsaas\b|\bapi costs?\b",
    "travel": r"\btravel\b|\bflights?\b|\btransport\b|\baccommodation\b|"
              r"\bper diem\b|\bsubsistence\b|\bvisa costs?\b",
    "supplier_costs": r"\bsuppliers?\b|\bquotes?\b|\binvoices?\b|\bprocurement\b|"
                      r"\bsubcontract",
    "training": r"\btraining\b|\bworkshops?\b|\bcourses?\b|\bmentoring fees\b|"
                r"\bcoaching fees\b",
    "marketing": r"\bmarketing\b|\boutreach\b|\bdissemination\b|"
                 r"\bcommunication costs?\b|\bcampaigns?\b",
    "overheads": r"\boverheads?\b|\bindirect costs?\b|\badministration costs?\b|"
                 r"\brent\b|\butilities\b",
    "prototyping": r"\bprototypes?\b|\bprototyping\b|\bmaterials\b|\bcomponents\b|"
                   r"\bfabrication\b|\b3d printing\b",
}

#: A sentence only names a fundable category when it is talking about money at all.
COST_CONTEXT_RE = re.compile(
    r"\bbudget\b|\bcosts?\b|\bfees?\b|\bexpenses?\b|\bspend\b|\bquotes?\b|"
    r"\binvoices?\b|\bprocurement\b|co-?financ|reimburs|\bpaid\b",
    re.I)

DEFAULT_WEIGHT = 1.0


def _to_amount(raw: str) -> Optional[float]:
    text = str(raw or "").strip().replace(" ", "")
    if not text:
        return None
    # 10,000 / 10.000,50 / 10000.50 / 1,234,567
    if text.count(",") and text.count("."):
        text = text.replace(",", "")
    elif text.count(",") == 1 and len(text.split(",")[-1]) == 3:
        text = text.replace(",", "")
    elif text.count(",") == 1:
        text = text.replace(",", ".")
    else:
        text = text.replace(",", "")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value >= 0 else None


def parse_amounts(text: str) -> List[Dict[str, Any]]:
    """Every (amount, currency) pair in a sentence, in reading order."""
    out: List[Dict[str, Any]] = []
    for match in MONEY_RE.finditer(str(text or "")):
        raw = match.group("pre") or match.group("post")
        symbol = match.group("sym") or match.group("sym2") or ""
        amount = _to_amount(raw or "")
        if amount is None:
            continue
        out.append({"amount": amount,
                    "currency": _CURRENCY_LABEL.get(symbol.upper(), symbol.upper())})
    return out


def _chunks(programme: Any, snapshot: Any = None) -> List[Dict[str, str]]:
    source = snapshot if snapshot is not None else getattr(programme, "snapshot", None)
    chunks = getattr(source, "chunks", None)
    if chunks:
        return [{"id": str(getattr(c, "id", "")), "text": str(getattr(c, "text", "") or "")}
                for c in chunks]
    # No snapshot: fall back to the rows the extraction produced, which carry the
    # same [R-xx] ids. A row's text is the rule, not the raw sentence, and the note
    # on the plan says so.
    out: List[Dict[str, str]] = []
    for row in list(getattr(programme, "hard_rules", []) or []) + \
            list(getattr(programme, "requirements", []) or []):
        out.append({"id": str(getattr(row, "quote_id", "") or ""),
                    "text": str(getattr(row, "text", "") or "")})
    return out


def award_from_rulebook(programme: Any, snapshot: Any = None) -> Optional[Dict[str, Any]]:
    """The largest award amount the rulebook states, with its sentence. None if silent."""
    best: Optional[Dict[str, Any]] = None
    for chunk in _chunks(programme, snapshot):
        text = chunk["text"]
        if not AWARD_MARKERS.search(text) or COST_MARKERS.search(text):
            continue
        for pair in parse_amounts(text):
            candidate = {
                "amount": pair["amount"],
                "currency": pair["currency"],
                "quote_id": chunk["id"],
                "quote": text,
                "is_cap": bool(re.search(r"up to|maximum|max\.?|not exceed|ceiling",
                                         text, re.I)),
            }
            if best is None or candidate["amount"] > best["amount"]:
                best = candidate
    return best


def categories_from_rulebook(programme: Any, snapshot: Any = None) -> List[Dict[str, Any]]:
    """Cost categories the rulebook itself names, each with the sentence that names it.

    A sentence only counts when it is about money (a budget, a cost, a fee, a quote)
    and names the category in its own words. A sentence that states the cost as
    something the applicant pays - "a travel fee may apply" - is recorded as an
    ineligible category, not as an allowance.
    """
    chunks = _chunks(programme, snapshot)
    found: Dict[str, Dict[str, Any]] = {}
    for chunk in chunks:
        text = chunk["text"]
        if not text or not COST_CONTEXT_RE.search(text):
            continue
        rules_out = bool(INELIGIBLE_RE.search(text)) or (
            bool(COST_MARKERS.search(text)) and not AWARD_MARKERS.search(text))
        for name, pattern in CATEGORY_PATTERNS.items():
            if not re.search(pattern, text, re.I):
                continue
            entry = found.setdefault(name, {"name": name, "eligible": True,
                                            "rule_quote_ids": [], "rule_quotes": [],
                                            "weight": DEFAULT_WEIGHT})
            if chunk["id"] and chunk["id"] not in entry["rule_quote_ids"]:
                entry["rule_quote_ids"].append(chunk["id"])
                entry["rule_quotes"].append(text)
            if rules_out:
                entry["eligible"] = False
    return [found[name] for name in CATEGORY_PATTERNS if name in found]


def currency_from_rulebook(programme: Any, snapshot: Any = None) -> str:
    """The currency the rulebook itself uses, or "" when it names none."""
    for chunk in _chunks(programme, snapshot):
        text = chunk["text"]
        for pair in parse_amounts(text):
            if pair["currency"]:
                return str(pair["currency"])
        # "A budget in EGP must be submitted": a code with no number beside it.
        match = re.search(r"\b(EUR|USD|EGP|GBP|CHF)\b", text)
        if match:
            return match.group(1).upper()
    return ""


def general_budget_rules(programme: Any, snapshot: Any = None) -> List[Dict[str, str]]:
    """Sentences that constrain the budget without naming a category."""
    out: List[Dict[str, str]] = []
    for chunk in _chunks(programme, snapshot):
        if GENERAL_BUDGET_RE.search(chunk["text"] or ""):
            out.append({"quote_id": chunk["id"], "quote": chunk["text"]})
    return out


@dataclass
class BudgetLine:
    category: str
    amount: float
    share_pct: float
    eligible: bool
    status: str
    rule_quote_ids: List[str] = field(default_factory=list)
    rule_quotes: List[str] = field(default_factory=list)
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"category": self.category, "amount": round(self.amount, 2),
                "share_pct": round(self.share_pct, 2), "eligible": bool(self.eligible),
                "status": self.status, "rule_quote_ids": list(self.rule_quote_ids),
                "rule_quotes": list(self.rule_quotes), "note": self.note}


@dataclass
class BudgetPlan:
    award_amount: float
    currency: str
    lines: List[BudgetLine] = field(default_factory=list)
    total: float = 0.0
    reconciles: bool = False
    award_quote_id: str = ""
    award_quote: str = ""
    award_is_cap: bool = False
    general_rules: List[Dict[str, str]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    #: A plan is never a commitment: a human edits and submits it.
    is_commitment: bool = False

    @property
    def remainder(self) -> float:
        return round(float(self.award_amount) - float(self.total), 2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "award_amount": round(float(self.award_amount), 2),
            "currency": self.currency,
            "lines": [line.to_dict() for line in self.lines],
            "total": round(float(self.total), 2),
            "remainder": self.remainder,
            "reconciles": bool(self.reconciles),
            "award_quote_id": self.award_quote_id,
            "award_quote": self.award_quote,
            "award_is_cap": bool(self.award_is_cap),
            "general_rules": [dict(r) for r in self.general_rules],
            "notes": list(self.notes),
            "is_commitment": False,
        }


def _normalise(categories: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for entry in categories or []:
        if isinstance(entry, str):
            entry = {"name": entry}
        name = str(entry.get("name", "") or "").strip()
        if not name:
            continue
        try:
            weight = float(entry.get("weight", DEFAULT_WEIGHT))
        except (TypeError, ValueError):
            weight = DEFAULT_WEIGHT
        out.append({
            "name": name,
            "eligible": bool(entry.get("eligible", True)),
            "weight": max(0.0, weight),
            "rule_quote_ids": [str(x) for x in (entry.get("rule_quote_ids") or [])],
            "rule_quotes": [str(x) for x in (entry.get("rule_quotes") or [])],
        })
    return out


def propose(award_amount: float, categories: Sequence[Mapping[str, Any]],
            currency: str = "EUR",
            general_rules: Optional[Sequence[Mapping[str, str]]] = None,
            award_quote_id: str = "", award_quote: str = "",
            award_is_cap: bool = False,
            allow_unquoted: bool = False) -> BudgetPlan:
    """Split `award_amount` across the eligible categories, in whole cents.

    Eligible and quoted             -> allocated, the rule is on the line
    Eligible, no rule names it      -> zero, marked unsupported (ask the funder first)
    ...unless `allow_unquoted=True` -> allocated, marked as the founder's own choice
    Ineligible (the funder rules it out, or it is a cost you pay) -> zero, with why

    The total always reconciles to the award to the cent; the rounding remainder goes
    to the largest line and the note says so. Nothing here is a commitment.
    """
    award = float(award_amount)
    if award < 0:
        raise ValueError(f"award_amount must be zero or positive, got {award_amount!r}")
    general = [dict(r) for r in (general_rules or [])]
    rows = _normalise(categories)
    plan = BudgetPlan(award_amount=award, currency=str(currency or ""),
                      award_quote_id=award_quote_id, award_quote=award_quote,
                      award_is_cap=bool(award_is_cap), general_rules=general)
    if not rows:
        plan.notes.append(
            "No cost category is named in this rulebook and none was supplied, so "
            "nothing was allocated. Ask the funder which categories it funds.")
        plan.reconciles = False
        return plan

    allocatable: List[Dict[str, Any]] = []
    for row in rows:
        if not row["eligible"]:
            plan.lines.append(BudgetLine(
                category=row["name"], amount=0.0, share_pct=0.0, eligible=False,
                status="ineligible", rule_quote_ids=row["rule_quote_ids"],
                rule_quotes=row["rule_quotes"],
                note=("the rulebook rules this cost out, or states it as a cost you "
                      "pay rather than one the fund covers"
                      if row["rule_quote_ids"] else
                      "you marked this category ineligible for this fund")))
            continue
        if row["rule_quote_ids"]:
            allocatable.append(row)
            continue
        if allow_unquoted:
            allocatable.append(row)
            continue
        plan.lines.append(BudgetLine(
            category=row["name"], amount=0.0, share_pct=0.0, eligible=True,
            status="unsupported", rule_quote_ids=[], rule_quotes=[],
            note=("no sentence in this rulebook allows this category: confirm with the "
                  "funder before spending against it, or tick 'allocate to unquoted "
                  "categories' to plan it anyway")))
    if not allocatable:
        plan.notes.append(
            "Nothing was allocated: no eligible category has a rule that allows it. "
            "Ask the funder which cost categories it funds.")
        plan.reconciles = False
        return plan

    total_weight = sum(row["weight"] for row in allocatable) or float(len(allocatable))
    if sum(row["weight"] for row in allocatable) <= 0:
        for row in allocatable:
            row["weight"] = 1.0
        total_weight = float(len(allocatable))

    cents = int(round(award * 100))
    assigned = 0
    amounts: List[int] = []
    for row in allocatable:
        share = row["weight"] / total_weight
        part = int(math.floor(cents * share))
        amounts.append(part)
        assigned += part
    leftover = cents - assigned
    if leftover and amounts:
        largest = max(range(len(amounts)), key=lambda i: (amounts[i], -i))
        amounts[largest] += leftover
        plan.notes.append(
            f"Rounding: {leftover} cent(s) went to the largest line so the total "
            "reconciles to the award exactly.")

    for row, part in zip(allocatable, amounts):
        amount = part / 100.0
        share_pct = (amount / award * 100.0) if award else 0.0
        if row["rule_quote_ids"]:
            status = "allowed"
            note = ""
        else:
            status = "unquoted_founder_choice"
            note = ("no sentence in this rulebook allows this category: it is your own "
                    "allocation, so confirm it with the funder")
        plan.lines.append(BudgetLine(
            category=row["name"], amount=amount, share_pct=share_pct, eligible=True,
            status=status, rule_quote_ids=row["rule_quote_ids"],
            rule_quotes=row["rule_quotes"], note=note))

    plan.total = round(sum(line.amount for line in plan.lines), 2)
    plan.reconciles = award > 0 and abs(plan.total - award) < 0.005
    if award <= 0:
        plan.notes.append(
            "The award amount is zero, so there is nothing to allocate yet: enter the "
            "amount you are planning against.")
    elif not plan.reconciles:
        plan.notes.append(
            f"The total {plan.total:.2f} does not reconcile to the award {award:.2f}.")
    plan.notes.append(
        "A plan for a human to edit, not a commitment: no line is spent, booked or "
        "submitted by this tool.")
    return plan


def plan_from_rulebook(programme: Any, award_amount: Optional[float] = None,
                       snapshot: Any = None,
                       extra_categories: Optional[Sequence[Mapping[str, Any]]] = None,
                       allow_unquoted: bool = False) -> BudgetPlan:
    """Convenience: read the award and the categories off the rulebook, then propose."""
    award = award_from_rulebook(programme, snapshot)
    amount = float(award_amount) if award_amount is not None else float(
        (award or {}).get("amount") or 0.0)
    categories = categories_from_rulebook(programme, snapshot)
    if extra_categories:
        known = {str(c["name"]).lower() for c in categories}
        for extra in extra_categories:
            name = str((extra or {}).get("name", "")).strip()
            if name and name.lower() not in known:
                categories.append(dict(extra))
                known.add(name.lower())
    currency = str((award or {}).get("currency") or "") or currency_from_rulebook(
        programme, snapshot)
    plan = propose(
        amount, categories, currency=currency,
        general_rules=general_budget_rules(programme, snapshot),
        award_quote_id=str((award or {}).get("quote_id") or ""),
        award_quote=str((award or {}).get("quote") or ""),
        award_is_cap=bool((award or {}).get("is_cap")),
        allow_unquoted=bool(allow_unquoted),
    )
    if award is None:
        plan.notes.append(
            "The rulebook states no award amount, so the amount above is the founder's "
            "own figure, not the fund's.")
    return plan


def render_markdown(plan: BudgetPlan, programme_name: str = "") -> str:
    """The plan as a page: every line, its rule, and the reconciliation."""
    lines = [f"# Budget plan{' - ' + programme_name if programme_name else ''}", ""]
    currency = plan.currency or "(no currency stated)"
    lines += [f"- Award: {plan.award_amount:.2f} {currency}"
              + (" (stated as a cap)" if plan.award_is_cap else ""),
              f"- Total allocated: {plan.total:.2f} {currency}",
              f"- Reconciles: {'yes' if plan.reconciles else 'NO'} "
              f"(remainder {plan.remainder:.2f})", ""]
    if plan.award_quote_id:
        lines += [f"- Award stated in [{plan.award_quote_id}]: \"{plan.award_quote}\"", ""]
    lines += ["| Category | Amount | Share | Status | Rule |",
              "| --- | --- | --- | --- | --- |"]
    for line in plan.lines:
        rule = ", ".join(f"[{q}]" for q in line.rule_quote_ids) or "-"
        lines.append(f"| {line.category} | {line.amount:.2f} | {line.share_pct:.1f}% | "
                     f"{line.status} | {rule} |")
    lines.append("")
    for line in plan.lines:
        if line.rule_quotes:
            for quote_id, quote in zip(line.rule_quote_ids, line.rule_quotes):
                lines.append(f"- **{line.category}** [{quote_id}] \"{quote}\"")
        if line.note:
            lines.append(f"- **{line.category}** - {line.note}")
    if plan.general_rules:
        lines += ["", "## General budget rules", ""]
        for rule in plan.general_rules:
            lines.append(f"- [{rule['quote_id']}] \"{rule['quote']}\"")
    if plan.notes:
        lines += ["", "## Notes", ""] + [f"- {note}" for note in plan.notes]
    lines += ["", "> A plan for a human to edit, not a commitment.", ""]
    return "\n".join(lines)

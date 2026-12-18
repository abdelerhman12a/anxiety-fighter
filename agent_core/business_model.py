"""Business model, as a guided interview rather than an invention.

The founder answers a fixed set of questions - who pays, what they pay for, what
it costs to serve, who the first customer is, why anyone switches, what keeps it
running after the grant. Their answers are laid out next to the fund's own
criteria, quoted from the rulebook with `[R-xx]` ids.

This module never writes an answer. A question with no answer stays visibly
unanswered, and a fund criterion the rulebook does not state is named as not
stated. There is no generated business model anywhere in this file.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .budget import _chunks

#: The fixed interview. The order is the order a funder reads it in.
QUESTIONS: Sequence[Dict[str, str]] = (
    {"id": "who_pays",
     "question": "Who pays you? Name the payer - a customer, a company, a public "
                 "body - not the funder.",
     "criteria": r"customer|payer|buyer|client|market"},
    {"id": "what_they_pay_for",
     "question": "What exactly do they pay for? The outcome or the thing, in one "
                 "sentence.",
     "criteria": r"value|outcome|service|product|solution"},
    {"id": "price",
     "question": "What do they pay, and how often? A number and a period.",
     "criteria": r"price|pricing|revenue|income|subscription|\bfee\b"},
    {"id": "cost_to_serve",
     "question": "What does it cost you to serve one customer?",
     "criteria": r"\bcosts?\b|margin|unit econom|expense|burn"},
    {"id": "first_customer",
     "question": "Who is your first paying customer, and what would make them pay?",
     "criteria": r"paying customer|first customer|pilot|traction|letter of intent|"
                 r"waitlist|signed"},
    {"id": "why_they_switch",
     "question": "Why would they choose you over what they use today?",
     "criteria": r"competit|alternative|differentiat|advantage|unique|instead of"},
    {"id": "sustain",
     "question": "What keeps this running after the programme's money ends?",
     "criteria": r"continue after|after the programme|sustain|self-?sustain|"
                 r"business model|revenue"},
)


#: Short labels for the panel, so an unanswered list reads like words, not ids.
QUESTION_LABELS = {
    "who_pays": "who pays",
    "what_they_pay_for": "what they pay for",
    "price": "what they pay",
    "cost_to_serve": "cost to serve",
    "first_customer": "first paying customer",
    "why_they_switch": "why they switch",
    "sustain": "what sustains it",
}


@dataclass
class Criterion:
    quote_id: str
    text: str

    def to_dict(self) -> Dict[str, str]:
        return {"quote_id": self.quote_id, "text": self.text}


@dataclass
class SheetRow:
    question_id: str
    question: str
    answer: str
    answered: bool
    criteria: List[Criterion] = field(default_factory=list)
    criteria_note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"question_id": self.question_id, "question": self.question,
                "answer": self.answer, "answered": bool(self.answered),
                "criteria": [c.to_dict() for c in self.criteria],
                "criteria_note": self.criteria_note}


@dataclass
class Sheet:
    programme_id: str
    name: str
    rows: List[SheetRow] = field(default_factory=list)
    ignored_keys: List[str] = field(default_factory=list)
    #: Answers are the founder's own words. Nothing here is generated.
    generated: bool = False

    @property
    def answered(self) -> int:
        return sum(1 for row in self.rows if row.answered)

    @property
    def unanswered(self) -> List[str]:
        return [row.question_id for row in self.rows if not row.answered]

    def to_dict(self) -> Dict[str, Any]:
        return {"programme_id": self.programme_id, "name": self.name,
                "rows": [row.to_dict() for row in self.rows],
                "answered": self.answered, "unanswered": self.unanswered,
                "ignored_keys": list(self.ignored_keys), "generated": False}


def _criteria(chunks: Sequence[Mapping[str, str]], pattern: str) -> List[Criterion]:
    compiled = re.compile(pattern, re.I)
    out: List[Criterion] = []
    for chunk in chunks:
        text = str(chunk.get("text", "") or "")
        if text and compiled.search(text):
            out.append(Criterion(quote_id=str(chunk.get("id", "")), text=text))
    return out


def build_sheet(programme: Any, answers: Optional[Mapping[str, str]] = None,
                snapshot: Any = None) -> Sheet:
    """Lay the founder's answers against the fund's own criteria."""
    chunks = _chunks(programme, snapshot)
    given = {str(k): str(v) for k, v in (answers or {}).items()}
    known = {spec["id"] for spec in QUESTIONS}
    sheet = Sheet(programme_id=str(getattr(programme, "programme_id", "") or ""),
                  name=str(getattr(programme, "name", "") or ""))
    sheet.ignored_keys = sorted(key for key in given if key not in known)
    for spec in QUESTIONS:
        answer = given.get(spec["id"], "").strip()
        criteria = _criteria(chunks, spec["criteria"])
        sheet.rows.append(SheetRow(
            question_id=spec["id"],
            question=spec["question"],
            answer=answer,
            answered=bool(answer),
            criteria=criteria,
            criteria_note=("" if criteria else
                           "the rulebook does not ask about this directly"),
        ))
    return sheet


def render_markdown(sheet: Sheet) -> str:
    """The interview as a page: their words, then the fund's criteria."""
    lines = [f"# Business model - {sheet.name}", "",
             f"Answered {sheet.answered} of {len(sheet.rows)} questions.", ""]
    for row in sheet.rows:
        lines += [f"## {row.question}", ""]
        if row.answered:
            lines.append(f"> {row.answer}")
        else:
            lines.append("_Not answered yet._")
        lines.append("")
        if row.criteria:
            lines.append("The fund asks about this in:")
            for criterion in row.criteria:
                lines.append(f"- [{criterion.quote_id}] \"{criterion.text}\"")
        else:
            lines.append("_The rulebook does not ask about this directly._")
        lines.append("")
    if sheet.unanswered:
        lines += ["> Still open: " + ", ".join(sheet.unanswered), ""]
    lines += ["> Answers above are the founder's own words. This tool does not write a "
              "business model for you.", ""]
    return "\n".join(lines)

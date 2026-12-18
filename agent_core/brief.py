"""Fund brief: what the fund gives, what it wants to know, what it will ask for later.

One page per programme, built only from the rulebook's own sentences. Every line
carries the `[R-xx]` id of the sentence it came from. A section the rulebook does
not address is listed as **not stated** rather than filled in: this module never
writes a fund fact that is not on the page it was given.

The brief is a reading of the rulebook, not a verdict. It makes no recommendation
and unlocks nothing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .budget import award_from_rulebook, _chunks

#: What the fund gives. Each key is a section of the brief.
GIVES: Dict[str, Dict[str, str]] = {
    "money": {
        "label": "Money",
        # Word boundaries on the currency codes: "Europe/Paris" is not EUR.
        "pattern": r"\bawards?\b|\bgrant\b|\bfunds?\b|\bfunding\b|"
                   r"stipend|\bcash\b|\bEUR\b|€|\$|\bUSD\b|\bEGP\b|\bGBP\b|"
                   r"budget of up to|financial support|seed capital|"
                   r"prize (?:of|money|pool|worth)",
        # "prior grant funding" is the applicant's money, not the fund's.
        "exclude": r"prior grant|previously funded|already (?:been )?funded|co-?fund|"
                   r"existing funding",
    },
    "mentorship": {
        "label": "Mentorship",
        "pattern": r"mentor|coach|advisor|adviser|advisory|tutor|office hours|"
                   r"expert support|guidance from",
    },
    "space": {
        "label": "Space",
        "pattern": r"office space|coworking|co-working|premises|workspace|\bdesk\b|"
                   r"incubat|lab space|venue|facilities|laboratory access",
    },
    "credits": {
        "label": "Credits and tools",
        # Not a bare "licence": an IP-ownership rule is not a tool the fund gives.
        "pattern": r"\bcredits?\b|compute|cloud|hosting|platform access|api quota|"
                   r"software access|tooling",
    },
}

#: What it costs the applicant (kept separate from what the fund gives).
COSTS = {
    "label": "What it costs you",
    "pattern": r"\bfees?\b|tuition|deposit|co-?financ|payable|at your own expense|"
               r"self-funded|contribution from the applicant",
}

#: What the application must tell the funder.
WANTS_TO_KNOW = {
    "label": "What it wants to know about you",
    "pattern": r"describe|explain|demonstrate|justify|set out|outline|detail|"
               r"provide evidence|\bshow\b|\bbudget\b|repository|demo link|prototype",
}

#: What the fund will ask for at or after submission.
ASKS_LATER = {
    "label": "What it will ask for later",
    "pattern": r"must accompany|before submission|at submission|"
               r"must be in place|retention period|\bannex\b|declaration|"
               r"self-assessment|waiver|terms of participation|licen[cs]e for|"
               r"final report|insurance|audit|data management plan",
}

_DEADLINE_RE = re.compile(
    r"deadline|closes|close on|closing date|no later than|submit(?:ted)? (?:by|before)|"
    r"due by|applications closed", re.I)


@dataclass
class BriefLine:
    """One quoted sentence, its chunk id, and why it landed in this section."""

    quote_id: str
    text: str
    why: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"quote_id": self.quote_id, "text": self.text, "why": self.why}


@dataclass
class Brief:
    programme_id: str
    name: str
    gives: Dict[str, List[BriefLine]] = field(default_factory=dict)
    costs: List[BriefLine] = field(default_factory=list)
    wants_to_know: List[BriefLine] = field(default_factory=list)
    asks_later: List[BriefLine] = field(default_factory=list)
    not_stated: List[Dict[str, str]] = field(default_factory=list)
    deadline_raw: str = ""
    deadline_quote_id: str = ""
    deadline_quote: str = ""
    deadline_utc: Optional[datetime] = None
    award: Optional[Dict[str, Any]] = None
    quote_count: int = 0
    #: The brief is a reading of the rulebook, never a verdict.
    is_verdict: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "programme_id": self.programme_id,
            "name": self.name,
            "gives": {key: [line.to_dict() for line in lines]
                      for key, lines in self.gives.items()},
            "costs": [line.to_dict() for line in self.costs],
            "wants_to_know": [line.to_dict() for line in self.wants_to_know],
            "asks_later": [line.to_dict() for line in self.asks_later],
            "not_stated": [dict(item) for item in self.not_stated],
            "deadline_raw": self.deadline_raw,
            "deadline_quote_id": self.deadline_quote_id,
            "deadline_quote": self.deadline_quote,
            "deadline_utc": self.deadline_utc.isoformat() if self.deadline_utc else None,
            "award": dict(self.award) if self.award else None,
            "quote_count": int(self.quote_count),
            "is_verdict": False,
        }


def _lines(chunks: Sequence[Mapping[str, str]], pattern: str,
           exclude: str = "") -> List[BriefLine]:
    compiled = re.compile(pattern, re.I)
    blocked = re.compile(exclude, re.I) if exclude else None
    out: List[BriefLine] = []
    for chunk in chunks:
        text = str(chunk.get("text", "") or "")
        if not text:
            continue
        match = compiled.search(text)
        if not match:
            continue
        if blocked is not None and blocked.search(text):
            continue
        out.append(BriefLine(quote_id=str(chunk.get("id", "")), text=text,
                             why=f"matches {match.group(0)!r}"))
    return out


def build_brief(programme: Any, snapshot: Any = None) -> Brief:
    """Read one rulebook into the brief. Never adds a fact the rulebook does not state."""
    chunks = _chunks(programme, snapshot)
    brief = Brief(programme_id=str(getattr(programme, "programme_id", "") or ""),
                  name=str(getattr(programme, "name", "") or ""))
    for key, spec in GIVES.items():
        brief.gives[key] = _lines(chunks, spec["pattern"], spec.get("exclude", ""))
    brief.costs = _lines(chunks, COSTS["pattern"])
    brief.wants_to_know = _lines(chunks, WANTS_TO_KNOW["pattern"])
    brief.asks_later = _lines(chunks, ASKS_LATER["pattern"])

    for key, spec in GIVES.items():
        if not brief.gives[key]:
            brief.not_stated.append({
                "section": f"gives.{key}",
                "statement": (f"The rulebook does not state whether the fund offers "
                              f"{spec['label'].lower()}."),
            })
    if not brief.costs:
        brief.not_stated.append({
            "section": "costs",
            "statement": "The rulebook states no cost the applicant has to pay.",
        })
    if not brief.wants_to_know:
        brief.not_stated.append({
            "section": "wants_to_know",
            "statement": ("The rulebook does not state what the application has to tell "
                          "the funder."),
        })
    if not brief.asks_later:
        brief.not_stated.append({
            "section": "asks_later",
            "statement": ("The rulebook does not state anything it will ask for at or "
                          "after submission."),
        })

    brief.deadline_raw = str(getattr(programme, "deadline_raw", "") or "")
    for chunk in chunks:
        if _DEADLINE_RE.search(str(chunk.get("text", "") or "")):
            brief.deadline_quote_id = str(chunk.get("id", ""))
            brief.deadline_quote = str(chunk.get("text", "") or "")
            break
    deadline_utc = getattr(programme, "deadline_utc", None)
    if isinstance(deadline_utc, datetime):
        brief.deadline_utc = (deadline_utc if deadline_utc.tzinfo
                              else deadline_utc.replace(tzinfo=timezone.utc))
    if not brief.deadline_raw and not brief.deadline_quote:
        brief.not_stated.append({
            "section": "deadline",
            "statement": "The rulebook states no deadline.",
        })

    award = award_from_rulebook(programme, snapshot)
    brief.award = award
    if award is None:
        brief.not_stated.append({
            "section": "award",
            "statement": "The rulebook states no award amount.",
        })
    brief.quote_count = (
        sum(len(lines) for lines in brief.gives.values())
        + len(brief.costs) + len(brief.wants_to_know) + len(brief.asks_later)
    )
    return brief


def render_markdown(brief: Brief) -> str:
    """The brief as a page: every line quoted, every gap named."""
    lines = [f"# Fund brief - {brief.name}", ""]
    if brief.award:
        lines.append(f"- Award: {brief.award['amount']:.0f} {brief.award['currency']} "
                     f"[{brief.award['quote_id']}]"
                     + (" (a cap)" if brief.award.get("is_cap") else ""))
    if brief.deadline_quote_id:
        lines.append(f"- Deadline: {brief.deadline_raw or 'as quoted'} "
                     f"[{brief.deadline_quote_id}]")
    lines.append("")
    lines += ["## What the fund gives", ""]
    for key, spec in GIVES.items():
        lines.append(f"**{spec['label']}**")
        rows = brief.gives.get(key) or []
        if not rows:
            lines.append("- _not stated in the rulebook_")
        for row in rows:
            lines.append(f"- [{row.quote_id}] \"{row.text}\"")
        lines.append("")
    lines += ["## What it costs you", ""]
    if not brief.costs:
        lines.append("- _not stated in the rulebook_")
    for row in brief.costs:
        lines.append(f"- [{row.quote_id}] \"{row.text}\"")
    lines += ["", "## What it wants to know about you", ""]
    if not brief.wants_to_know:
        lines.append("- _not stated in the rulebook_")
    for row in brief.wants_to_know:
        lines.append(f"- [{row.quote_id}] \"{row.text}\"")
    lines += ["", "## What it will ask for later", ""]
    if not brief.asks_later:
        lines.append("- _not stated in the rulebook_")
    for row in brief.asks_later:
        lines.append(f"- [{row.quote_id}] \"{row.text}\"")
    if brief.not_stated:
        lines += ["", "## Not stated", ""]
        for item in brief.not_stated:
            lines.append(f"- {item['statement']}")
    lines += ["", "> Every line above is the rulebook's own sentence. Nothing is a "
              "verdict: eligibility is decided by the audit and the human checkpoint.", ""]
    return "\n".join(lines)

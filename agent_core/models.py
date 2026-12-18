"""Dataclasses, enums and JSON round-trip for Anxiety Fighter's deterministic core.

Pure standard library. No Streamlit, no OpenBot, no network.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional


class Evidence(float, Enum):
    """Evidence strength. The float value is the multiplier used by scoring."""

    VERIFIED = 1.0
    PARTIAL = 0.5
    UNCLEAR = 0.25
    MISSING = 0.0


class Gate(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    CONDITIONAL = "CONDITIONAL"
    #: Nothing was assessed: no eligibility rule was extracted from the rulebook.
    #: A gate over zero rules is never a PASS (see scoring.eligibility_gate).
    NOT_ASSESSED = "NOT_ASSESSED"


class MissingCitation(ValueError):
    """A requirement was built without a usable [R-xx] citation."""


class RationaleTooShort(ValueError):
    """An override/flag rationale is under 15 characters."""


class CheckpointLocked(RuntimeError):
    """A gated action was attempted while the human checkpoint is still locked."""


MIN_RATIONALE_CHARS = 15


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _dt(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(str(value))


@dataclass
class RuleChunk:
    id: str
    text: str
    char_start: int
    char_end: int

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "text": self.text,
                "char_start": self.char_start, "char_end": self.char_end}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "RuleChunk":
        return cls(id=d["id"], text=d["text"],
                   char_start=int(d["char_start"]), char_end=int(d["char_end"]))


@dataclass
class RuleSnapshot:
    programme_id: str
    name: str
    source_url: str
    fetched_at_utc: datetime
    raw_text: str
    redacted_text: str
    pii_redactions: int
    chunks: List[RuleChunk] = field(default_factory=list)

    def chunk_map(self) -> Dict[str, str]:
        return {c.id: c.text for c in self.chunks}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "programme_id": self.programme_id,
            "name": self.name,
            "source_url": self.source_url,
            "fetched_at_utc": _iso(self.fetched_at_utc),
            "raw_text": self.raw_text,
            "redacted_text": self.redacted_text,
            "pii_redactions": self.pii_redactions,
            "chunks": [c.to_dict() for c in self.chunks],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "RuleSnapshot":
        return cls(
            programme_id=d["programme_id"],
            name=d["name"],
            source_url=d["source_url"],
            fetched_at_utc=_dt(d["fetched_at_utc"]),
            raw_text=d["raw_text"],
            redacted_text=d["redacted_text"],
            pii_redactions=int(d.get("pii_redactions", 0)),
            chunks=[RuleChunk.from_dict(c) for c in d.get("chunks", [])],
        )


@dataclass
class Requirement:
    id: str
    text: str
    quote_id: str
    kind: Literal["general", "legal"]
    weight: Literal[1, 2, 3]
    evidence: Evidence
    note: str = ""
    hours_to_fix: float = 1.0

    def __post_init__(self) -> None:
        if not self.quote_id or str(self.quote_id).strip().upper() == "UNKNOWN":
            raise MissingCitation(
                f"Requirement {self.id!r} has no verifiable citation "
                f"(quote_id={self.quote_id!r})"
            )
        if self.kind not in ("general", "legal"):
            raise ValueError(f"kind must be 'general' or 'legal', got {self.kind!r}")
        if int(self.weight) not in (1, 2, 3):
            raise ValueError(f"weight must be 1, 2 or 3, got {self.weight!r}")
        self.weight = int(self.weight)  # type: ignore[assignment]
        if not isinstance(self.evidence, Evidence):
            self.evidence = Evidence(self.evidence)
        self.hours_to_fix = float(self.hours_to_fix)

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "text": self.text, "quote_id": self.quote_id,
                "kind": self.kind, "weight": self.weight,
                "evidence": self.evidence.name, "note": self.note,
                "hours_to_fix": self.hours_to_fix}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Requirement":
        return cls(id=d["id"], text=d["text"], quote_id=d["quote_id"],
                   kind=d["kind"], weight=int(d["weight"]),
                   evidence=Evidence[d["evidence"]] if isinstance(d["evidence"], str)
                   else Evidence(d["evidence"]),
                   note=d.get("note", ""),
                   hours_to_fix=float(d.get("hours_to_fix", 1.0)))


@dataclass
class HardRule:
    id: str
    text: str
    quote_id: str
    satisfied: Optional[bool]
    unclear_reason: str = ""

    def __post_init__(self) -> None:
        if self.satisfied is None and not str(self.unclear_reason).strip():
            raise ValueError(
                f"HardRule {self.id!r}: satisfied=None requires a non-empty unclear_reason"
            )

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "text": self.text, "quote_id": self.quote_id,
                "satisfied": self.satisfied, "unclear_reason": self.unclear_reason}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "HardRule":
        return cls(id=d["id"], text=d["text"], quote_id=d["quote_id"],
                   satisfied=d["satisfied"], unclear_reason=d.get("unclear_reason", ""))


@dataclass
class Programme:
    programme_id: str
    name: str
    source_url: str = ""
    deadline_raw: str = ""
    deadline_utc: Optional[datetime] = None
    timezone: str = "Europe/Paris"
    raw_text: str = ""
    hard_rules: List[HardRule] = field(default_factory=list)
    requirements: List[Requirement] = field(default_factory=list)
    rubric_inputs: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "programme_id": self.programme_id, "name": self.name,
            "source_url": self.source_url, "deadline_raw": self.deadline_raw,
            "deadline_utc": _iso(self.deadline_utc), "timezone": self.timezone,
            "raw_text": self.raw_text,
            "hard_rules": [h.to_dict() for h in self.hard_rules],
            "requirements": [r.to_dict() for r in self.requirements],
            "rubric_inputs": dict(self.rubric_inputs),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Programme":
        return cls(
            programme_id=d["programme_id"], name=d["name"],
            source_url=d.get("source_url", ""), deadline_raw=d.get("deadline_raw", ""),
            deadline_utc=_dt(d.get("deadline_utc")), timezone=d.get("timezone", "Europe/Paris"),
            raw_text=d.get("raw_text", ""),
            hard_rules=[HardRule.from_dict(h) for h in d.get("hard_rules", [])],
            requirements=[Requirement.from_dict(r) for r in d.get("requirements", [])],
            rubric_inputs=dict(d.get("rubric_inputs", {})),
        )


@dataclass
class FounderProfile:
    name: str
    age: int
    country: str
    entity_type: str
    enrolled_student: bool
    team_size: int
    hours_available: float
    monthly_budget: float = 0.0
    evidence_items: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.hours_available = float(self.hours_available)
        if self.hours_available < 0:
            self.hours_available = 0.0
        self.monthly_budget = float(self.monthly_budget)
        self.age = int(self.age)
        self.team_size = int(self.team_size)

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "age": self.age, "country": self.country,
                "entity_type": self.entity_type,
                "enrolled_student": bool(self.enrolled_student),
                "team_size": self.team_size,
                "hours_available": self.hours_available,
                "monthly_budget": self.monthly_budget,
                "evidence_items": dict(self.evidence_items)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FounderProfile":
        return cls(name=d["name"], age=int(d["age"]), country=d["country"],
                   entity_type=d["entity_type"],
                   enrolled_student=bool(d["enrolled_student"]),
                   team_size=int(d["team_size"]),
                   hours_available=float(d["hours_available"]),
                   monthly_budget=float(d.get("monthly_budget", 0.0)),
                   evidence_items=dict(d.get("evidence_items", {})))


@dataclass
class Decision:
    row_id: str
    action: Literal["confirm", "override", "flag"]
    rationale: str
    decided_at_utc: datetime

    def to_dict(self) -> Dict[str, Any]:
        return {"row_id": self.row_id, "action": self.action,
                "rationale": self.rationale, "decided_at_utc": _iso(self.decided_at_utc)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Decision":
        return cls(row_id=d["row_id"], action=d["action"], rationale=d["rationale"],
                   decided_at_utc=_dt(d["decided_at_utc"]))


@dataclass
class CheckpointState:
    locked: bool = True
    decisions: Dict[str, Decision] = field(default_factory=dict)
    signed_off_by: Optional[str] = None
    signed_off_at: Optional[datetime] = None
    responsibility_checked: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"locked": bool(self.locked),
                "decisions": {k: v.to_dict() for k, v in self.decisions.items()},
                "signed_off_by": self.signed_off_by,
                "signed_off_at": _iso(self.signed_off_at),
                "responsibility_checked": bool(self.responsibility_checked)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "CheckpointState":
        return cls(locked=bool(d.get("locked", True)),
                   decisions={k: Decision.from_dict(v)
                              for k, v in d.get("decisions", {}).items()},
                   signed_off_by=d.get("signed_off_by"),
                   signed_off_at=_dt(d.get("signed_off_at")),
                   responsibility_checked=bool(d.get("responsibility_checked", False)))


@dataclass
class FollowUp:
    """One line of the follow-up tracker: what went out, what is next, what came back.

    Dates are ISO calendar dates (`YYYY-MM-DD`) or empty strings; `followup.py`
    validates them on the way in. Nothing here sends or schedules anything.
    """

    entry_id: str
    programme_id: str
    programme_name: str = ""
    submitted_at: str = ""
    submitted_to: str = ""
    next_action: str = ""
    next_action_due: str = ""
    feedback: str = ""
    created_at_utc: Optional[datetime] = None
    updated_at_utc: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {"entry_id": self.entry_id, "programme_id": self.programme_id,
                "programme_name": self.programme_name,
                "submitted_at": self.submitted_at, "submitted_to": self.submitted_to,
                "next_action": self.next_action,
                "next_action_due": self.next_action_due,
                "feedback": self.feedback,
                "created_at_utc": _iso(self.created_at_utc),
                "updated_at_utc": _iso(self.updated_at_utc)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FollowUp":
        return cls(entry_id=str(d.get("entry_id", "")),
                   programme_id=str(d.get("programme_id", "")),
                   programme_name=str(d.get("programme_name", "")),
                   submitted_at=str(d.get("submitted_at", "")),
                   submitted_to=str(d.get("submitted_to", "")),
                   next_action=str(d.get("next_action", "")),
                   next_action_due=str(d.get("next_action_due", "")),
                   feedback=str(d.get("feedback", "")),
                   created_at_utc=_dt(d.get("created_at_utc")),
                   updated_at_utc=_dt(d.get("updated_at_utc")))


@dataclass
class AuditRecord:
    ts_utc: datetime
    event: str
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"ts_utc": _iso(self.ts_utc), "event": self.event,
                "payload": dict(self.payload)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AuditRecord":
        return cls(ts_utc=_dt(d["ts_utc"]), event=d["event"],
                   payload=dict(d.get("payload", {})))


@dataclass
class SessionState:
    run_id: str
    profile: FounderProfile
    programmes: List[Programme] = field(default_factory=list)
    scores: Dict[str, Any] = field(default_factory=dict)
    checkpoint: CheckpointState = field(default_factory=CheckpointState)
    audit: List[AuditRecord] = field(default_factory=list)
    fallback_tier: int = 1
    #: The founder path's own records: the follow-up tracker, and the answers the
    #: founder typed into the business-model interview. Both are optional, so a
    #: state.json written before this layer existed still loads.
    followups: List[FollowUp] = field(default_factory=list)
    founder_path: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"run_id": self.run_id, "profile": self.profile.to_dict(),
                "programmes": [p.to_dict() for p in self.programmes],
                "scores": dict(self.scores),
                "checkpoint": self.checkpoint.to_dict(),
                "audit": [a.to_dict() for a in self.audit],
                "fallback_tier": int(self.fallback_tier),
                "followups": [f.to_dict() for f in self.followups],
                "founder_path": dict(self.founder_path)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SessionState":
        return cls(run_id=d["run_id"],
                   profile=FounderProfile.from_dict(d["profile"]),
                   programmes=[Programme.from_dict(p) for p in d.get("programmes", [])],
                   scores=dict(d.get("scores", {})),
                   checkpoint=CheckpointState.from_dict(d.get("checkpoint", {})),
                   audit=[AuditRecord.from_dict(a) for a in d.get("audit", [])],
                   fallback_tier=int(d.get("fallback_tier", 1)),
                   followups=[FollowUp.from_dict(f) for f in d.get("followups", [])],
                   founder_path=dict(d.get("founder_path", {})))

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False)

    @classmethod
    def from_json(cls, payload: str) -> "SessionState":
        return cls.from_dict(json.loads(payload))

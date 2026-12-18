"""Mandatory human checkpoint: hard lock, decisions, 15-char rationale, sign-off."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .models import (MIN_RATIONALE_CHARS, CheckpointLocked, Decision, Evidence,
                     RationaleTooShort)

BLOCKED_ACTIONS = ("export", "drill", "verdict")
#: The only actions the lock lets through. Anything not named here is denied while
#: locked, so a gated action someone adds later cannot leak by being unlisted.
ALLOWED_WHILE_LOCKED = ("score", "ingest", "extract", "audit")
VALID_ACTIONS = ("confirm", "override", "flag")


def pending_items(state: Any) -> List[str]:
    """Row ids that need a human decision: MISSING/UNCLEAR evidence, or failed/unclear hard rules."""
    rows: List[str] = []
    for programme in getattr(state, "programmes", []) or []:
        for req in getattr(programme, "requirements", []) or []:
            if req.evidence in (Evidence.MISSING, Evidence.UNCLEAR):
                rows.append(req.id)
        for rule in getattr(programme, "hard_rules", []) or []:
            if rule.satisfied is not True:
                rows.append(rule.id)
    seen: set = set()
    ordered: List[str] = []
    for row in rows:
        if row not in seen:
            seen.add(row)
            ordered.append(row)
    return ordered


def record_decision(cp: Any, row_id: str, action: str,
                    rationale: str = "") -> Decision:
    """Record one row decision. Override/flag need >= 15 characters of rationale."""
    action = (action or "").strip().lower()
    if action not in VALID_ACTIONS:
        raise ValueError(f"action must be one of {VALID_ACTIONS}, got {action!r}")
    rationale = (rationale or "").strip()
    if action in ("override", "flag") and len(rationale) < MIN_RATIONALE_CHARS:
        raise RationaleTooShort(
            f"Rationale for {action!r} must be at least {MIN_RATIONALE_CHARS} "
            f"characters (got {len(rationale)})"
        )
    decision = Decision(row_id=str(row_id), action=action, rationale=rationale,
                        decided_at_utc=datetime.now(timezone.utc))
    cp.decisions[str(row_id)] = decision
    return decision


def sign_off(cp: Any, user_name: str, pending_ids: Sequence[str],
             responsibility_checked: bool = True) -> Any:
    """Unlock the checkpoint. Every pending row must carry a decision first."""
    name = (user_name or "").strip()
    if not name:
        raise ValueError("A signer name is required to sign off")
    if not responsibility_checked:
        raise ValueError("The 'I take responsibility for this decision' box must be checked")
    missing = [row for row in pending_ids if row not in cp.decisions]
    if missing:
        raise ValueError(f"Cannot sign off: {len(missing)} row(s) still undecided: "
                         f"{', '.join(missing)}")
    cp.locked = False
    cp.signed_off_by = name
    cp.signed_off_at = datetime.now(timezone.utc)
    cp.responsibility_checked = True
    return cp


def assert_unlocked(cp: Any, action: str) -> None:
    """Raise CheckpointLocked unless the action is one of the four allowed while locked.

    An allowlist, not a denylist: `export`, `drill`, `verdict` and every other action
    name that is not score/ingest/extract/audit is refused while the checkpoint is
    locked. A new gated action is therefore denied by default instead of leaking.
    """
    if not getattr(cp, "locked", True):
        return
    if str(action) in ALLOWED_WHILE_LOCKED:
        return
    raise CheckpointLocked(
        f"CHECKPOINT LOCKED — {action!r} is unavailable until every BLOCKED / "
        f"MISSING / UNCLEAR row has a decision and the checkpoint is signed off. "
        f"Only {', '.join(ALLOWED_WHILE_LOCKED)} run while the checkpoint is locked."
    )


def verify_signoff(state: Any) -> List[str]:
    """Everything an 'unlocked' checkpoint has to prove before it is believed.

    A checkpoint that claims to be signed is only consistent when a named signer, a
    timestamp, the responsibility checkbox and a decision for every pending row are all
    present. Returns the list of problems; an empty list means the sign-off holds.
    """
    cp = getattr(state, "checkpoint", None)
    if cp is None:
        return ["the state carries no checkpoint"]
    if getattr(cp, "locked", True):
        return []
    problems: List[str] = []
    if not str(getattr(cp, "signed_off_by", "") or "").strip():
        problems.append("no signer name is recorded")
    if getattr(cp, "signed_off_at", None) is None:
        problems.append("no sign-off timestamp is recorded")
    if getattr(cp, "responsibility_checked", False) is not True:
        problems.append("the responsibility box was never ticked")
    decisions = getattr(cp, "decisions", {}) or {}
    undecided = [row for row in pending_items(state) if str(row) not in decisions]
    if undecided:
        problems.append(
            f"no decision recorded for {len(undecided)} pending row(s): "
            + ", ".join(str(row) for row in undecided)
        )
    return problems


def relock_if_unverified(state: Any) -> List[str]:
    """Re-lock a checkpoint that claims a sign-off it cannot support. Returns the problems.

    Used on resume: a hand-edited `state.json` can say `locked: false`, but it cannot
    produce the decisions, the responsibility flag and the timestamp a real sign-off
    leaves behind, so the lock goes back on and the panel asks a human again.
    """
    problems = verify_signoff(state)
    if problems:
        cp = getattr(state, "checkpoint", None)
        if cp is not None:
            cp.locked = True
            cp.signed_off_by = None
            cp.signed_off_at = None
            cp.responsibility_checked = False
    return problems

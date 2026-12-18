"""Blocker resolution, scenario scores and expected value of applying."""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .models import Evidence, Programme, Requirement
from .scoring import evaluate


def resolve_blockers(programme: Programme, resolved_ids: Iterable[str]) -> Programme:
    """Return a copy with the named rows resolved (requirements verified, hard rules met)."""
    wanted = {str(i) for i in (resolved_ids or [])}
    requirements: List[Requirement] = []
    for req in programme.requirements:
        if req.id in wanted and req.evidence is not Evidence.VERIFIED:
            requirements.append(replace(req, evidence=Evidence.VERIFIED))
        else:
            requirements.append(replace(req))
    hard_rules = [replace(h, satisfied=True, unclear_reason="")
                  if h.id in wanted else replace(h)
                  for h in programme.hard_rules]
    return replace(programme, requirements=requirements, hard_rules=hard_rules)


def scenario_scores(programme: Programme, profile: Any) -> Dict[str, Any]:
    """Fit score now, with every blocker resolved, and in the best case."""
    now = evaluate(profile, programme)
    blocker_ids = [r.id for r in programme.requirements
                   if r.evidence is not Evidence.VERIFIED]
    blocker_ids += [h.id for h in programme.hard_rules if h.satisfied is not True]
    resolved = evaluate(profile, resolve_blockers(programme, blocker_ids))
    best = evaluate(profile, resolve_blockers(
        programme, [r.id for r in programme.requirements]
        + [h.id for h in programme.hard_rules]))
    return {"now": now["F_prog"], "blockers_resolved": resolved["F_prog"],
            "best_case": best["F_prog"], "blockers": blocker_ids}


def ev_of_applying(fit: float, hours_required: float, p_win: float = 0.05) -> float:
    """ESTIMATE: expected fit points per hour of effort = fit * p_win / hours_required."""
    hours = float(hours_required)
    if hours <= 0:
        hours = 0.5
    return round(float(fit) * float(p_win) / hours, 4)

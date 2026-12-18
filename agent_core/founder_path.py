"""The founder path: the layer above the audit, and where the checkpoint still bites.

A founder's journey is longer than the audit. Before applying they need to know
which programme suits them, what the fund gives, what it wants, and how the money
would be spent. After applying they need to track what went out and what came back.
This module is the one entry point the panel uses for all of it, so the gate line
is written down in exactly one place:

VIEWS - the shortlist, the fund brief, the budget proposal, the business-model
sheet and the follow-up tracker - are built from the core's own scores and the
rulebook's own sentences. They carry no GO / NO-GO, no commitment and no export.
They are readable while the checkpoint is locked, exactly like the scorecard
already is, because they add no decision the checkpoint guards.

EXPORTS - every file this layer writes - call `checkpoint.assert_unlocked(cp,
"export")` before opening the file, so a locked run writes nothing at all.

The verdict, the action plan, the drill and the audit export are untouched: they
stay behind the same lock, in the same module, with the same tests.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from . import advice as advice_module
from . import brief as brief_module
from . import budget as budget_module
from . import business_model as business_module
from . import costs as costs_module
from . import economics as economics_module
from . import refresh as refresh_module
from . import scenarios as scenarios_module
from . import usecases as usecases_module
from .checkpoint import assert_unlocked
from .matching import Shortlist, rank_programmes

#: The stages of the founder path, in the order the panel shows them. `gated` says
#: whether the stage's output is a file that needs the checkpoint.
STAGES: Sequence[Dict[str, Any]] = (
    {"id": "matching", "label": "Which programme suits me",
     "module": "agent_core.matching", "before_audit": True, "gated_export": True},
    {"id": "fund_brief", "label": "What the fund gives and wants",
     "module": "agent_core.brief", "before_audit": True, "gated_export": True},
    {"id": "budget_plan", "label": "How to spend the award",
     "module": "agent_core.budget", "before_audit": True, "gated_export": True},
    {"id": "business_model", "label": "Who pays, and for what",
     "module": "agent_core.business_model", "before_audit": True, "gated_export": True},
    {"id": "use_cases", "label": "Use cases and the best case",
     "module": "agent_core.usecases", "before_audit": True, "gated_export": True},
    {"id": "costs_and_odds", "label": "What it costs, and the odds",
     "module": "agent_core.scenarios", "before_audit": True, "gated_export": True},
    {"id": "follow_up", "label": "What went out, what came back",
     "module": "agent_core.followup", "before_audit": False, "gated_export": True},
)


def shortlist(profile: Any, programmes: Sequence[Any],
              now_utc: Any = None,
              chunk_maps: Optional[Mapping[str, Mapping[str, str]]] = None,
              as_of: Optional[Mapping[str, Any]] = None) -> Shortlist:
    """The ranked shortlist, scored on the same core the audit uses."""
    return rank_programmes(profile, programmes, now_utc=now_utc,
                           chunk_maps=chunk_maps, as_of=as_of)


def briefs(programmes: Sequence[Any],
           snapshots: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """One fund brief per programme, keyed by programme id."""
    out: Dict[str, Any] = {}
    for programme in programmes or []:
        if programme is None:
            continue
        pid = str(getattr(programme, "programme_id", "") or "")
        snapshot = (snapshots or {}).get(pid)
        out[pid] = brief_module.build_brief(programme, snapshot)
    return out


def budget_plan(programme: Any, award_amount: Optional[float] = None,
                snapshot: Any = None,
                extra_categories: Optional[Sequence[Mapping[str, Any]]] = None
                ) -> budget_module.BudgetPlan:
    """A proposal across the fund's cost categories, every line quoted."""
    return budget_module.plan_from_rulebook(programme, award_amount=award_amount,
                                            snapshot=snapshot,
                                            extra_categories=extra_categories)


def business_sheet(programme: Any, answers: Optional[Mapping[str, str]] = None,
                   snapshot: Any = None) -> business_module.Sheet:
    """The fixed interview, with the founder's own answers against the fund's criteria."""
    return business_module.build_sheet(programme, answers=answers, snapshot=snapshot)


def economics(answers: Optional[Mapping[str, Any]] = None,
              currency: str = "") -> Dict[str, Any]:
    """The founder's four numbers turned into the figures a funder reads."""
    return economics_module.compute(answers or {}, currency=currency)


def criteria(programme: Any, answers: Optional[Mapping[str, Any]] = None,
             snapshot: Any = None, currency: str = "") -> List[Any]:
    """Every fund rule that sets a bar, beside the founder's computed number."""
    return economics_module.criteria_checks(programme, answers or {},
                                            snapshot=snapshot, currency=currency)


def use_cases(programme: Any, answers: Optional[Mapping[str, str]] = None,
              snapshot: Any = None, currency: str = "",
              limit: int = usecases_module.MAX_USE_CASES) -> List[Any]:
    """Suggested use cases: the founder's words plus the rulebook's own sentence."""
    return usecases_module.build_use_cases(programme, answers=answers, snapshot=snapshot,
                                           currency=currency, limit=limit)


def best_case(programme: Any, answers: Optional[Mapping[str, str]] = None,
              award_amount: Optional[float] = None, snapshot: Any = None,
              currency: str = "") -> Any:
    """The arithmetic best case: what the award buys, what is due when, what the
    founder's own numbers reach by the rulebook's own milestone."""
    return usecases_module.build_best_case(programme, answers=answers,
                                           award_amount=award_amount,
                                           snapshot=snapshot, currency=currency)


def export_use_cases(checkpoint: Any, cases: Sequence[Any], case: Any,
                     path: str | Path, programme_name: str = "") -> str:
    from .usecases import render_markdown
    return write_text_if_unlocked(checkpoint, path,
                                  render_markdown(cases, case, programme_name))


def costs(answers: Optional[Mapping[str, Any]] = None, currency: str = "",
          extra_lines: Optional[Sequence[Mapping[str, Any]]] = None,
          award_amount: Optional[float] = None) -> Dict[str, Any]:
    """The founder's own cost to apply, itemised, with the arithmetic shown."""
    return costs_module.compute(answers or {}, currency=currency,
                                extra_lines=extra_lines, award_amount=award_amount)


def go_no_go(forecast_view: Mapping[str, Any], gate: str,
             probability_floor: Optional[float] = None,
             currency: str = "") -> Dict[str, Any]:
    """The optional go / no-go suggestion. Advice only: it unlocks nothing."""
    return advice_module.go_no_go(forecast_view, gate,
                                  probability_floor=probability_floor,
                                  currency=currency)


def forecast(programme: Any, scores: Mapping[str, Any],
             award_amount: Optional[float] = None,
             cost_total: Optional[float] = None,
             probabilities: Optional[Mapping[str, Any]] = None,
             snapshot: Any = None, currency: str = "",
             compliance_cost: Optional[float] = None,
             constants: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Three named outcomes, their values, and the expected value across them."""
    chunk_map = {}
    source = snapshot if snapshot is not None else getattr(programme, "snapshot", None)
    for chunk in getattr(source, "chunks", []) or []:
        chunk_map[str(getattr(chunk, "id", ""))] = str(getattr(chunk, "text", "") or "")
    return scenarios_module.forecast(
        programme, str(scores.get("gate", "NOT_ASSESSED")),
        float(scores.get("c_gen", 0.0) or 0.0), float(scores.get("c_leg", 0.0) or 0.0),
        award_amount=award_amount, cost_total=cost_total,
        probabilities=probabilities, chunk_map=chunk_map, currency=currency,
        compliance_cost=compliance_cost, constants=constants)


def refresh(programme: Any, profile: Any, url: str = "", snapshot: Any = None,
            fetch: Optional[Any] = None) -> Any:
    """Re-fetch one rulebook over plain HTTP, diff it, and re-score what changed."""
    return refresh_module.refresh_programme(programme, profile, url=url,
                                            snapshot=snapshot, fetch=fetch)


def export_costs(checkpoint: Any, costs_view: Mapping[str, Any], path: str | Path,
                 programme_name: str = "") -> str:
    return write_text_if_unlocked(checkpoint, path,
                                  costs_module.render_markdown(dict(costs_view),
                                                               programme_name))


def export_forecast(checkpoint: Any, forecast_view: Mapping[str, Any], path: str | Path,
                    programme_name: str = "") -> str:
    return write_text_if_unlocked(checkpoint, path,
                                  scenarios_module.render_markdown(dict(forecast_view),
                                                                   programme_name))


def export_refresh(checkpoint: Any, report: Any, path: str | Path,
                   programme_name: str = "") -> str:
    return write_text_if_unlocked(checkpoint, path,
                                  refresh_module.render_markdown(report, programme_name))


def answers_for(state: Any, programme_id: str) -> Dict[str, str]:
    """The business-model answers already recorded on this run state."""
    stored = (getattr(state, "founder_path", {}) or {}).get("business_model", {}) or {}
    return dict(stored.get(str(programme_id), {}) or {})


def record_answers(state: Any, programme_id: str, answers: Mapping[str, str]) -> Dict[str, str]:
    """Store the founder's answers on the run state (they travel in state.json)."""
    if not hasattr(state, "founder_path"):
        raise ValueError("this run state cannot hold founder-path notes")
    path = dict(getattr(state, "founder_path", {}) or {})
    models = dict(path.get("business_model", {}) or {})
    models[str(programme_id)] = {str(k): str(v) for k, v in (answers or {}).items()}
    path["business_model"] = models
    state.founder_path = path
    return models[str(programme_id)]


def record_shortlist(state: Any, ranked: Shortlist) -> Dict[str, Any]:
    """Keep the shortlist on the run state so state.json carries what was ranked."""
    if not hasattr(state, "founder_path"):
        raise ValueError("this run state cannot hold founder-path notes")
    path = dict(getattr(state, "founder_path", {}) or {})
    path["shortlist"] = ranked.to_dict()
    state.founder_path = path
    return path["shortlist"]


def write_text_if_unlocked(checkpoint: Any, path: str | Path, text: str) -> str:
    """Write a founder-path file only when the checkpoint is signed off.

    `assert_unlocked` runs BEFORE the file is opened, so a locked run leaves no
    file behind - the same contract as `agent_core.audit.export`.
    """
    assert_unlocked(checkpoint, "export")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return str(target)


def export_shortlist(checkpoint: Any, ranked: Shortlist, path: str | Path,
                     profile: Any = None) -> str:
    """The shortlist as markdown, written only when the checkpoint is signed."""
    from .matching import render_markdown
    return write_text_if_unlocked(checkpoint, path, render_markdown(ranked, profile))


def export_brief(checkpoint: Any, brief: Any, path: str | Path) -> str:
    from .brief import render_markdown
    return write_text_if_unlocked(checkpoint, path, render_markdown(brief))


def export_budget(checkpoint: Any, plan: Any, path: str | Path,
                  programme_name: str = "") -> str:
    return write_text_if_unlocked(checkpoint, path,
                                  budget_module.render_markdown(plan, programme_name))


def export_business_sheet(checkpoint: Any, sheet: Any, path: str | Path) -> str:
    return write_text_if_unlocked(checkpoint, path,
                                  business_module.render_markdown(sheet))


def export_followups(checkpoint: Any, state: Any, path: str | Path,
                     today: Any = None) -> str:
    from .followup import render_markdown
    return write_text_if_unlocked(checkpoint, path, render_markdown(state, today))


def stage_of(module_name: str) -> Optional[Dict[str, Any]]:
    """The stage record for a module, for the panel's rail and the coverage table."""
    for stage in STAGES:
        if stage["module"] == module_name:
            return dict(stage)
    return None


def audit_hint(state: Any) -> str:
    """One line for the panel: what the checkpoint still wants before files can be written."""
    checkpoint = getattr(state, "checkpoint", None)
    if checkpoint is None:
        return "no checkpoint on this run"
    if not getattr(checkpoint, "locked", True):
        return "checkpoint signed: founder-path exports are unlocked"
    return ("checkpoint locked: the founder path can be read, but nothing it writes is "
            "available until a named human signs")

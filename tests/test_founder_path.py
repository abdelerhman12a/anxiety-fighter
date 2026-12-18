"""Tests for the founder path: matching, fund brief, budget plan, business model, follow-up.

The audit's own suite (tests/test_core.py, test_integration.py, test_reliability.py)
is untouched and must keep passing: this layer is added above it, not inside it.
These tests pin four things:

1. every number the founder path shows is the audit's number or the rulebook's number;
2. every claim quotes a real [R-xx] chunk, and a gap is named as a gap;
3. the ranking order is the four declared keys, with a reason on every row;
4. nothing the founder path writes can happen while the checkpoint is locked.
"""
from __future__ import annotations

import json
import pathlib
import sys
from datetime import date, datetime, timedelta, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import demo_replay as pipeline  # noqa: E402
from agent_core import (brief, budget, business_model, followup,  # noqa: E402
                        founder_path, matching)
from agent_core.models import (CheckpointLocked, Evidence, FounderProfile,  # noqa: E402
                               HardRule, Programme, SessionState)

RUNS = ROOT / "runs" / "test"


# --------------------------------------------------------------------- helpers
def fixture(programme_id: str) -> dict:
    for record in pipeline.load_fixtures():
        if record["programme_id"] == programme_id:
            return record
    raise AssertionError(f"no fixture {programme_id}")


def run(programme_id: str) -> dict:
    record = fixture(programme_id)
    return pipeline.run_programme(pipeline.base_profile(record), record, runs_dir=RUNS)


def as_of(record: dict):
    return pipeline.to_utc(record.get("expected_as_of_utc"))


def chunk_map(result: dict) -> dict:
    return pipeline.source_map(result["snapshot"])


def signed(programme_id: str):
    """A run whose checkpoint a human has signed, so gated writes can be tested."""
    result = run(programme_id)
    state = result["state"]
    for row in pipeline.pending_rows(state):
        pipeline.apply_decisions(state, [(row["row_id"], "confirm", "")])
    pipeline.sign_off_state(state, "Faris")
    return result, state


def profile(**overrides) -> FounderProfile:
    values = dict(name="Test Founder", age=20, country="Egypt",
                  entity_type="unincorporated", enrolled_student=True,
                  team_size=2, hours_available=10.0, monthly_budget=0.0,
                  evidence_items={})
    values.update(overrides)
    return FounderProfile(**values)


def synthetic(programme_id: str, hard_rules=(), deadline_hours=None, v=0.0, a=0.0,
              u=0.0, hours_required=0.0) -> Programme:
    deadline = None
    if deadline_hours is not None:
        deadline = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc) + timedelta(
            hours=deadline_hours)
    return Programme(
        programme_id=programme_id, name=programme_id,
        deadline_raw="", deadline_utc=deadline,
        raw_text="rulebook text",
        hard_rules=list(hard_rules),
        requirements=[],
        rubric_inputs={"v_noncash": v, "a_theme": a, "u_odds": u,
                       "hours_required": hours_required},
    )


PASS_RULE = HardRule(id="H-1", text="Applicants must be enrolled students at an "
                                    "accredited institution.", quote_id="R-01",
                     satisfied=True)
FAIL_RULE = HardRule(id="H-2", text="Applicants must be incorporated legal entities "
                                    "registered in an EU Member State.", quote_id="R-04",
                     satisfied=True)
UNCLEAR_RULE = HardRule(id="H-3", text="The team may include registered entities.",
                        quote_id="R-03", satisfied=None,
                        unclear_reason="AMBIGUOUS_RULE_TEXT")
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------------ matching
def test_shortlist_reproduces_the_published_numbers_on_the_same_core():
    records = pipeline.load_fixtures()
    programmes, profiles, as_ofs, maps = [], {}, {}, {}
    for record in records:
        result = run(record["programme_id"])
        pid = record["programme_id"]
        programmes.append(result["programme"])
        profiles[pid] = pipeline.base_profile(record)
        as_ofs[pid] = as_of(record)
        maps[pid] = chunk_map(result)
    ranked = matching.rank_programmes(profiles, programmes, as_of=as_ofs, chunk_maps=maps)
    got = {row.programme_id: (row.eligibility, row.fit) for row in ranked.rows}
    assert got == {
        "hetic-2026": ("PASS", 76.56),
        "mena-youth-climate": ("CONDITIONAL", 40.07),
        "global-student-hackathon-stale": ("FAIL", 0.0),
        "eu-deeptech-seed": ("FAIL", 0.0),
    }


def test_shortlist_ranks_eligibility_before_fit():
    ranked = matching.rank_programmes(
        profile(),
        [synthetic("fail-high", [FAIL_RULE], v=100.0, a=100.0, u=100.0),
         synthetic("pass-low", [PASS_RULE])],
        now_utc=NOW,
    )
    assert [row.programme_id for row in ranked.rows] == ["pass-low", "fail-high"]
    # the failing programme has the best possible rubric inputs and still comes last:
    # eligibility is the first key, so its fit is zeroed by the FAIL gate.
    assert ranked.rows[1].fit == 0.0
    assert ranked.rows[1].eligibility == "FAIL"
    assert "below pass-low on eligibility (FAIL after PASS)" in ranked.rows[1].vs_previous


def test_rank_order_is_fit_then_time_then_deadline():
    programmes = [
        synthetic("fit-hi", [PASS_RULE], deadline_hours=200.0, v=100.0),
        synthetic("fit-lo", [PASS_RULE], deadline_hours=100.0, v=10.0),
    ]
    ranked = matching.rank_programmes(profile(), programmes, now_utc=NOW)
    assert [row.programme_id for row in ranked.rows] == ["fit-hi", "fit-lo"]
    assert "lower fit" in ranked.rows[1].vs_previous

    # equal fit and equal T_feas: the sooner deadline wins
    equal = [
        synthetic("later", [PASS_RULE], deadline_hours=300.0, v=50.0),
        synthetic("sooner", [PASS_RULE], deadline_hours=50.0, v=50.0),
    ]
    ranked = matching.rank_programmes(profile(), equal, now_utc=NOW)
    assert [row.programme_id for row in ranked.rows] == ["sooner", "later"]
    assert "later deadline" in ranked.rows[1].vs_previous

    # Two failing programmes both score fit 0.0, so the third key decides: the one
    # whose required hours fit inside the founder's week ranks first.
    hours = [
        synthetic("tight", [FAIL_RULE], deadline_hours=100.0, hours_required=100.0),
        synthetic("fits", [FAIL_RULE], deadline_hours=100.0, hours_required=10.0),
    ]
    ranked = matching.rank_programmes(profile(), hours, now_utc=NOW)
    assert [row.programme_id for row in ranked.rows] == ["fits", "tight"]
    assert ranked.rows[0].fit == ranked.rows[1].fit == 0.0
    assert "time feasibility" in ranked.rows[1].vs_previous

    # ...and with equal fit and equal T_feas the sooner deadline decides.
    deadlines = [
        synthetic("later", [FAIL_RULE], deadline_hours=300.0),
        synthetic("sooner", [FAIL_RULE], deadline_hours=50.0),
    ]
    ranked = matching.rank_programmes(profile(), deadlines, now_utc=NOW)
    assert [row.programme_id for row in ranked.rows] == ["sooner", "later"]
    assert "later deadline" in ranked.rows[1].vs_previous


def test_not_assessed_sits_between_conditional_and_fail():
    ranked = matching.rank_programmes(
        profile(),
        [synthetic("none", []),
         synthetic("conditional", [UNCLEAR_RULE]),
         synthetic("fail", [FAIL_RULE])],
        now_utc=NOW,
    )
    assert [row.eligibility for row in ranked.rows] == [
        "CONDITIONAL", "NOT_ASSESSED", "FAIL"]
    assert "no eligibility rules could be extracted" in ranked.rows[1].eligibility_reason
    assert "not an assessment" in ranked.rows[1].eligibility_reason


def test_every_row_quotes_the_rule_that_decided_it():
    result = run("eu-deeptech-seed")
    ranked = matching.rank_programmes(
        pipeline.base_profile(fixture("eu-deeptech-seed")), [result["programme"]],
        now_utc=as_of(fixture("eu-deeptech-seed")),
        chunk_maps={"eu-deeptech-seed": chunk_map(result)},
    )
    row = ranked.rows[0]
    assert row.eligibility == "FAIL"
    assert row.deciding_quote_id == "R-04"
    assert row.deciding_quote == chunk_map(result)["R-04"]
    assert "R-04" in row.eligibility_reason
    assert row.rank_reason.startswith("Rank 1 of 1")


def test_every_row_carries_all_four_reasons_and_a_basis():
    records = pipeline.load_fixtures()
    programmes, maps, as_ofs, profiles = [], {}, {}, {}
    for record in records:
        result = run(record["programme_id"])
        pid = record["programme_id"]
        programmes.append(result["programme"])
        maps[pid] = chunk_map(result)
        as_ofs[pid] = as_of(record)
        profiles[pid] = pipeline.base_profile(record)
    ranked = matching.rank_programmes(profiles, programmes, as_of=as_ofs, chunk_maps=maps)
    assert list(ranked.basis) == list(matching.RANK_BASIS)
    for row in ranked.rows:
        assert row.rank_reason and row.eligibility_reason
        assert row.fit_reason and row.time_reason and row.deadline_reason
        assert f"Rank {row.rank} of {len(ranked.rows)}" in row.rank_reason
        assert row.to_dict()["rank"] == row.rank


def test_matching_is_deterministic_and_order_independent():
    records = pipeline.load_fixtures()
    programmes = [run(r["programme_id"])["programme"] for r in records]
    first = matching.rank_programmes(profile(), programmes, now_utc=NOW)
    second = matching.rank_programmes(profile(), list(reversed(programmes)), now_utc=NOW)
    assert first.ids() == second.ids()
    assert [r.to_dict() for r in first.rows] == [r.to_dict() for r in second.rows]


def test_as_of_moves_the_deadline_and_nothing_else():
    programme = synthetic("deadline", [PASS_RULE], deadline_hours=10.0)
    early = matching.rank_programmes(profile(), [programme], now_utc=NOW).rows[0]
    later = matching.rank_programmes(profile(), [programme],
                                     now_utc=NOW + timedelta(hours=5)).rows[0]
    assert early.hours_left == 10.0
    assert later.hours_left == 5.0
    assert early.eligibility == later.eligibility == "PASS"


def test_empty_shortlist_is_empty_not_an_error():
    ranked = matching.rank_programmes(profile(), [], now_utc=NOW)
    assert len(ranked) == 0 and ranked.rows == []
    assert "Ranked on" in matching.render_markdown(ranked)


def test_shortlist_markdown_says_it_is_not_a_verdict():
    result = run("hetic-2026")
    ranked = matching.rank_programmes(
        pipeline.base_profile(fixture("hetic-2026")), [result["programme"]],
        now_utc=as_of(fixture("hetic-2026")))
    text = matching.render_markdown(ranked, pipeline.base_profile())
    assert "HETIC 2026" in text and "76.56" in text
    assert "not a verdict" in text.lower()


# --------------------------------------------------------------------- brief
def test_brief_quotes_only_real_chunks():
    for programme_id in ("hetic-2026", "mena-youth-climate", "eu-deeptech-seed",
                         "global-student-hackathon-stale"):
        result = run(programme_id)
        source = chunk_map(result)
        built = brief.build_brief(result["programme"], result["snapshot"])
        lines = [line for rows in built.gives.values() for line in rows]
        lines += built.costs + built.wants_to_know + built.asks_later
        assert lines, programme_id
        for line in lines:
            assert line.quote_id in source, (programme_id, line.quote_id)
            assert line.text == source[line.quote_id], (programme_id, line.quote_id)


def test_brief_states_the_award_from_the_sentence_that_states_it():
    result = run("hetic-2026")
    built = brief.build_brief(result["programme"], result["snapshot"])
    assert built.award["amount"] == 10000.0
    assert built.award["currency"] == "EUR"
    assert built.award["quote_id"] == "R-08"
    assert "10,000 EUR" in built.award["quote"]
    assert built.award["is_cap"] is True


def test_brief_lists_what_it_does_not_know_as_not_stated():
    result = run("hetic-2026")
    built = brief.build_brief(result["programme"], result["snapshot"])
    assert built.gives["mentorship"] == []
    sections = {item["section"] for item in built.not_stated}
    assert {"gives.mentorship", "gives.space", "gives.credits", "costs"} <= sections
    for item in built.not_stated:
        assert "does not state" in item["statement"] or "states no" in item["statement"]
    text = brief.render_markdown(built)
    assert "not stated in the rulebook" in text


def test_brief_puts_a_cost_the_applicant_pays_under_costs():
    result = run("mena-youth-climate")
    built = brief.build_brief(result["programme"], result["snapshot"])
    assert [line.quote_id for line in built.costs] == ["R-04"]
    assert "travel fee" in built.costs[0].text
    assert built.award is None
    assert any(item["section"] == "award" for item in built.not_stated)


def test_brief_is_not_a_verdict_and_never_says_pass_or_fail():
    result = run("eu-deeptech-seed")
    built = brief.build_brief(result["programme"], result["snapshot"])
    assert built.is_verdict is False
    text = brief.render_markdown(built)
    assert "PASS" not in text and "FAIL" not in text
    assert built.to_dict()["is_verdict"] is False


def test_brief_wants_and_later_lists_pick_up_the_rulebook():
    result = run("eu-deeptech-seed")
    built = brief.build_brief(result["programme"], result["snapshot"])
    assert "R-06" in [line.quote_id for line in built.wants_to_know]
    assert "R-03" in [line.quote_id for line in built.asks_later]
    assert built.deadline_quote_id == "R-02"


# -------------------------------------------------------------------- budget
def test_budget_reconciles_to_the_award_and_quotes_the_rule():
    result = run("hetic-2026")
    plan = budget.plan_from_rulebook(result["programme"], snapshot=result["snapshot"])
    assert plan.award_amount == 10000.0
    assert plan.total == 10000.0
    assert plan.reconciles is True
    assert plan.remainder == 0.0
    allowed = [line for line in plan.lines if line.status == "allowed"]
    assert allowed and allowed[0].category == "supplier_costs"
    assert allowed[0].rule_quote_ids == ["R-08"]
    assert allowed[0].amount == 10000.0


def test_budget_never_allocates_to_an_ineligible_category():
    plan = budget.propose(
        1000.0,
        [{"name": "travel", "eligible": False, "weight": 100.0},
         {"name": "supplier_costs", "eligible": True, "weight": 1.0,
          "rule_quote_ids": ["R-08"], "rule_quotes": ["quoted"]}],
        currency="EUR",
    )
    by_name = {line.category: line for line in plan.lines}
    assert by_name["travel"].amount == 0.0
    assert by_name["travel"].status == "ineligible"
    assert by_name["supplier_costs"].amount == 1000.0
    assert plan.reconciles is True


def test_budget_does_not_treat_an_unquoted_category_as_allowed():
    categories = [{"name": "personnel", "eligible": True, "weight": 1.0},
                  {"name": "supplier_costs", "eligible": True, "weight": 1.0,
                   "rule_quote_ids": ["R-08"], "rule_quotes": ["quoted"]}]
    strict = budget.propose(100.0, categories)
    by_name = {line.category: line for line in strict.lines}
    assert by_name["personnel"].amount == 0.0
    assert by_name["personnel"].status == "unsupported"
    assert "confirm with the funder" in by_name["personnel"].note
    assert strict.total == 100.0 and strict.reconciles is True

    loose = budget.propose(100.0, categories, allow_unquoted=True)
    by_name = {line.category: line for line in loose.lines}
    assert by_name["personnel"].amount == 50.0
    assert by_name["personnel"].status == "unquoted_founder_choice"
    assert by_name["personnel"].rule_quote_ids == []
    assert loose.reconciles is True


@pytest.mark.parametrize("award", [0.01, 1.0, 100.0, 3333.33, 9999.99, 123456.78])
def test_budget_total_always_reconciles_to_the_cent(award):
    plan = budget.propose(
        award,
        [{"name": "a", "eligible": True, "weight": 3.0, "rule_quote_ids": ["R-01"]},
         {"name": "b", "eligible": True, "weight": 1.0, "rule_quote_ids": ["R-02"]},
         {"name": "c", "eligible": True, "weight": 1.0, "rule_quote_ids": ["R-03"]}],
        currency="EUR",
    )
    assert plan.reconciles is True
    assert round(sum(line.amount for line in plan.lines), 2) == round(award, 2)
    assert plan.total == round(award, 2)
    assert plan.remainder == 0.0


def test_budget_weights_are_respected_and_sum_to_the_award():
    plan = budget.propose(
        900.0,
        [{"name": "a", "eligible": True, "weight": 2.0, "rule_quote_ids": ["R-01"]},
         {"name": "b", "eligible": True, "weight": 1.0, "rule_quote_ids": ["R-02"]}],
    )
    by_name = {line.category: line for line in plan.lines}
    assert by_name["a"].amount == 600.0
    assert by_name["b"].amount == 300.0
    assert round(by_name["a"].share_pct, 1) == 66.7


def test_budget_rejects_a_negative_award_and_reports_a_zero_one():
    with pytest.raises(ValueError):
        budget.propose(-1.0, [{"name": "a", "rule_quote_ids": ["R-01"]}])
    plan = budget.propose(0.0, [{"name": "a", "rule_quote_ids": ["R-01"]}])
    assert plan.reconciles is False
    assert any("amount is zero" in note for note in plan.notes)


def test_budget_with_no_categories_allocates_nothing_and_says_why():
    plan = budget.propose(1000.0, [])
    assert plan.lines == [] and plan.total == 0.0
    assert plan.reconciles is False
    assert any("Ask the funder" in note for note in plan.notes)


def test_budget_plan_is_never_a_commitment():
    plan = budget.propose(100.0, [{"name": "a", "rule_quote_ids": ["R-01"]}])
    assert plan.is_commitment is False
    assert plan.to_dict()["is_commitment"] is False
    assert "not a commitment" in budget.render_markdown(plan)


def test_budget_reads_the_award_and_currency_off_the_rulebook():
    hetic = run("hetic-2026")
    assert budget.award_from_rulebook(hetic["programme"],
                                      hetic["snapshot"])["amount"] == 10000.0
    mena = run("mena-youth-climate")
    assert budget.award_from_rulebook(mena["programme"], mena["snapshot"]) is None
    assert budget.currency_from_rulebook(mena["programme"], mena["snapshot"]) == "EGP"


def test_budget_treats_a_fee_the_applicant_pays_as_ineligible():
    result = run("mena-youth-climate")
    detected = budget.categories_from_rulebook(result["programme"], result["snapshot"])
    by_name = {item["name"]: item for item in detected}
    assert by_name["travel"]["eligible"] is False
    assert by_name["travel"]["rule_quote_ids"] == ["R-04"]


@pytest.mark.parametrize("text,expected", [
    ("A budget of up to 10,000 EUR must be justified.", (10000.0, "EUR")),
    ("Up to EUR 5,000 per team.", (5000.0, "EUR")),
    ("A prize of €2,500 is offered.", (2500.0, "EUR")),
    ("A grant of 1,234,567 USD.", (1234567.0, "USD")),
])
def test_money_parsing(text, expected):
    pairs = budget.parse_amounts(text)
    assert pairs and (pairs[0]["amount"], pairs[0]["currency"]) == expected


# ------------------------------------------------------------ business model
def test_business_model_asks_a_fixed_set_and_never_answers_for_you():
    result = run("eu-deeptech-seed")
    sheet = business_model.build_sheet(result["programme"], snapshot=result["snapshot"])
    assert [row.question_id for row in sheet.rows] == [
        spec["id"] for spec in business_model.QUESTIONS]
    assert len(sheet.rows) == 7
    assert all(row.answered is False for row in sheet.rows)
    assert all(row.answer == "" for row in sheet.rows)
    assert sheet.generated is False
    assert sheet.unanswered == [row.question_id for row in sheet.rows]


def test_business_model_keeps_the_founders_own_words():
    result = run("eu-deeptech-seed")
    answer = "Municipal water utilities pay a yearly licence fee of 1200 EUR per site."
    sheet = business_model.build_sheet(
        result["programme"], answers={"who_pays": answer},
        snapshot=result["snapshot"])
    row = next(r for r in sheet.rows if r.question_id == "who_pays")
    assert row.answer == answer
    assert row.answered is True
    assert sheet.answered == 1
    text = business_model.render_markdown(sheet)
    assert answer in text


def test_business_model_lays_answers_against_real_criteria():
    result = run("eu-deeptech-seed")
    source = chunk_map(result)
    sheet = business_model.build_sheet(result["programme"], snapshot=result["snapshot"])
    row = next(r for r in sheet.rows if r.question_id == "first_customer")
    assert row.criteria, "the EU rulebook does mention a first paying customer"
    for criterion in row.criteria:
        assert criterion.quote_id in source
        assert criterion.text == source[criterion.quote_id]
    silent = next(r for r in sheet.rows if r.question_id == "why_they_switch")
    assert silent.criteria == []
    assert "does not ask about this directly" in silent.criteria_note


def test_business_model_reports_answers_it_cannot_use():
    result = run("hetic-2026")
    sheet = business_model.build_sheet(result["programme"],
                                       answers={"who_pays": "x", "nonsense": "y"})
    assert sheet.ignored_keys == ["nonsense"]


def test_business_model_answers_travel_in_state_json():
    result = run("hetic-2026")
    state = result["state"]
    founder_path.record_answers(state, "hetic-2026", {"who_pays": "student teams"})
    assert founder_path.answers_for(state, "hetic-2026") == {"who_pays": "student teams"}
    restored = SessionState.from_json(state.to_json())
    assert founder_path.answers_for(restored, "hetic-2026") == {
        "who_pays": "student teams"}


# ---------------------------------------------------------------- follow-up
def test_followup_entry_validates_its_dates():
    entry = followup.new_entry("hetic-2026", programme_name="HETIC",
                               submitted_at="2026-12-18", submitted_to="portal",
                               next_action="send prototype video",
                               next_action_due="2027-01-02", feedback="")
    assert entry.submitted_at == "2026-12-18"
    assert entry.entry_id.startswith("fu-hetic-2026-")
    with pytest.raises(ValueError):
        followup.new_entry("hetic-2026", submitted_at="18/12/2026")
    with pytest.raises(ValueError):
        followup.new_entry("hetic-2026", submitted_at="2026-02-31")
    with pytest.raises(ValueError):
        followup.new_entry("hetic-2026", next_action="do the thing")
    with pytest.raises(ValueError):
        followup.new_entry("")


def test_followup_tracks_what_went_out_and_what_is_next():
    result = run("hetic-2026")
    state = result["state"]
    entry = followup.new_entry("hetic-2026", programme_name="HETIC",
                               submitted_at="2026-12-18", submitted_to="HETIC portal",
                               next_action="send the prototype video",
                               next_action_due="2027-01-02")
    followup.add(state, entry)
    assert len(followup.entries(state)) == 1
    rows = followup.to_rows(state)
    assert rows[0]["programme"] == "HETIC"
    assert rows[0]["submitted"] == "2026-12-18"
    assert rows[0]["to"] == "HETIC portal"
    actions = followup.next_actions(state, today=date(2027, 1, 5))
    assert actions[0]["overdue"] is True
    assert actions[0]["days_left"] == -3
    text = followup.render_markdown(state, today=date(2027, 1, 5))
    assert "Overdue" in text and "send the prototype video" in text


def test_followup_update_and_remove():
    result = run("hetic-2026")
    state = result["state"]
    entry = followup.new_entry("hetic-2026", next_action="send video",
                               next_action_due="2027-01-02")
    followup.add(state, entry)
    updated = followup.update(state, entry.entry_id, feedback="shortlisted")
    assert updated.feedback == "shortlisted"
    assert followup.find(state, entry.entry_id).feedback == "shortlisted"
    with pytest.raises(ValueError):
        followup.update(state, entry.entry_id, submitted_on="2027-01-01")
    with pytest.raises(ValueError):
        followup.update(state, entry.entry_id, next_action_due="not-a-date")
    assert followup.remove(state, entry.entry_id) is True
    assert followup.entries(state) == []
    assert followup.remove(state, entry.entry_id) is False


def test_followups_survive_state_json_and_old_states_still_load():
    result = run("hetic-2026")
    state = result["state"]
    followup.add(state, followup.new_entry("hetic-2026", submitted_at="2026-12-18",
                                           next_action="wait", next_action_due="2027-01-02"))
    raw = state.to_json()
    restored = SessionState.from_json(raw)
    assert len(restored.followups) == 1
    assert restored.followups[0].next_action_due == "2027-01-02"
    assert restored.to_json() == raw

    old = json.loads(raw)
    old.pop("followups")
    old.pop("founder_path")
    legacy = SessionState.from_json(json.dumps(old))
    assert legacy.followups == [] and legacy.founder_path == {}


def test_followup_module_sends_nothing():
    source = (ROOT / "agent_core" / "followup.py").read_text(encoding="utf-8")
    for forbidden in ("smtplib", "requests", "urllib", "sendmail", "websocket"):
        assert forbidden not in source, forbidden


# ------------------------------------------------------- the checkpoint line
@pytest.mark.parametrize("kind", ["shortlist", "brief", "budget", "business", "followup"])
def test_every_founder_path_write_is_gated_by_the_checkpoint(kind, tmp_path):
    result = run("hetic-2026")
    state = result["state"]
    checkpoint = state.checkpoint
    assert checkpoint.locked is True
    programme = result["programme"]
    snapshot = result["snapshot"]
    ranked = matching.rank_programmes(programme and pipeline.base_profile(),
                                      [programme], now_utc=as_of(fixture("hetic-2026")))
    target = tmp_path / f"{kind}.md"
    calls = {
        "shortlist": lambda: founder_path.export_shortlist(checkpoint, ranked, target),
        "brief": lambda: founder_path.export_brief(
            checkpoint, brief.build_brief(programme, snapshot), target),
        "budget": lambda: founder_path.export_budget(
            checkpoint, budget.plan_from_rulebook(programme, snapshot=snapshot), target),
        "business": lambda: founder_path.export_business_sheet(
            checkpoint, business_model.build_sheet(programme, snapshot=snapshot), target),
        "followup": lambda: founder_path.export_followups(checkpoint, state, target),
    }
    with pytest.raises(CheckpointLocked):
        calls[kind]()
    assert not target.exists(), "a locked run wrote a file"


def test_the_same_writes_go_through_once_a_human_signs(tmp_path):
    result, state = signed("hetic-2026")
    checkpoint = state.checkpoint
    assert checkpoint.locked is False
    programme = result["programme"]
    snapshot = result["snapshot"]
    written = []
    written.append(founder_path.export_brief(
        checkpoint, brief.build_brief(programme, snapshot), tmp_path / "brief.md"))
    written.append(founder_path.export_budget(
        checkpoint, budget.plan_from_rulebook(programme, snapshot=snapshot),
        tmp_path / "budget.md", "HETIC"))
    written.append(founder_path.export_business_sheet(
        checkpoint, business_model.build_sheet(programme, snapshot=snapshot),
        tmp_path / "business.md"))
    written.append(founder_path.export_followups(checkpoint, state,
                                                 tmp_path / "followups.md"))
    for path in written:
        assert pathlib.Path(path).is_file()
        assert pathlib.Path(path).read_text(encoding="utf-8")


def test_the_founder_path_does_not_add_pending_rows():
    """The new layer must not change what the checkpoint asks a human to decide."""
    result = run("hetic-2026")
    before = pipeline.pending_rows(result["state"])
    programme = result["programme"]
    snapshot = result["snapshot"]
    matching.rank_programmes(pipeline.base_profile(), [programme],
                             now_utc=as_of(fixture("hetic-2026")))
    brief.build_brief(programme, snapshot)
    budget.plan_from_rulebook(programme, snapshot=snapshot)
    business_model.build_sheet(programme, answers={"who_pays": "x"}, snapshot=snapshot)
    founder_path.record_answers(result["state"], "hetic-2026", {"who_pays": "x"})
    after = pipeline.pending_rows(result["state"])
    assert before == after


def test_the_founder_path_cannot_reach_the_verdict_action_plan_or_drill():
    """No new module exposes a way to unlock, sign, export the audit or drill."""
    for module in (matching, brief, budget, business_model, followup, founder_path):
        for name in ("sign_off", "record_decision", "apply_decisions", "drill_for",
                     "render_audit_markdown", "export_audit", "forecast_for"):
            assert not hasattr(module, name), (module.__name__, name)


def test_founder_path_stages_are_declared_once():
    assert [stage["id"] for stage in founder_path.STAGES] == [
        "matching", "fund_brief", "budget_plan", "business_model", "use_cases",
        "costs_and_odds", "follow_up"]
    assert founder_path.stage_of("agent_core.matching")["before_audit"] is True
    assert founder_path.stage_of("agent_core.followup")["before_audit"] is False
    assert founder_path.stage_of("agent_core.nope") is None


def test_audit_hint_tracks_the_lock():
    result = run("hetic-2026")
    assert "locked" in founder_path.audit_hint(result["state"])
    _, state = signed("hetic-2026")
    assert "unlocked" in founder_path.audit_hint(state)


def test_record_shortlist_keeps_the_ranking_on_the_state():
    result = run("hetic-2026")
    ranked = matching.rank_programmes(
        pipeline.base_profile(fixture("hetic-2026")), [result["programme"]],
        now_utc=as_of(fixture("hetic-2026")))
    stored = founder_path.record_shortlist(result["state"], ranked)
    assert stored["rows"][0]["programme_id"] == "hetic-2026"
    restored = SessionState.from_json(result["state"].to_json())
    assert restored.founder_path["shortlist"]["rows"][0]["fit"] == 76.56


# ------------------------------------------------------------- the panel
def test_the_panel_renders_the_founder_path_and_keeps_the_audit_numbers():
    app_test = pytest.importorskip("streamlit.testing.v1").AppTest
    at = app_test.from_file(str(ROOT / "ui" / "app.py"), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    labels = [tab.label for tab in at.tabs]
    assert labels[:4] == ["01 Matching", "02 Fund brief", "03 Budget plan",
                          "04 Business model"]
    assert any("LOCKED - Action Plan" in label for label in labels)
    rendered = "\n".join(element.value for element in at.markdown)
    assert "Founder path" in rendered
    assert "Ranked on, in order" in rendered
    assert "RANK 1" in rendered
    # the audit's own numbers are still the audit's numbers
    assert at.session_state["af_result"]["scores"]["f_prog"] == 76.56
    for expected in ("PASS", "54.17", "86.36", "76.56"):
        assert expected in rendered, expected


def test_the_panel_shows_a_locked_write_instead_of_writing():
    app_test = pytest.importorskip("streamlit.testing.v1").AppTest
    at = app_test.from_file(str(ROOT / "ui" / "app.py"), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    button = next(b for b in at.button if b.label == "Write the fund brief to runs/")
    button.click().run()
    assert not at.exception, at.exception
    errors = " ".join(element.value for element in at.error)
    assert "CHECKPOINT LOCKED" in errors


# ------------------------------------------------- the core contract, after
def test_the_audit_renderer_is_still_the_audits_own():
    """A name collision must never swap the audit report for another module's renderer."""
    from agent_core import audit as audit_module

    assert pipeline.core("render_markdown") is audit_module.render_markdown
    result, _state = signed("hetic-2026")
    text = pipeline.render_audit_markdown(result["state"])
    assert text.startswith("# Anxiety Fighter")
    assert "## Scorecard" in text


def test_the_founder_path_is_part_of_the_core_contract():
    report = pipeline.core_report()
    assert report["ok"], report["missing"]
    for module in ("agent_core.matching", "agent_core.brief", "agent_core.budget",
                   "agent_core.business_model", "agent_core.followup",
                   "agent_core.founder_path"):
        assert module in report["required"], module


def test_the_budget_total_follows_the_amount_on_screen():
    """A plan left over from the previous amount would be a plausible wrong number."""
    app_test = pytest.importorskip("streamlit.testing.v1").AppTest
    at = app_test.from_file(str(ROOT / "ui" / "app.py"), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    field = next(item for item in at.number_input
                 if item.label == "Award amount to plan against")
    field.set_value(5000.0).run()
    assert not at.exception, at.exception
    rendered = "\n".join(element.value for element in at.markdown)
    assert "5,000.00" in rendered
    assert "10,000.00 EUR" not in rendered


def test_shortlist_scorecard_and_fixture_agree_to_the_decimal():
    """The shortlist, the scorecard and the fixture's published number are one number."""
    for record in pipeline.load_fixtures():
        result = run(record["programme_id"])
        ranked = matching.rank_programmes(
            pipeline.base_profile(record), [result["programme"]],
            now_utc=as_of(record),
            chunk_maps={record["programme_id"]: chunk_map(result)})
        row = ranked.rows[0]
        expected = record["expected_scores"]
        assert round(row.fit, 2) == round(result["scores"]["f_prog"], 2)
        assert row.eligibility == result["scores"]["gate"] == expected["E"]
        if "F_prog" in expected:
            assert round(row.fit, 2) == round(float(expected["F_prog"]), 2)
        assert row.c_gen == result["scores"]["c_gen"]
        assert row.c_leg == result["scores"]["c_leg"]

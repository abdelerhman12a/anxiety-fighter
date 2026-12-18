"""Tests for the founder-path arithmetic: the business-model numbers, use cases, best case.

What is pinned here:

1. every figure is computed from a typed number and shows its formula;
2. a missing input blocks the calculation and names the input, never a guess;
3. the fund's own bars are compared against the founder's number, both ways round;
4. a use case only ever contains the founder's words and a quoted rule;
5. the best case is arithmetic: no market size, no partner, no customer invented.
"""
from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import demo_replay as pipeline  # noqa: E402
from agent_core import economics, founder_path, usecases  # noqa: E402
from agent_core.ingest import snapshot  # noqa: E402
from agent_core.models import CheckpointLocked, Programme  # noqa: E402

RUNS = ROOT / "runs" / "test"

ANSWERS = {
    "who_pays": "Municipal water utilities in Cairo",
    "what_they_pay_for": "a leak-detection dashboard for their network",
    "unit_price": "1200",
    "units_per_month": "3",
    "cost_per_unit": "300",
    "fixed_monthly_cost": "500",
}


def fixture(programme_id: str) -> dict:
    for record in pipeline.load_fixtures():
        if record["programme_id"] == programme_id:
            return record
    raise AssertionError(f"no fixture {programme_id}")


def run(programme_id: str) -> dict:
    record = fixture(programme_id)
    return pipeline.run_programme(pipeline.base_profile(record), record, runs_dir=RUNS)


def figure(computed: dict, key: str) -> dict:
    return next(item for item in computed["figures"] if item["key"] == key)


def synthetic_programme(text: str, programme_id: str = "synthetic") -> tuple:
    """A programme built from rulebook text, indexed the way the core indexes one."""
    snap = snapshot(text, "https://example.invalid/rules", programme_id=programme_id,
                    name="Synthetic fund")
    programme = Programme(programme_id=programme_id, name="Synthetic fund",
                          source_url="https://example.invalid/rules", raw_text=text)
    return programme, snap


# ------------------------------------------------------------------ arithmetic
def test_every_figure_is_computed_from_the_typed_numbers():
    computed = economics.compute(ANSWERS, currency="EUR")
    assert computed["blocked"] == []
    expected = {
        "contribution_per_unit": 900.0,
        "contribution_margin": 75.0,
        "monthly_contribution": 2700.0,
        "monthly_profit": 2200.0,
        "break_even_units": 1.0,
        "annual_revenue": 43200.0,
        "annual_profit": 26400.0,
    }
    for key, value in expected.items():
        assert figure(computed, key)["value"] == value, key


def test_every_figure_shows_the_formula_that_produced_it():
    computed = economics.compute(ANSWERS, currency="EUR")
    assert figure(computed, "contribution_per_unit")["formula"] == (
        "1,200.00 EUR - 300.00 EUR = 900.00 EUR")
    assert figure(computed, "break_even_units")["formula"] == (
        "ceil(500.00 EUR / 900.00 EUR) = 1")
    assert figure(computed, "annual_revenue")["formula"] == (
        "1,200.00 EUR x 3 x 12 = 43,200.00 EUR")
    for item in computed["figures"]:
        assert item["formula"], item["key"]
        assert item["basis"] == "founder's assumption"


def test_a_missing_number_blocks_the_calculation_and_names_itself():
    computed = economics.compute({"unit_price": "1200", "units_per_month": "3"},
                                 currency="EUR")
    blocked = {item["key"]: item for item in computed["blocked"]}
    assert set(blocked) == {"contribution_per_unit", "contribution_margin",
                            "monthly_contribution", "monthly_profit",
                            "break_even_units", "annual_profit"}
    assert blocked["contribution_per_unit"]["missing"] == ["cost_per_unit"]
    assert blocked["contribution_per_unit"]["value"] is None
    assert "cost to serve" in blocked["contribution_per_unit"]["reason"]
    assert blocked["monthly_profit"]["missing"] == ["cost_per_unit",
                                                    "fixed_monthly_cost"]
    # what can be computed still is
    assert figure(computed, "annual_revenue")["value"] == 43200.0


def test_an_empty_interview_blocks_everything_and_invents_nothing():
    computed = economics.compute({}, currency="EUR")
    assert all(item["value"] is None for item in computed["figures"])
    assert len(computed["blocked"]) == len(computed["figures"])
    for item in computed["blocked"]:
        assert item["missing"], item["key"]


def test_a_price_that_does_not_cover_the_cost_never_breaks_even():
    computed = economics.compute({"unit_price": "100", "cost_per_unit": "150",
                                  "units_per_month": "10",
                                  "fixed_monthly_cost": "500"})
    assert figure(computed, "contribution_per_unit")["value"] == -50.0
    blocked = {item["key"]: item for item in computed["blocked"]}
    assert "break_even_units" in blocked
    assert "no number of customers breaks even" in blocked["break_even_units"]["reason"]


def test_junk_and_negative_numbers_are_refused_not_rounded():
    with pytest.raises(ValueError):
        economics.compute({"unit_price": "about a thousand"})
    with pytest.raises(ValueError):
        economics.compute({"unit_price": "-5"})
    # thousands separators are fine
    assert economics.parse_number("1,200", "unit_price") == 1200.0
    assert economics.parse_number("", "unit_price") is None


def test_break_even_rounds_up_to_a_whole_customer():
    computed = economics.compute({"unit_price": "100", "cost_per_unit": "0",
                                  "units_per_month": "1",
                                  "fixed_monthly_cost": "250"})
    assert figure(computed, "break_even_units")["value"] == 3.0  # ceil(2.5)


# ------------------------------------------------------- the fund's own bars
def test_a_revenue_rule_is_cleared_by_the_founders_number():
    programme, snap = synthetic_programme(
        "Applicants must show at least 10,000 EUR in annual revenue.")
    checks = economics.criteria_checks(programme, ANSWERS, snapshot=snap,
                                       currency="EUR")
    assert len(checks) == 1
    check = checks[0]
    assert check.kind == "revenue"
    assert check.threshold == 10000.0
    assert check.founder_value == 43200.0
    assert check.clears is True
    assert "clears by 33,200.00" in check.arithmetic
    # 10,000 a year is 833.33 a month; one customer at 1,200 a month covers it
    assert "at least 1 paying customer(s) a month" in check.what_must_be_true


def test_a_revenue_rule_is_missed_by_the_founders_number():
    programme, snap = synthetic_programme(
        "Applicants must show at least 60,000 EUR in annual revenue.")
    check = economics.criteria_checks(programme, ANSWERS, snapshot=snap,
                                      currency="EUR")[0]
    assert check.clears is False
    assert "short by 16,800.00" in check.arithmetic
    assert check.founder_value == 43200.0


def test_a_customer_rule_is_compared_and_missed():
    programme, snap = synthetic_programme(
        "Applicants must have at least 10 paying customers to qualify.")
    check = economics.criteria_checks(programme, ANSWERS, snapshot=snap,
                                      currency="EUR")[0]
    assert check.kind == "customers"
    assert check.threshold == 10.0
    assert check.founder_value == 3.0
    assert check.clears is False
    assert "short by 7" in check.arithmetic


def test_a_rule_with_no_number_is_not_given_one():
    programme, snap = synthetic_programme(
        "Applicants should explain how the project will continue after the programme ends.")
    check = economics.criteria_checks(programme, ANSWERS, snapshot=snap,
                                      currency="EUR")[0]
    assert check.kind == "sustain"
    assert check.threshold is None
    assert check.clears is None
    assert check.status == "no number in the rule"
    assert "2,200.00" in check.arithmetic  # the founder's own profit, not a bar


def test_a_timeline_rule_clears_when_the_numbers_assume_a_paying_customer():
    programme, snap = synthetic_programme(
        "Applicants must describe a credible path to a first paying customer within "
        "24 months.")
    check = economics.criteria_checks(programme, ANSWERS, snapshot=snap,
                                      currency="EUR")[0]
    assert check.kind == "timeline"
    assert check.threshold == 24.0
    assert check.founder_value == 0.0
    assert check.clears is True
    assert "month 0" in check.arithmetic


def test_a_timeline_rule_is_blocked_when_no_customer_is_assumed():
    programme, snap = synthetic_programme(
        "Applicants must describe a credible path to a first paying customer within "
        "24 months.")
    check = economics.criteria_checks(
        programme, {**ANSWERS, "units_per_month": "0"}, snapshot=snap,
        currency="EUR")[0]
    assert check.status == "blocked"
    assert check.clears is None
    assert "at least one paying customer" in check.what_must_be_true


def test_the_real_rulebooks_produce_checks_without_inventing_thresholds():
    for programme_id in ("hetic-2026", "eu-deeptech-seed", "mena-youth-climate"):
        result = run(programme_id)
        checks = economics.criteria_checks(result["programme"], ANSWERS,
                                           snapshot=result["snapshot"], currency="EUR")
        source = pipeline.source_map(result["snapshot"])
        for check in checks:
            assert check.quote_id in source
            assert check.quote == source[check.quote_id]
            if check.threshold is None:
                assert check.clears is None


# ------------------------------------------------------------------ use cases
def test_use_cases_use_the_founders_words_and_a_quoted_rule():
    result = run("mena-youth-climate")
    source = pipeline.source_map(result["snapshot"])
    cases = usecases.build_use_cases(result["programme"], ANSWERS, result["snapshot"],
                                     currency="EGP")
    assert cases
    for case in cases:
        assert case.rule_quote_id in source
        assert case.rule_quote == source[case.rule_quote_id]
        assert case.status == "suggestion to edit"
        assert "Municipal water utilities in Cairo" in case.sentence
        assert "a leak-detection dashboard" in case.sentence
        assert "1,200.00 EGP" in case.sentence
        assert case.rule_quote_id in case.sentence


def test_a_use_case_is_blocked_when_the_answer_is_missing():
    result = run("mena-youth-climate")
    cases = usecases.build_use_cases(result["programme"], {"unit_price": "1200"},
                                     result["snapshot"], currency="EGP")
    assert cases
    for case in cases:
        assert case.status == "blocked"
        assert case.sentence == ""
        assert set(case.missing) == {"who_pays", "what_they_pay_for"}
        assert "who pays" in case.note


def test_a_use_case_never_names_a_customer_the_founder_did_not_name():
    result = run("hetic-2026")
    cases = usecases.build_use_cases(result["programme"], ANSWERS, result["snapshot"],
                                     currency="EUR")
    source = pipeline.source_map(result["snapshot"])
    for case in cases:
        text = case.sentence
        # every capitalised name in the sentence is either the founder's payer or the
        # start of a sentence; nothing else can appear
        assert "Municipal water utilities in Cairo" in text
        for invented in ("Acme", "Google", "Microsoft", "Inc.", "Ltd"):
            assert invented not in text
        assert case.rule_quote == source[case.rule_quote_id]


def test_use_cases_are_capped_and_distinct():
    result = run("hetic-2026")
    cases = usecases.build_use_cases(result["programme"], ANSWERS, result["snapshot"])
    assert 1 <= len(cases) <= usecases.MAX_USE_CASES
    assert len({case.rule_quote_id for case in cases}) == len(cases)


def test_the_price_is_left_out_when_the_founder_has_not_given_one():
    result = run("hetic-2026")
    cases = usecases.build_use_cases(
        result["programme"],
        {"who_pays": "utilities", "what_they_pay_for": "a dashboard"},
        result["snapshot"])
    assert cases
    assert "unit_price" in cases[0].missing
    assert "1,200" not in cases[0].sentence


# ----------------------------------------------------------------- best case
def test_the_best_case_says_what_the_award_buys():
    result = run("hetic-2026")
    case = usecases.build_best_case(result["programme"], ANSWERS,
                                    snapshot=result["snapshot"])
    assert case.award_amount == 10000.0
    assert case.buys
    assert sum(row["amount"] for row in case.buys) == case.award_amount
    for row in case.buys:
        assert row["rule_quote_id"] == "R-08"


def test_the_best_case_dates_what_is_due_from_the_rulebook():
    result = run("hetic-2026")
    case = usecases.build_best_case(result["programme"], ANSWERS,
                                    snapshot=result["snapshot"])
    assert case.deliverables
    source = pipeline.source_map(result["snapshot"])
    for row in case.deliverables:
        assert row["quote_id"] in source
    dated = [row for row in case.deliverables if row["due"]]
    assert dated, "the submission deadline should date at least one deliverable"
    assert all(row["due"] == "2026-12-18" for row in dated)


def test_the_best_case_projection_is_arithmetic_on_the_founders_numbers():
    result = run("eu-deeptech-seed")
    case = usecases.build_best_case(result["programme"], ANSWERS,
                                    snapshot=result["snapshot"])
    assert case.milestones
    milestone = case.milestones[0]
    assert milestone["months"] == 24
    assert milestone["quote_id"] == "R-06"
    projection = {row["label"]: row for row in case.projection}
    assert projection["revenue by month 24"]["value"] == 86400.0
    assert projection["revenue by month 24"]["formula"] == (
        "1,200.00 x 3 x 24 = 86,400.00")
    assert projection["profit by month 24"]["value"] == 52800.0
    assert all(row["basis"] == "founder's assumption" for row in case.projection)


def test_the_best_case_refuses_to_invent_a_next_round():
    result = run("hetic-2026")
    case = usecases.build_best_case(result["programme"], ANSWERS,
                                    snapshot=result["snapshot"])
    assert case.next_round["stated"] is False
    assert "does not state" in case.next_round["note"]
    assert case.is_prediction is False


def test_the_best_case_quotes_a_next_round_when_the_rulebook_states_one():
    programme, snap = synthetic_programme(
        "The fund supports climate projects. Shortlisted teams are invited to a demo day "
        "in Paris.")
    case = usecases.build_best_case(programme, ANSWERS, award_amount=5000.0,
                                    snapshot=snap)
    assert case.next_round["stated"] is True
    assert "invited to a demo day" in case.next_round["quote"]
    assert case.next_round["quote_id"]


def test_the_best_case_blocks_without_an_award():
    result = run("mena-youth-climate")
    case = usecases.build_best_case(result["programme"], ANSWERS,
                                    snapshot=result["snapshot"])
    assert case.buys == []
    assert any(row["key"] == "award_amount" for row in case.blocked)
    assert "enter the amount" in case.blocked[0]["reason"]


def test_the_best_case_blocks_the_projection_without_the_numbers():
    result = run("eu-deeptech-seed")
    case = usecases.build_best_case(result["programme"],
                                    {"who_pays": "utilities"}, snapshot=result["snapshot"])
    assert case.projection == []
    blocked = {row["key"]: row for row in case.blocked}
    assert "projection_month_24" in blocked
    assert set(blocked["projection_month_24"]["missing"]) == {"unit_price",
                                                             "units_per_month"}


def test_the_markdown_carries_every_formula_and_says_what_is_blocked():
    result = run("hetic-2026")
    cases = usecases.build_use_cases(result["programme"], ANSWERS, result["snapshot"])
    case = usecases.build_best_case(result["programme"], ANSWERS,
                                    snapshot=result["snapshot"])
    text = usecases.render_markdown(cases, case, "HETIC")
    assert "suggestion to edit" in text
    assert "Best case" in text
    assert "R-08" in text
    assert "not stated in the rulebook" in text


# --------------------------------------------------------------------- gate
def test_the_new_write_is_gated_like_every_other(tmp_path):
    result = run("hetic-2026")
    cases = usecases.build_use_cases(result["programme"], ANSWERS, result["snapshot"])
    case = usecases.build_best_case(result["programme"], ANSWERS,
                                    snapshot=result["snapshot"])
    target = tmp_path / "use_cases.md"
    with pytest.raises(CheckpointLocked):
        founder_path.export_use_cases(result["state"].checkpoint, cases, case, target)
    assert not target.exists()


def test_economics_travel_with_the_state():
    result = run("hetic-2026")
    state = result["state"]
    founder_path.record_answers(state, "hetic-2026", ANSWERS)
    restored = pipeline.core("SessionState").from_json(state.to_json())
    stored = founder_path.answers_for(restored, "hetic-2026")
    assert stored["unit_price"] == "1200"
    computed = founder_path.economics(stored, currency="EUR")
    assert figure(computed, "annual_revenue")["value"] == 43200.0


# --------------------------------------------------------------------- panel
def test_the_panel_renders_both_new_sections():
    app_test = pytest.importorskip("streamlit.testing.v1").AppTest
    at = app_test.from_file(str(ROOT / "ui" / "app.py"), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    labels = [tab.label for tab in at.tabs]
    assert labels[:5] == ["01 Matching", "02 Fund brief", "03 Budget plan",
                          "04 Business model", "05 Use cases & best case"]
    rendered = "\n".join(element.value for element in at.markdown)
    assert "Use cases and the best case" in rendered
    assert "Best case" in rendered
    # the audit's numbers are still the audit's numbers
    assert at.session_state["af_result"]["scores"]["f_prog"] == 76.56


def test_the_panel_shows_a_blocked_figure_rather_than_a_zero():
    app_test = pytest.importorskip("streamlit.testing.v1").AppTest
    at = app_test.from_file(str(ROOT / "ui" / "app.py"), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    field = next(item for item in at.text_input
                 if item.label.startswith("What one customer pays"))
    field.set_value("1200").run()
    assert not at.exception, at.exception
    captions = "\n".join(element.value for element in at.caption)
    assert "is blocked: needs" in captions
    assert "Cost to serve one customer" in captions

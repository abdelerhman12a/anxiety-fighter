"""Tests for the optional go / no-go advice and the three honest-forecast additions.

Pinned here:

1. the go / no-go suggestion is off until the founder turns it on, states each of the
   three checks, hands the decision back, and unlocks nothing;
2. the default probabilities' constants are editable and change the starting point;
3. a cost that only lands if he wins is taken off the winning outcome and never added
   to the cost to apply;
4. a positive expected value resting on a long shot says so, beside the number.
"""
from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import demo_replay as pipeline  # noqa: E402
from agent_core import advice, costs, founder_path, scenarios  # noqa: E402

RUNS = ROOT / "runs" / "test"


def fixture(programme_id: str) -> dict:
    for record in pipeline.load_fixtures():
        if record["programme_id"] == programme_id:
            return record
    raise AssertionError(f"no fixture {programme_id}")


def run(programme_id: str) -> dict:
    record = fixture(programme_id)
    return pipeline.run_programme(pipeline.base_profile(record), record, runs_dir=RUNS)


def forecast_for(programme_id: str = "hetic-2026", **kwargs):
    result = run(programme_id)
    scores = result["scores"]
    return scenarios.forecast(result["programme"], scores["gate"], scores["c_gen"],
                              scores["c_leg"], award_amount=10000.0,
                              cost_total=485.0, **kwargs)


# ------------------------------------------------------------------ the advice
def test_advice_offers_three_checks_and_hands_the_decision_back():
    view = forecast_for(probabilities={"win": 0.5, "delayed": 0.3, "rejected": 0.2})
    said = advice.go_no_go(view, "PASS", probability_floor=0.10, currency="EUR")
    names = [check["name"] for check in said["checks"]]
    assert names == ["Eligibility", "Your probability", "Expected value"]
    assert all(check["said"] for check in said["checks"]), "each check says what it saw"
    assert said["suggestion"] == advice.GO
    assert said["line"].endswith("the decision is yours")
    assert said["unlocks_nothing"] is True
    assert "advice, not a verdict" in said["basis"]


def test_a_failing_rule_makes_the_suggestion_a_no_go():
    view = forecast_for(probabilities={"win": 0.5, "delayed": 0.3, "rejected": 0.2})
    said = advice.go_no_go(view, "FAIL", probability_floor=0.10)
    eligibility = said["checks"][0]
    assert eligibility["ok"] is False
    assert "blocking rule" in eligibility["said"]
    assert said["suggestion"] == advice.NO_GO
    assert "does not look like a go" in said["line"]
    assert said["line"].endswith("the decision is yours")


def test_an_unclear_rule_leaves_the_suggestion_unsettled_not_a_go():
    view = forecast_for("mena-youth-climate",
                        probabilities={"win": 0.5, "delayed": 0.3, "rejected": 0.2})
    said = advice.go_no_go(view, "CONDITIONAL", probability_floor=0.10)
    assert said["checks"][0]["ok"] is None
    assert said["suggestion"] == advice.NOT_SETTLED
    assert "not settled" in said["line"]


def test_a_probability_under_the_floor_he_set_is_a_no_go():
    view = forecast_for(probabilities={"win": 0.05, "delayed": 0.45, "rejected": 0.5})
    strict = advice.go_no_go(view, "PASS", probability_floor=0.20)
    assert strict["checks"][1]["ok"] is False
    assert "below it" in strict["checks"][1]["said"]
    assert strict["suggestion"] == advice.NO_GO

    loose = advice.go_no_go(view, "PASS", probability_floor=0.02)
    assert loose["checks"][1]["ok"] is True
    assert "at or above it" in loose["checks"][1]["said"]


def test_a_negative_expected_value_is_named_and_a_blocked_one_is_not_guessed():
    negative = forecast_for(probabilities={"win": 0.01, "delayed": 0.49,
                                           "rejected": 0.50})
    said = advice.go_no_go(negative, "PASS", probability_floor=0.0)
    assert said["checks"][2]["ok"] is False
    assert "not positive" in said["checks"][2]["said"]

    blocked = scenarios.forecast(run("hetic-2026")["programme"], "PASS", 50.0, 50.0)
    said = advice.go_no_go(blocked, "PASS")
    assert said["checks"][2]["ok"] is None
    assert "blocked" in said["checks"][2]["said"]
    assert said["suggestion"] == advice.NOT_SETTLED


def test_the_advice_markdown_carries_every_check_and_the_handback():
    view = forecast_for(probabilities={"win": 0.5, "delayed": 0.3, "rejected": 0.2})
    text = advice.render_markdown(advice.go_no_go(view, "PASS", currency="EUR"),
                                  "HETIC 2026")
    for name in ("Eligibility", "Your probability", "Expected value"):
        assert name in text
    assert "the decision is yours" in text
    assert "advice, not a verdict" in text


# --------------------------------------------------------------- the constants
def test_the_constants_are_editable_and_move_the_starting_point():
    base = scenarios.default_probabilities("PASS", 54.17, 86.36)
    raised = scenarios.default_probabilities("PASS", 54.17, 86.36,
                                             constants={"win_floor": 0.20})
    assert raised["win"] > base["win"]
    assert "0.20" in raised["formula"]
    assert raised["constants"]["win_floor"] == 0.20
    # the tool's own constants stay the default for anything not passed
    assert raised["constants"]["win_slope"] == scenarios.DEFAULT_CONSTANTS["win_slope"]


def test_a_percentage_typed_into_a_constant_is_read_as_one():
    typed = scenarios.default_probabilities("PASS", 54.17, 86.36,
                                            constants={"win_slope": "60"})
    assert typed["constants"]["win_slope"] == 0.60


def test_the_constants_change_the_expected_value_and_never_the_audit():
    result = run("hetic-2026")
    scores = result["scores"]
    plain = scenarios.forecast(result["programme"], scores["gate"], scores["c_gen"],
                               scores["c_leg"], award_amount=10000.0, cost_total=485.0)
    generous = scenarios.forecast(result["programme"], scores["gate"], scores["c_gen"],
                                  scores["c_leg"], award_amount=10000.0, cost_total=485.0,
                                  constants={"win_floor": 0.30})
    assert generous["expected_value"] > plain["expected_value"]
    assert scores["f_prog"] == 76.56, "the audit numbers are not the forecast's to move"


# ------------------------------------------------------- the win-only cost line
def test_a_win_only_cost_is_kept_out_of_the_cost_to_apply():
    sheet = costs.compute({"hours_to_apply": "40", "hourly_rate": "10",
                           "application_fee": "25", "travel_cost": "60",
                           "compliance_cost": "300"}, currency="EUR", award_amount=10000)
    by_key = {line["key"]: line for line in sheet["lines"]}
    assert by_key["compliance_cost"]["only_on_win"] is True
    assert by_key["compliance_cost"]["amount"] == 300.0
    assert sheet["total"] == 485.0, "the cost to apply is unchanged by a win-only line"
    assert sheet["win_only_total"] == 300.0
    assert "only if you win" in sheet["win_only_formula"]
    assert sheet["share_of_award"] == 4.85


def test_the_win_only_cost_is_subtracted_from_the_winning_outcome_only():
    view = forecast_for(compliance_cost=300.0,
                        probabilities={"win": 0.5, "delayed": 0.3, "rejected": 0.2})
    by_key = {row["key"]: row for row in view["outcomes"]}
    assert by_key["win"]["value"] == round(10000.0 - 485.0 - 300.0, 2)
    assert by_key["delayed"]["value"] == -485.0
    assert by_key["rejected"]["value"] == -485.0
    assert "only if you win" in by_key["win"]["formula"]
    assert view["compliance_cost"] == 300.0


def test_an_empty_win_only_line_is_nothing_and_says_so():
    sheet = costs.compute({"hours_to_apply": "40", "hourly_rate": "10"}, currency="EUR")
    by_key = {line["key"]: line for line in sheet["lines"]}
    assert by_key["compliance_cost"]["status"] == "blank"
    assert by_key["compliance_cost"]["amount"] == 0.0
    assert sheet["win_only_total"] == 0.0
    assert sheet["total"] == 400.0


def test_the_exported_cost_page_names_the_win_only_line():
    sheet = costs.compute({"hours_to_apply": "10", "hourly_rate": "10",
                           "compliance_cost": "50"}, currency="EUR")
    text = costs.render_markdown(sheet, "HETIC 2026")
    assert "Total cost to apply" in text
    assert "Only if you win: 50.00 EUR" in text


# -------------------------------------------------- the low-probability warning
def test_a_positive_expected_value_on_a_long_shot_says_so():
    result = run("hetic-2026")
    scores = result["scores"]
    view = scenarios.forecast(result["programme"], scores["gate"], scores["c_gen"],
                              scores["c_leg"], award_amount=100000.0, cost_total=485.0,
                              probabilities={"win": 0.03, "delayed": 0.47,
                                             "rejected": 0.50})
    assert view["expected_value"] > 0
    warning = view["low_probability_warning"]
    assert warning and "3.0%" in warning
    assert "floor" in warning
    assert "stays as you set it" in warning, "the number is not replaced by the note"


def test_a_healthy_probability_gets_no_warning():
    view = forecast_for(probabilities={"win": 0.50, "delayed": 0.30, "rejected": 0.20})
    assert view["low_probability_warning"] is None


def test_a_losing_expected_value_gets_no_long_shot_warning():
    view = forecast_for(probabilities={"win": 0.03, "delayed": 0.47, "rejected": 0.50},
                        compliance_cost=9000.0)
    assert view["expected_value"] < 0
    assert view["low_probability_warning"] is None


# ------------------------------------------------------------------ the panel
def panel():
    app_test = pytest.importorskip("streamlit.testing.v1").AppTest
    at = app_test.from_file(str(ROOT / "ui" / "app.py"), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    return at


def rendered(at) -> str:
    return "\n".join([element.value for element in at.markdown]
                     + [element.value for element in at.caption])


def test_the_panel_keeps_the_advice_hidden_until_the_founder_turns_it_on():
    at = panel()
    assert "the decision is yours" not in rendered(at)
    toggle = next(item for item in at.toggle
                  if "go / no-go" in item.label)
    assert toggle.value is False
    toggle.set_value(True)
    at.run()
    assert not at.exception, at.exception
    page = rendered(at)
    assert "What the three checks said" in page
    assert "the decision is yours" in page
    assert "advice, not a verdict" in page


def test_the_advice_shows_while_the_checkpoint_is_locked():
    """It is advice, not a gated action: the lock does not hide it."""
    at = panel()
    next(item for item in at.toggle if "go / no-go" in item.label).set_value(True)
    at.run()
    assert not at.exception, at.exception
    page = rendered(at)
    assert "the decision is yours" in page
    assert "Nothing here is unlocked by this suggestion" in page
    assert "Human Gate" in page and "LOCKED" in page


def test_the_panel_has_an_input_for_every_constant():
    at = panel()
    labels = [item.label for item in at.number_input]
    for key in scenarios.DEFAULT_CONSTANTS:
        assert any(scenarios.CONSTANT_LABELS[key] in label for label in labels), key


def test_moving_a_constant_moves_the_panel():
    at = panel()
    label = next(label for label in (item.label for item in at.number_input)
                 if scenarios.CONSTANT_LABELS["win_floor"] in label)
    before = rendered(at)
    next(item for item in at.number_input if item.label == label).set_value(30.0)
    at.run()
    assert not at.exception, at.exception
    assert rendered(at) != before


def test_the_panel_shows_the_win_only_cost_beside_the_total():
    at = panel()
    field = next(item for item in at.text_input
                 if "only pay if you win" in item.label)
    field.set_value("300")
    at.run()
    assert not at.exception, at.exception
    page = rendered(at)
    assert "Only if you win: 300.00" in page
    assert "never added to the cost to apply" in page


def test_the_panel_shows_the_long_shot_warning_beside_the_number():
    at = panel()
    next(item for item in at.text_input
         if item.label == "Hours you expect to spend applying").set_value("40")
    next(item for item in at.text_input
         if item.label == "What your hour is worth to you").set_value("10")
    for suffix, value in (("You win this grant (%)", 9.0),
                          ("Delayed, or missed this round (%)", 45.0),
                          ("Rejected everywhere, because of one defect (%)", 46.0)):
        next(item for item in at.number_input
             if item.label.endswith(suffix)).set_value(value)
    at.run()
    assert not at.exception, at.exception
    warnings = [item.value for item in at.warning]
    assert any("rests on a" in value for value in warnings), warnings
    assert "Expected value" in rendered(at), "the number stays on the page"
    assert any(item.label.endswith("You win this grant (%)") for item in at.number_input)


def test_the_go_no_go_writes_nothing_and_is_not_a_gated_action():
    """The only writes on this tab are the two gated buttons that already existed."""
    result = run("hetic-2026")
    view = scenarios.forecast(result["programme"], "PASS", 54.17, 86.36,
                              award_amount=10000.0, cost_total=485.0)
    said = founder_path.go_no_go(view, "PASS", probability_floor=0.10, currency="EUR")
    assert said["unlocks_nothing"] is True
    assert not hasattr(founder_path, "export_advice"), "advice has no write of its own"

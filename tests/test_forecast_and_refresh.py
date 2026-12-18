"""Tests for the rulebook refresh, the cost sheet, and the three-outcome forecast.

Pinned here:

1. the diff names the [R-xx] that moved, and says "no change" when nothing moved;
2. a failed fetch says so, keeps the old snapshot, and never invents a change;
3. the cost sheet itemises, totals, and blocks on a missing input instead of guessing;
4. the forecast has three named outcomes, an expected value, and the actual defect;
5. the forecast moves when an input moves, in the core and on the panel.
"""
from __future__ import annotations

import pathlib
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import demo_replay as pipeline  # noqa: E402
from agent_core import costs, refresh, scenarios  # noqa: E402
from agent_core.models import Evidence  # noqa: E402

RUNS = ROOT / "runs" / "test"

OLD_TEXT = ("The fund supports climate projects. Applicants must be between 18 and 30 "
            "years old. A travel fee may apply for the bootcamp.")
NEW_TEXT_REWORDED = ("The fund supports climate projects. Applicants must be between 18 "
                     "and 35 years old. A travel fee may apply for the bootcamp.")
NEW_TEXT_ADDED = OLD_TEXT + " All personal data must be handled under national law."


def fixture(programme_id: str) -> dict:
    for record in pipeline.load_fixtures():
        if record["programme_id"] == programme_id:
            return record
    raise AssertionError(f"no fixture {programme_id}")


def run(programme_id: str) -> dict:
    record = fixture(programme_id)
    return pipeline.run_programme(pipeline.base_profile(record), record, runs_dir=RUNS)


def fake_fetch(status: str, text: str = "", note: str = "", http_status=None):
    def _fetch(url, timeout=10):
        return {"ok": status == refresh.FETCHED, "status": status, "url": url,
                "text": text, "http_status": http_status, "note": note,
                "checked_at_utc": datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)}
    return _fetch


# ------------------------------------------------------------------ the diff
def test_a_reworded_sentence_is_named_on_both_sides():
    diff = refresh.diff_snapshots(OLD_TEXT, NEW_TEXT_REWORDED)
    assert diff["unchanged"] == 2
    assert len(diff["changed"]) == 1
    change = diff["changed"][0]
    assert change["old_id"] == "R-02" and change["new_id"] == "R-02"
    assert "18 and 30" in change["old_text"] and "18 and 35" in change["new_text"]
    assert change["similarity"] > 0.8
    assert diff["changed_ids"] == ["R-02"]
    assert diff["added"] == [] and diff["removed"] == []


def test_an_added_sentence_is_named():
    diff = refresh.diff_snapshots(OLD_TEXT, NEW_TEXT_ADDED)
    assert len(diff["added"]) == 1
    assert "personal data" in diff["added"][0]["text"]
    assert diff["new_ids"] == [diff["added"][0]["id"]]
    assert diff["changed"] == []


def test_a_removed_sentence_is_named():
    diff = refresh.diff_snapshots(OLD_TEXT, "The fund supports climate projects.")
    assert len(diff["removed"]) == 2
    assert {item["id"] for item in diff["removed"]} == {"R-02", "R-03"}


def test_identical_text_is_no_change():
    diff = refresh.diff_snapshots(OLD_TEXT, OLD_TEXT)
    assert diff["added"] == [] and diff["removed"] == [] and diff["changed"] == []
    assert diff["unchanged"] == diff["old_count"] == diff["new_count"] == 3


# ------------------------------------------------------------- the refresh
def test_a_reworded_rule_goes_back_to_a_human_and_moves_the_score():
    """A rulebook sentence that moves takes its row with it, and the score moves too."""
    result = run("hetic-2026")
    programme = result["programme"]
    profile = pipeline.base_profile(fixture("hetic-2026"))
    old_text = result["snapshot"].raw_text
    new_text = old_text.replace("at least 18 years old on the submission date",
                                "at least 21 years old on the submission date")
    assert new_text != old_text

    report = refresh.refresh_programme(
        programme, profile, url="https://example.invalid/rules", snapshot=result["snapshot"],
        fetch=fake_fetch(refresh.FETCHED, new_text), now_utc=datetime(
            2026, 12, 18, 12, 0, tzinfo=timezone.utc))
    assert report.status == refresh.CHANGED
    assert report.is_change is True
    assert report.changes["changed"], report.changes
    assert report.affected_rows, "the row citing the changed sentence must be flagged"
    row_ids = {row["quote_id"] for row in report.affected_rows}
    # exactly the rows whose own sentence moved, no more and no fewer
    assert row_ids == set(report.changes["changed_ids"])

    updated = {rule.id: rule for rule in report.new_programme.hard_rules}
    affected_ids = {row["row_id"] for row in report.affected_rows
                    if row["kind"] == "hard rule"}
    assert affected_ids == {"H-05"}, affected_ids
    for row_id in affected_ids:
        rule = updated[row_id]
        assert rule.satisfied is None
        assert "RULEBOOK_CHANGED" in rule.unclear_reason
    # the rows that did not move keep the verdict they had
    untouched = [rule for rule in updated.values() if rule.id not in affected_ids]
    assert untouched and all("RULEBOOK_CHANGED" not in rule.unclear_reason
                             for rule in untouched)

    # HETIC was a clean PASS, so one reworded hard rule has to be worth real points
    assert report.score_before["gate"] == "PASS"
    assert report.score_after["gate"] == "CONDITIONAL"
    assert report.score_after["f_prog"] < report.score_before["f_prog"]


def test_a_reworded_rule_on_an_already_unclear_row_leaves_the_score_alone():
    """Honest no-move: the row was already with a human, so the number cannot shift."""
    result = run("mena-youth-climate")
    programme = result["programme"]
    profile = pipeline.base_profile(fixture("mena-youth-climate"))
    old_text = result["snapshot"].raw_text
    new_text = old_text.replace("between 18 and 30 years old",
                                "between 18 and 35 years old")
    assert new_text != old_text

    report = refresh.refresh_programme(
        programme, profile, url="https://example.invalid/rules", snapshot=result["snapshot"],
        fetch=fake_fetch(refresh.FETCHED, new_text), now_utc=datetime(
            2026, 12, 18, 12, 0, tzinfo=timezone.utc))
    assert report.status == refresh.CHANGED
    assert report.affected_rows
    assert report.score_before == report.score_after
    assert "already" in report.note.lower(), report.note


def test_a_failed_fetch_says_so_and_keeps_the_old_snapshot():
    result = run("hetic-2026")
    profile = pipeline.base_profile(fixture("hetic-2026"))
    report = refresh.refresh_programme(
        result["programme"], profile, url="https://example.invalid/rules",
        snapshot=result["snapshot"],
        fetch=fake_fetch(refresh.UNREACHABLE, note="could not reach the page (URLError)"))
    assert report.status == refresh.UNREACHABLE
    assert report.is_change is False
    assert report.new_programme is None
    assert report.score_after == report.score_before
    assert "old snapshot stays in place" in report.note
    assert report.old_age_days is not None


def test_an_empty_page_is_reported_as_empty_not_as_no_change():
    result = run("hetic-2026")
    report = refresh.refresh_programme(
        result["programme"], pipeline.base_profile(fixture("hetic-2026")),
        url="https://example.invalid/rules", snapshot=result["snapshot"],
        fetch=fake_fetch(refresh.EMPTY, note="the page answered but carried no text"))
    assert report.status == refresh.EMPTY
    assert report.is_change is False


def test_a_non_http_url_is_refused_without_a_request():
    outcome = refresh.fetch_rulebook("file:///etc/passwd")
    assert outcome["ok"] is False
    assert outcome["status"] == refresh.NOT_HTTP
    assert outcome["http_status"] is None


def test_a_programme_with_no_url_says_nothing_can_be_checked():
    result = run("hetic-2026")
    programme = result["programme"]
    programme.source_url = ""
    report = refresh.refresh_programme(programme, pipeline.base_profile(fixture("hetic-2026")),
                                       url="", snapshot=result["snapshot"])
    assert report.status == refresh.MANUAL
    assert "no source URL" in report.note


def test_the_refresh_markdown_says_what_it_can_and_cannot_do():
    result = run("hetic-2026")
    report = refresh.refresh_programme(
        result["programme"], pipeline.base_profile(fixture("hetic-2026")),
        url="https://example.invalid/rules", snapshot=result["snapshot"],
        fetch=fake_fetch(refresh.FETCHED, result["snapshot"].raw_text + " A new rule."))
    text = refresh.render_markdown(report, "HETIC")
    assert "Rulebook refresh" in text
    assert "A new rule" in text
    assert "does not crawl" in text


# --------------------------------------------------------------- the cost
def test_the_cost_sheet_itemises_and_totals():
    sheet = costs.compute({"hours_to_apply": "20", "hourly_rate": "15",
                           "application_fee": "50", "travel_cost": "40"},
                          currency="EUR", award_amount=10000)
    by_key = {line["key"]: line for line in sheet["lines"]}
    assert by_key["hours"]["amount"] == 300.0
    assert by_key["hours"]["formula"] == "20.00 h x 15.00 EUR = 300.00 EUR"
    assert sheet["total"] == 390.0
    assert sheet["total_formula"].endswith("= 390.00 EUR")
    assert sheet["share_of_award"] == 3.9
    assert "390.00 / 10,000.00" in sheet["share_formula"]
    assert all(line["editable"] for line in sheet["lines"])


def test_a_blank_fee_is_nothing_and_a_blank_hour_is_blocked():
    sheet = costs.compute({"hours_to_apply": "20", "hourly_rate": "15"}, currency="EUR")
    by_key = {line["key"]: line for line in sheet["lines"]}
    assert by_key["application_fee"]["status"] == "blank"
    assert by_key["application_fee"]["amount"] == 0.0
    assert sheet["total"] == 300.0

    blocked = costs.compute({"hours_to_apply": "20"}, currency="EUR")
    assert blocked["total"] is None
    assert blocked["blocked"][0]["missing"] == ["hourly_rate"]
    assert "waits for the blocked line" in blocked["total_formula"]


def test_extra_lines_are_parsed_and_junk_is_refused():
    assert costs.parse_extra_lines("visa fee = 60\nprinting = 25") == [
        {"label": "visa fee", "amount": 60.0}, {"label": "printing", "amount": 25.0}]
    with pytest.raises(ValueError):
        costs.parse_extra_lines("visa fee 60")
    with pytest.raises(ValueError):
        costs.parse_extra_lines("= 60")


def test_extra_lines_reach_the_total():
    sheet = costs.compute({"hours_to_apply": "10", "hourly_rate": "10"},
                          currency="EUR",
                          extra_lines=[{"label": "visa fee", "amount": 60}])
    assert sheet["total"] == 160.0
    assert any(line["label"] == "visa fee" and line["amount"] == 60.0
               for line in sheet["lines"])


# ------------------------------------------------------------- the forecast
def test_three_named_outcomes_with_probabilities_that_sum_to_one():
    defaults = scenarios.default_probabilities("PASS", 54.17, 86.36)
    total = defaults["win"] + defaults["delayed"] + defaults["rejected"]
    assert abs(total - 1.0) < 1e-6
    assert "compliance" in defaults["formula"]
    assert "not a market statistic" in defaults["basis"]


def test_a_failed_gate_means_no_chance_of_winning():
    defaults = scenarios.default_probabilities("FAIL", 45.0, 36.11)
    assert defaults["win"] == 0.0
    assert defaults["rejected"] >= 0.9


def test_the_forecast_values_each_outcome_and_weights_it():
    result = run("hetic-2026")
    scores = result["scores"]
    forecast = scenarios.forecast(
        result["programme"], scores["gate"], scores["c_gen"], scores["c_leg"],
        award_amount=10000.0, cost_total=300.0,
        chunk_map=pipeline.source_map(result["snapshot"]), currency="EUR")
    outcomes = {row["key"]: row for row in forecast["outcomes"]}
    assert set(outcomes) == {"win", "delayed", "rejected"}
    assert outcomes["win"]["value"] == 9700.0
    assert outcomes["delayed"]["value"] == -300.0
    assert outcomes["rejected"]["value"] == -300.0
    expected = round(sum(row["weighted"] for row in forecast["outcomes"]), 2)
    assert forecast["expected_value"] == expected
    assert "x 9,700.00" in forecast["expected_formula"]


def test_the_rejection_case_names_the_actual_defect():
    result = run("eu-deeptech-seed")
    scores = result["scores"]
    forecast = scenarios.forecast(
        result["programme"], scores["gate"], scores["c_gen"], scores["c_leg"],
        award_amount=50000.0, cost_total=400.0,
        chunk_map=pipeline.source_map(result["snapshot"]), currency="EUR")
    defect = forecast["defect"]
    assert defect is not None
    assert defect["quote_id"] == "R-04"
    assert "incorporated" in defect["quote"]
    rejected = next(row for row in forecast["outcomes"] if row["key"] == "rejected")
    assert "R-04" in rejected["note"]
    assert "EXCLUSION_CHECKER_FAILED" in rejected["note"]


def test_a_clean_audit_says_the_rejection_case_is_about_the_field():
    result = run("hetic-2026")
    programme = result["programme"]
    for req in programme.requirements:
        req.evidence = Evidence.VERIFIED
    for rule in programme.hard_rules:
        rule.satisfied = True
        rule.unclear_reason = ""
    scores = result["scores"]
    forecast = scenarios.forecast(
        programme, "PASS", scores["c_gen"], scores["c_leg"], award_amount=1000.0,
        cost_total=100.0, chunk_map=pipeline.source_map(result["snapshot"]))
    assert forecast["defect"] is None
    rejected = next(row for row in forecast["outcomes"] if row["key"] == "rejected")
    assert "no blocking defect" in rejected["note"]


def test_the_forecast_blocks_rather_than_inventing_a_value():
    result = run("hetic-2026")
    forecast = scenarios.forecast(result["programme"], "PASS", 54.17, 86.36,
                                  award_amount=None, cost_total=None)
    assert forecast["expected_value"] is None
    assert all(row["value"] is None for row in forecast["outcomes"])
    assert forecast["blocked"]


def test_changing_a_probability_moves_the_expected_value():
    result = run("hetic-2026")
    base = dict(award_amount=10000.0, cost_total=300.0)
    first = scenarios.forecast(result["programme"], "PASS", 54.17, 86.36, **base)
    second = scenarios.forecast(result["programme"], "PASS", 54.17, 86.36,
                                probabilities={"win": 0.9}, **base)
    assert first["expected_value"] != second["expected_value"]
    assert second["outcomes"][0]["probability"] == 0.9


def test_changing_the_cost_moves_every_value():
    result = run("hetic-2026")
    cheap = scenarios.forecast(result["programme"], "PASS", 54.17, 86.36,
                               award_amount=10000.0, cost_total=100.0)
    dear = scenarios.forecast(result["programme"], "PASS", 54.17, 86.36,
                              award_amount=10000.0, cost_total=2000.0)
    assert cheap["outcomes"][0]["value"] == 9900.0
    assert dear["outcomes"][0]["value"] == 8000.0
    assert cheap["expected_value"] > dear["expected_value"]


def test_changing_a_compliance_answer_moves_the_default_probabilities():
    low = scenarios.default_probabilities("PASS", 10.0, 10.0)
    high = scenarios.default_probabilities("PASS", 95.0, 95.0)
    assert high["win"] > low["win"]
    assert high["rejected"] < low["rejected"]


def test_a_probability_entered_as_a_percentage_is_read_as_one():
    result = run("hetic-2026")
    forecast = scenarios.forecast(result["programme"], "PASS", 54.17, 86.36,
                                  award_amount=100.0, cost_total=0.0,
                                  probabilities={"win": 40})
    assert forecast["outcomes"][0]["probability"] == 0.4


def test_probabilities_that_do_not_sum_to_one_are_flagged_not_corrected():
    result = run("hetic-2026")
    forecast = scenarios.forecast(result["programme"], "PASS", 54.17, 86.36,
                                  award_amount=100.0, cost_total=10.0,
                                  probabilities={"win": 0.5, "delayed": 0.5,
                                                 "rejected": 0.5})
    assert forecast["probabilities_ok"] is False
    assert forecast["probabilities_sum"] == 1.5
    assert forecast["expected_value"] is not None  # still computed from what he set


# ------------------------------------------------------------------ the gate
def test_the_new_writes_are_gated(tmp_path):
    from agent_core.models import CheckpointLocked

    result = run("hetic-2026")
    checkpoint = result["state"].checkpoint
    sheet = costs.compute({"hours_to_apply": "2", "hourly_rate": "10"})
    forecast = scenarios.forecast(result["programme"], "PASS", 50.0, 50.0,
                                  award_amount=100.0, cost_total=10.0)
    report = refresh.refresh_programme(result["programme"],
                                       pipeline.base_profile(fixture("hetic-2026")),
                                       url="https://example.invalid/x",
                                       snapshot=result["snapshot"],
                                       fetch=fake_fetch(refresh.UNREACHABLE))
    from agent_core import founder_path

    for name, call in (
        ("costs", lambda: founder_path.export_costs(checkpoint, sheet,
                                                    tmp_path / "c.md")),
        ("forecast", lambda: founder_path.export_forecast(checkpoint, forecast,
                                                          tmp_path / "f.md")),
        ("refresh", lambda: founder_path.export_refresh(checkpoint, report,
                                                        tmp_path / "r.md")),
    ):
        with pytest.raises(CheckpointLocked):
            call()
        assert not (tmp_path / f"{name[0]}.md").exists()


# ----------------------------------------------------------------- the panel
def test_the_panel_computes_the_expected_value_live():
    app_test = pytest.importorskip("streamlit.testing.v1").AppTest
    at = app_test.from_file(str(ROOT / "ui" / "app.py"), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    labels = [tab.label for tab in at.tabs]
    assert labels[:6] == ["01 Matching", "02 Fund brief", "03 Budget plan",
                          "04 Business model", "05 Use cases & best case",
                          "06 Cost & odds"]

    next(item for item in at.text_input
         if item.label == "Hours you expect to spend applying").set_value("20")
    next(item for item in at.text_input
         if item.label == "What your hour is worth to you").set_value("15")
    at.run()
    assert not at.exception, at.exception
    first = "\n".join(element.value for element in at.markdown)
    assert "Expected value" in first

    next(item for item in at.number_input
         if item.label.endswith("You win this grant (%)")).set_value(90.0)
    at.run()
    assert not at.exception, at.exception
    second = "\n".join(element.value for element in at.markdown)
    assert second != first, "changing the win probability must change the page"


def test_the_panel_offers_the_refresh_and_keeps_the_old_snapshot_on_failure():
    app_test = pytest.importorskip("streamlit.testing.v1").AppTest
    at = app_test.from_file(str(ROOT / "ui" / "app.py"), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    assert any("Refresh this rulebook" in item.label for item in at.expander)
    rendered = "\n".join(element.value for element in at.markdown)
    captions = "\n".join(element.value for element in at.caption)
    assert "nothing has been re-checked yet" in (rendered + captions)

"""Plan comparison: week pairing, difference detection, and the HTML page."""

from __future__ import annotations

import datetime as dt

from trinity.reports.compare import compare_plans, render_comparison


def _s(date, sport, name, minutes, tss, desc="", intensity="easy"):
    return {"date": date, "sport": sport, "name": name, "planned_duration_s": minutes * 60,
            "planned_tss": tss, "description": desc, "intensity_class": intensity,
            "category": "WORKOUT", "is_brick": False}


def _plan(weeks):
    return {"plan_id": "p", "weeks": [
        {"week_index": i, "start_date": start, "phase": "base", "is_recovery": False,
         "sessions": sessions}
        for i, (start, sessions) in enumerate(weeks, 1)]}


SAME = [_s("2026-11-24", "bike", "Bike threshold", 75, 80, "3x12'", "moderate")]
B = _plan([
    ("2026-11-23", SAME),
    ("2026-11-30", [_s("2026-12-01", "bike", "Bike VO2", 70, 80, "5x4'", "hard"),
                    _s("2026-12-05", "bike", "Long ride (Z2)", 240, 180)]),
    ("2026-12-07", SAME),
])
C = _plan([
    ("2026-11-23", SAME),
    ("2026-11-30", [_s("2026-12-01", "bike", "Bike sweet spot", 80, 85, "2x20'", "moderate"),
                    _s("2026-12-03", "bike", "Bike easy", 90, 50),
                    _s("2026-12-05", "bike", "Long ride + blocks", 180, 160)]),
    ("2026-12-07", SAME),
])


def test_weeks_before_start_are_left_out():
    weeks = compare_plans(B, C, start=dt.date(2026, 11, 30), end=dt.date(2026, 12, 13))
    assert [w["start_date"] for w in weeks] == ["2026-11-30", "2026-12-07"]


def test_changed_week_and_days_are_flagged():
    week = compare_plans(B, C, start=dt.date(2026, 11, 30), end=dt.date(2026, 12, 6))[0]
    assert week["changed"] is True
    assert week["changed_days"] == ["2026-12-01", "2026-12-03", "2026-12-05"]


def test_identical_week_is_not_flagged():
    week = compare_plans(B, C, start=dt.date(2026, 12, 7), end=dt.date(2026, 12, 13))[0]
    assert week["changed"] is False
    assert week["changed_days"] == []


def test_totals_and_deltas_per_week():
    week = compare_plans(B, C, start=dt.date(2026, 11, 30), end=dt.date(2026, 12, 6))[0]
    assert week["a"]["total_s"] == 310 * 60
    assert week["b"]["total_s"] == 350 * 60
    assert week["a"]["tss"] == 260
    assert week["b"]["tss"] == 295
    assert week["b"]["n_bike"] == 3


def test_default_end_is_the_last_week_that_differs():
    weeks = compare_plans(B, C, start=dt.date(2026, 11, 30))
    assert [w["start_date"] for w in weeks] == ["2026-11-30"]


def test_page_shows_both_labels_and_marks_unchanged_weeks():
    weeks = compare_plans(B, C, start=dt.date(2026, 11, 30), end=dt.date(2026, 12, 13))
    page = render_comparison(weeks, label_a="Plan B", label_b="Plan C")
    assert "Plan B" in page and "Plan C" in page
    assert "Bike sweet spot" in page and "Bike VO2" in page
    assert "Same in both plans" in page

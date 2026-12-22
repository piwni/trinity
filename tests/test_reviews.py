"""review-session and review-week: matching, reps and totals."""

from __future__ import annotations

import datetime as dt

import pandas as pd
from typer.testing import CliRunner

from trinity.analysis import metrics, week_review
from trinity.analysis import session_review as sr
from trinity.cli import app
from trinity.connectors import synthetic
from trinity.connectors.intervals import IntervalsClient
from trinity.storage.io import load_json, save_json
from trinity.storage.paths import active_plan_path, session_review_path, week_review_path

runner = CliRunner()
MONDAY = dt.date(2026, 6, 8)


def _lap(kind, secs, metres, hr=150):
    return {"type": kind, "moving_time": secs, "distance": metres, "average_heartrate": hr}


def _reps(raw, sport="run", **anchors):
    return sr.summarise_reps(sport, [sr._lap(sport, x) for x in raw], anchors)


def test_kilometre_laps_are_joined_into_the_real_reps():
    """A watch that laps every km tags all of these as work; the session was 2x3 km."""
    raw = [_lap("WORK", 300, 1000), _lap("WORK", 218, 1000), _lap("WORK", 218, 1000),
           _lap("WORK", 218, 1000), _lap("WORK", 240, 760), _lap("WORK", 222, 1000),
           _lap("RECOVERY", 1, 4), _lap("WORK", 222, 1000), _lap("WORK", 222, 1000),
           _lap("WORK", 306, 1000)]
    reps = _reps(raw, run_threshold_s_per_km=220)
    assert [r["duration_s"] for r in reps["reps"]] == [654, 666]
    assert (reps["first"], reps["last"]) == (218.0, 222.0)
    assert reps["fade_pct"] == 1.8  # slower at the end is a positive fade


def test_steady_and_easy_sessions_have_no_reps():
    steady = [_lap("WORK", 285 + d, 1000) for d in (0, 25, 3, 40, 1, 30)]
    assert _reps(steady) is None
    walk_breaks = [_lap("WORK", 900, 3000), _lap("WORK", 120, 150), _lap("WORK", 900, 3000)]
    assert _reps(walk_breaks, run_threshold_s_per_km=220) is None


def test_power_fade_is_positive_when_power_drops():
    raw = [{"type": t, "moving_time": 240, "distance": 1800, "average_watts": w}
           for t, w in (("WORK", 250), ("RECOVERY", 120), ("WORK", 225))]
    assert _reps(raw, "bike", ftp_w=250)["fade_pct"] == 10.0


def test_the_paired_calendar_event_beats_the_plan():
    events = [{"id": 1, "category": "WORKOUT", "type": "Run", "name": "A", "moving_time": 3600},
              {"id": 2, "category": "WORKOUT", "type": "Run", "name": "B", "moving_time": 1200}]
    act = {"moving_time": 3500, "paired_event_id": 2}
    assert sr.pick_planned("run", act, events, [])["name"] == "B"
    assert sr.pick_planned("run", {"moving_time": 3500}, events, [])["name"] == "A"
    assert sr.pick_planned("bike", act, events, []) is None


def _last_synthetic_day() -> tuple[dt.date, str]:
    act = IntervalsClient().list_activities(MONDAY, synthetic.ANCHOR_END)[-1]
    return dt.date.fromisoformat(act["start_date_local"][:10]), sr.sport_family(act["type"])


def test_review_session_runs_offline(tmp_data_dir):
    day, sport = _last_synthetic_day()
    res = runner.invoke(app, ["review-session", "--date", day.isoformat(), "--sport", sport])
    assert res.exit_code == 0, res.output
    review = load_json(session_review_path(day, sport))
    assert review["done"]["duration_s"] > 0
    assert any("no planned session" in m for m in review["missing"])


def test_review_session_says_when_there_is_nothing(tmp_data_dir):
    res = runner.invoke(app, ["review-session", "--date", "2020-01-01"])
    assert res.exit_code == 1 and "No swim, bike or run" in res.output
    assert runner.invoke(app, ["review-session", "--sport", "golf"]).exit_code == 2


def _planned(day, sport, name, minutes, tss=50):
    return {"date": (MONDAY + dt.timedelta(days=day)).isoformat(), "sport": sport, "name": name,
            "category": "WORKOUT", "intensity_class": "easy",
            "planned_duration_s": minutes * 60, "planned_tss": tss}


def _acts(rows):
    return pd.DataFrame([{"date": MONDAY + dt.timedelta(days=d), "sport": s, "name": n,
                          "duration_s": m * 60, "distance_m": 0.0, "tss": t,
                          "intensity_class": None} for d, s, n, m, t in rows])


def test_week_review_matches_moved_missed_and_extra_sessions():
    plan = {"plan_id": "p", "weeks": [{
        "start_date": MONDAY.isoformat(), "phase": "base", "is_recovery": False,
        "sessions": [_planned(1, "bike", "Trainer", 60), _planned(2, "run", "Easy", 40),
                     _planned(3, "swim", "Swim", 45), _planned(4, "other", "Strength", 30),
                     _planned(6, "run", "Long run", 100)]}]}
    acts = _acts([(1, "virtualride", "Zwift", 62, 55), (3, "run", "Easy, a day late", 41, 40),
                  (4, "weighttraining", "Gym", 30, 10), (4, "openwaterswim", "Lake", 20, 15),
                  (4, "bike", "Commute", 15, 5)])
    r = week_review.build_review(MONDAY, acts, pd.DataFrame(), plan,
                                 data_through=MONDAY + dt.timedelta(days=4))
    done = {c["planned"]["name"]: c["moved"] for c in r["sessions"]["completed"]}
    assert done == {"Trainer": False, "Easy": True, "Strength": False, "Swim": True}
    assert r["sessions"]["missed"] == []
    assert [s["name"] for s in r["sessions"]["to_come"]] == ["Long run"]
    assert [s["name"] for s in r["sessions"]["extra"]] == ["Commute"]
    assert r["by_sport"]["bike"]["sessions"] == 2
    assert r["totals"]["planned_tss"] == 250 and r["totals"]["planned_tss_so_far"] == 200
    assert any("data ends" in m for m in r["missing"])


def test_a_session_not_done_by_the_end_of_the_data_is_missed():
    plan = {"plan_id": "p", "weeks": [{"start_date": MONDAY.isoformat(), "phase": "base",
                                       "is_recovery": True,
                                       "sessions": [_planned(1, "swim", "Swim", 45)]}]}
    r = week_review.build_review(MONDAY, _acts([(2, "run", "Run", 40, 40)]), pd.DataFrame(), plan,
                                 data_through=MONDAY + dt.timedelta(days=20))
    assert [s["name"] for s in r["sessions"]["missed"]] == ["Swim"]


def test_review_week_runs_offline(tmp_data_dir):
    assert runner.invoke(app, ["fetch"]).exit_code == 0
    save_json(active_plan_path(), {"plan_id": "p", "weeks": []})
    res = runner.invoke(app, ["review-week", "--week", "2026-06-10"])
    assert res.exit_code == 0, res.output
    r = load_json(week_review_path(MONDAY))
    assert r["totals"]["hours"] > 0 and r["load"]["end"]["ctl"] > 0
    assert len(r["previous_weeks"]) == 4
    assert runner.invoke(app, ["review-week", "--week", "2027-01-01"]).exit_code == 1


def test_trainer_rides_count_as_bike_load():
    acts = _acts([(0, "virtualride", "Zwift", 60, 70), (0, "openwaterswim", "Lake", 30, 20)])
    day = metrics.daily_tss(acts).iloc[0]
    assert (day["bike"], day["swim"], day["combined"]) == (70, 20, 90)
    assert metrics.weekly_summary(acts)[0]["by_sport_tss"]["bike"] == 70
    assert metrics.sessions_per_week_by_sport(acts, weeks=1)["bike"] == 1


def test_connector_reads_have_offline_answers(tmp_data_dir):
    client = IntervalsClient()
    act = client.list_activities(MONDAY, synthetic.ANCHOR_END)[0]
    assert client.get_activity(act["id"])["id"] == act["id"]
    assert client.get_streams(act["id"]) == {}
    assert client.list_events(MONDAY, synthetic.ANCHOR_END) == []

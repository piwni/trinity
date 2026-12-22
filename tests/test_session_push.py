"""push-session: the readiness gate, replacing the planned event, and the read-back."""

from __future__ import annotations

import datetime as dt
import json

import pytest
from typer.testing import CliRunner

from trinity.cli import app
from trinity.connectors.intervals import IntervalsClient
from trinity.models.common import Sport
from trinity.models.plan import IntensityClass, PlannedSession
from trinity.models.readiness import ReadinessFlag, ReadinessReport
from trinity.planning import session_push as sp
from trinity.storage.io import load_json, save_json
from trinity.storage.paths import push_overrides_path, readiness_path

runner = CliRunner()
DAY = "2026-06-16"


def _session(**kw) -> dict:
    base = {
        "date": DAY, "sport": "bike", "name": "VO2 5x4", "intensity_class": "hard",
        "structure": [
            {"kind": "warmup", "duration_s": 900,
             "target": {"type": "power", "low_abs": 120, "high_abs": 160}},
            {"reps": 5, "substeps": [
                {"kind": "interval", "duration_s": 240,
                 "target": {"type": "power", "low_abs": 270, "high_abs": 288}},
                {"kind": "recovery", "duration_s": 240,
                 "target": {"type": "power", "low_abs": 120, "high_abs": 150}}]},
        ],
    }
    return base | kw


# What intervals.icu stores for the session above (shape taken from a real event).
STORED = {"steps": [
    {"power": {"start": 120, "end": 160, "units": "w"}, "warmup": True, "duration": 900},
    {"reps": 5, "text": "5x", "duration": 2400, "steps": [
        {"power": {"start": 270, "end": 288, "units": "w"}, "duration": 240},
        {"power": {"start": 120, "end": 150, "units": "w"}, "duration": 240}]},
]}


def _readiness(flag: str, day: str = "2026-06-15") -> ReadinessReport:
    return ReadinessReport(date=dt.date.fromisoformat(day), overall_flag=ReadinessFlag(flag),
                           recommended_action="easy or rest")


def _run(tmp_path, session: dict, *args: str):
    path = tmp_path / "session.json"
    path.write_text(json.dumps(session), encoding="utf-8")
    return runner.invoke(app, ["push-session", str(path), *args])


def _events() -> list[dict]:
    day = dt.date.fromisoformat(DAY)
    return IntervalsClient().list_events(day, day)


def test_push_writes_the_event_with_its_targets(tmp_data_dir):
    save_json(readiness_path(), _readiness("green").model_dump(mode="json"))
    res = _run(tmp_data_dir, _session(), "--time", "06:30")
    assert res.exit_code == 0, res.output
    [event] = _events()
    assert event["external_id"] == "aithlete-2026-06-16-bike-VO2_5x4"
    assert event["start_date_local"] == "2026-06-16T06:30:00"
    assert event["moving_time"] == 900 + 5 * 480
    assert "Warmup\n- 15m 120-160w" in event["description"]
    assert "- 4m 270-288w" in event["description"]


def test_dry_run_pushes_nothing(tmp_data_dir):
    res = _run(tmp_data_dir, _session(), "--dry-run")
    assert res.exit_code == 0, res.output
    assert "270-288w" in res.output and _events() == []


def test_red_readiness_blocks_hard_work_until_overridden(tmp_data_dir):
    save_json(readiness_path(), _readiness("red").model_dump(mode="json"))
    res = _run(tmp_data_dir, _session())
    assert res.exit_code == 1 and _events() == []
    assert "BLOCKED" in res.output

    assert _run(tmp_data_dir, _session(), "--override", "  ").exit_code == 1

    res = _run(tmp_data_dir, _session(), "--override", "HRV strap was loose")
    assert res.exit_code == 0, res.output
    assert len(_events()) == 1
    [entry] = load_json(push_overrides_path())
    assert entry["reason"] == "HRV strap was loose" and entry["intensity"] == "hard"


def test_red_readiness_lets_an_easy_session_through(tmp_data_dir):
    save_json(readiness_path(), _readiness("red").model_dump(mode="json"))
    easy = _session(name="Easy spin", intensity_class="easy", structure=[
        {"duration_s": 2700, "target": {"type": "power", "low_pct": 0.5, "high_pct": 0.6}}])
    assert _run(tmp_data_dir, easy).exit_code == 0


def test_hard_steps_labelled_easy_are_still_gated():
    session = PlannedSession.model_validate(_session(intensity_class="easy"))
    assert sp.effective_intensity(session, {"ftp_w": 250.0}) is IntensityClass.HARD
    # Without an FTP the watts say nothing, so the label stands.
    assert sp.effective_intensity(session, {}) is IntensityClass.EASY


def test_missing_or_old_readiness_warns_but_does_not_block():
    session = PlannedSession.model_validate(_session())
    none = sp.readiness_gate(session, IntensityClass.HARD, None)
    old = sp.readiness_gate(session, IntensityClass.HARD, _readiness("red", "2026-06-10"))
    assert not none.blocked and "no readiness" in none.message
    assert not old.blocked and "6 days" in old.message


def test_a_changed_session_replaces_the_planned_one_and_keeps_its_time(tmp_data_dir):
    planned = _session(name="Bike key set", intensity_class="easy", structure=[])
    assert _run(tmp_data_dir, planned, "--time", "07:15").exit_code == 0
    res = _run(tmp_data_dir, _session())
    assert res.exit_code == 0, res.output
    assert "replaces: Bike key set" in res.output
    [event] = _events()
    assert event["name"] == "VO2 5x4"
    assert event["external_id"] == "aithlete-2026-06-16-bike-Bike_key_set"
    assert event["start_date_local"].endswith("07:15:00")


def test_two_candidates_need_an_explicit_id(tmp_data_dir):
    for name in ("Bike one", "Bike two"):
        assert _run(tmp_data_dir, _session(
            name=name, external_id=f"aithlete-{name[-3:]}")).exit_code == 0
    res = _run(tmp_data_dir, _session())
    assert res.exit_code == 1 and "external_id" in res.output
    assert len(_events()) == 2
    assert _run(tmp_data_dir, _session(external_id="aithlete-two")).exit_code == 0
    assert len(_events()) == 2


def test_read_back_accepts_what_was_sent():
    session = PlannedSession.model_validate(_session())
    assert sp.stored_problems(session, {"workout_doc": STORED}) == []


@pytest.mark.parametrize(("break_it", "expected"), [
    (lambda d: d["steps"][1]["steps"][0].pop("power"), "target 270-288w was dropped"),
    (lambda d: d["steps"][1].update(reps=1), "sent 5 repeats"),
    (lambda d: d["steps"].pop(), "sent 2 step(s), stored 1"),
    (lambda d: d["steps"][0].update(duration=15), "sent 900 s"),
    (lambda d: d["steps"][0]["power"].update(end=16), "stored [16, 120]"),
])
def test_read_back_names_what_was_lost(break_it, expected):
    doc = json.loads(json.dumps(STORED))
    break_it(doc)
    session = PlannedSession.model_validate(_session())
    assert expected in "; ".join(sp.stored_problems(session, {"workout_doc": doc}))


def test_read_back_understands_paces():
    swim = PlannedSession(date=dt.date(2026, 6, 16), sport=Sport.SWIM, name="Swim", structure=[
        {"distance_m": 500, "target": {"type": "pace", "low_abs": 110, "high_abs": 106}}])
    good = {"distance": 500, "duration": 540,
            "pace": {"start": 110, "end": 106, "units": "secs/100m"}}
    assert sp.stored_problems(swim, {"workout_doc": {"steps": [good]}}) == []
    assert sp.stored_problems(swim, None) == ["the event is not on the calendar"]


def test_a_lost_target_fails_the_command(tmp_data_dir, monkeypatch):
    """Live path with the network replaced: the push 'succeeds' but drops a target."""
    doc = json.loads(json.dumps(STORED))
    del doc["steps"][0]["power"]
    calendar: list[dict] = []

    class FakeClient:
        offline = False

        def list_events(self, *_):
            return calendar

        def push_events(self, events, upsert=True):
            calendar[:] = [e | {"workout_doc": doc} for e in events]

    monkeypatch.setattr("trinity.cli.IntervalsClient", FakeClient)
    res = _run(tmp_data_dir, _session())
    assert res.exit_code == 1
    assert "120-160w was dropped" in res.output


def test_bpm_targets_are_refused_instead_of_dropped(tmp_data_dir):
    bad = _session(structure=[{"duration_s": 1800, "target": {"type": "hr", "low_abs": 140}}])
    res = _run(tmp_data_dir, bad)
    assert res.exit_code == 2 and "LTHR" in res.output

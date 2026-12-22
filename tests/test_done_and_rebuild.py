"""mark-done, rebuild and waivers: progress and exceptions kept out of the plan's text."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from test_season_cli import _spec, _write_spec
from trinity.cli import app
from trinity.models.plan import TrainingPlan, Waiver
from trinity.planning import done_log
from trinity.planning.gate import validate_with_profile
from trinity.planning.season import build_plan_from_file
from trinity.planning.validator import validate_plan
from trinity.reports.season_report import is_done, prescription
from trinity.storage.io import load_json
from trinity.storage.paths import active_plan_path, done_log_path, plan_path, reports_dir

runner = CliRunner()
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _mark(spec_path, *args):
    return runner.invoke(app, ["mark-done", str(spec_path), *args])


def _sessions(plan) -> dict:
    return {s.name: s for s in plan.all_sessions()}


def test_mark_done_reaches_the_plan_without_changing_its_load(tmp_data_dir):
    path = _write_spec(tmp_data_dir, _spec())
    before, _ = build_plan_from_file(path)
    # Read as a prescription, this text would be 40 minutes of hard work.
    res = _mark(path, "--through", "2026-09-09", "--note", "2026-09-09:bike:did 2x20' @ 212 W")
    assert res.exit_code == 0, res.output
    after, _ = build_plan_from_file(path)
    got = _sessions(after)
    assert [got[n].done for n in ("Run easy", "Bike Z2", "Swim aerobic")] == [True, True, False]
    assert got["Bike Z2"].done_note == "did 2x20' @ 212 W"
    assert [s.planned_tss for s in after.all_sessions()] == [
        s.planned_tss for s in before.all_sessions()]


def test_the_log_wins_over_the_spec_and_the_spec_still_works_alone(tmp_data_dir):
    path = _write_spec(tmp_data_dir, _spec())  # its meta says done_through 2026-09-08
    plan, _ = build_plan_from_file(path)
    assert [s.done for s in plan.all_sessions()] == [True, False, False]
    assert _mark(path, "--through", "2026-09-10").exit_code == 0
    plan, _ = build_plan_from_file(path)
    assert all(s.done for s in plan.all_sessions())


def test_notes_add_up_and_a_second_note_replaces_the_first(tmp_data_dir):
    path = _write_spec(tmp_data_dir, _spec())
    _mark(path, "--through", "2026-09-08", "--note", "2026-09-08:run:first try")
    _mark(path, "--through", "2026-09-09", "--note", "2026-09-08:run:5:10/km, HR 138",
          "--note", "2026-09-09:bike:fine")
    log = done_log.load("t-season")
    assert [(n.sport.value, n.text) for n in log.notes] == [
        ("run", "5:10/km, HR 138"), ("bike", "fine")]
    assert log.done_through == dt.date(2026, 9, 9)
    assert yaml.safe_load(done_log_path("t-season").read_text())["done_through"] == log.done_through


@pytest.mark.parametrize("args", [
    ["--through", "2099-01-01"],                                         # future
    ["--through", "2026-01-01"],                                         # before the plan
    ["--through", "2026-09-09", "--note", "2026-09-09:run:wrong day"],   # no such session
    ["--through", "2026-09-09", "--note", "no colons"],
    ["--through", "2026-09-09", "--note", "2026-09-09:golf:18 holes"],
])
def test_mark_done_refuses_what_it_cannot_place(tmp_data_dir, args):
    path = _write_spec(tmp_data_dir, _spec())
    assert _mark(path, *args).exit_code == 2
    assert not done_log_path("t-season").exists()


def test_reports_escape_the_note():
    s = {"date": "2026-09-08", "description": "Z2", "done_note": "<b>easy</b>"}
    assert prescription(s) == "Z2 <b>Done:</b> &lt;b&gt;easy&lt;/b&gt;"
    assert is_done(s, dt.date(2026, 9, 8)) and not is_done(s, dt.date(2026, 9, 7))


def _with_history(tmp_data_dir):
    assert runner.invoke(app, ["fetch"]).exit_code == 0
    assert runner.invoke(app, ["profile"]).exit_code == 0


def test_rebuild_writes_plan_active_pointer_and_reports(tmp_data_dir):
    _with_history(tmp_data_dir)
    path = _write_spec(tmp_data_dir, _spec())
    _mark(path, "--through", "2026-09-08", "--note", "2026-09-08:run:felt smooth")
    res = runner.invoke(app, ["rebuild", str(path), "--no-pdf"])
    assert res.exit_code == 0, res.output
    assert load_json(active_plan_path())["plan_id"] == "t-season"
    assert load_json(plan_path("t-season")) == load_json(active_plan_path())
    assert "felt smooth" in (reports_dir() / "t-season.html").read_text(encoding="utf-8")


def _failing_spec() -> dict:
    """A second week with twice the load."""
    spec = _spec()
    spec["races"][0]["date"] = "2026-11-01"
    heavier = [s | {"minutes": s["minutes"] * 2} for s in spec["weeks"][0]["sessions"]]
    spec["weeks"].append(spec["weeks"][0] | {"index": 2, "start": "2026-09-14",
                                             "sessions": heavier})
    return spec


def test_rebuild_stops_at_the_guardrails_and_leaves_the_old_plan(tmp_data_dir):
    _with_history(tmp_data_dir)
    good = _write_spec(tmp_data_dir, _spec())
    assert runner.invoke(app, ["rebuild", str(good), "--no-pdf"]).exit_code == 0
    before = load_json(active_plan_path())
    bad = _write_spec(tmp_data_dir, _failing_spec())
    res = runner.invoke(app, ["rebuild", str(bad), "--no-pdf"])
    assert res.exit_code == 1 and "Nothing was written" in res.output
    assert load_json(active_plan_path()) == before


def test_rebuild_asks_for_history_first(tmp_data_dir):
    path = _write_spec(tmp_data_dir, _spec())
    res = runner.invoke(app, ["rebuild", str(path), "--no-pdf"])
    assert res.exit_code == 1 and "trinity fetch" in res.output
    assert not plan_path("t-season").exists()


def _plan(waivers: list[dict]) -> TrainingPlan:
    from trinity.planning.season import build_plan
    spec = _failing_spec()
    spec["meta"]["waivers"] = waivers
    return build_plan(spec)


def test_a_waiver_accepts_its_error_and_keeps_it_visible():
    codes = {i.code for i in validate_plan(_plan([])).errors}
    assert "weekly_tss_jump" in codes
    reason = "Return from holiday; the first week was short."
    rep = validate_plan(_plan([{"code": c, "reason": reason} for c in codes]))
    assert rep.ok and {i.code for i in rep.waived} == codes
    assert all(i.waived_reason == reason for i in rep.waived)


def test_a_waiver_for_another_week_does_not_apply_and_is_reported():
    rep = validate_plan(_plan([{"code": "weekly_tss_jump", "week": [1],
                                "reason": "Applies to the wrong week."}]))
    assert "weekly_tss_jump" in {i.code for i in rep.errors}
    assert "unused_waiver" in {i.code for i in rep.warnings}


def test_a_waiver_needs_a_reason(tmp_data_dir):
    with pytest.raises(ValueError):
        Waiver(code="weekly_tss_jump", reason="")
    spec = _failing_spec()
    spec["meta"]["waivers"] = [{"code": "weekly_tss_jump"}]
    res = runner.invoke(app, ["build-plan", str(_write_spec(tmp_data_dir, spec))])
    assert res.exit_code == 1 and "invalid_spec" in res.output


@pytest.mark.parametrize("season", ["2026-malbork", "2028-b", "2028-hamburg"])
def test_the_shipped_examples_pass_and_match_their_specs(season, monkeypatch):
    from trinity.config import get_config
    monkeypatch.setenv("TRINITY_DATA_DIR", str(EXAMPLES / "data"))
    get_config.cache_clear()
    try:
        plan, issues = build_plan_from_file(EXAMPLES / f"season-{season}.yaml")
        assert plan is not None, issues
        rep = validate_with_profile(plan)
        assert rep.ok, [i.message for i in rep.errors]
        assert "unused_waiver" not in {i.code for i in rep.issues}
        stored = TrainingPlan.model_validate(load_json(plan_path(plan.plan_id)))
        same = {"generated_at", "inputs"}
        assert stored.model_dump(exclude=same) == plan.model_dump(exclude=same)
    finally:
        get_config.cache_clear()


def test_aero_needs_its_races(tmp_data_dir):
    assert runner.invoke(app, ["aero"]).exit_code == 2
    assert runner.invoke(app, ["aero", "--races", "yesterday"]).exit_code == 2
    res = runner.invoke(app, ["aero", "--races", "2026-05-30:My 70.3:disc"])
    assert res.exit_code == 1 and "TRINITY_OFFLINE=false" in res.output


def test_help_shows_colon_formats_as_written():
    """Rich turns `:word:` into an emoji when the word is one it knows."""
    import typer
    from rich.emoji import Emoji
    for name, cmd in typer.main.get_command(app).commands.items():
        texts = [cmd.help or "", *(getattr(p, "help", None) or "" for p in cmd.params)]
        for text in texts:
            assert Emoji.replace(text) == text, f"{name}: {text}"


def _pushed(tmp_data_dir, plan: dict, *args) -> list[str]:
    from trinity.storage.io import save_json
    path = plan_path("t-push")
    save_json(path, plan)
    res = runner.invoke(app, ["push", str(path), "--dry-run", "--no-set-active", *args])
    assert res.exit_code == 0, res.output
    out = path.parent / "t-push-events.json"
    return [e["start_date_local"][:10] for e in load_json(out)["events"]] if out.exists() else []


def test_push_leaves_past_and_finished_days_alone(tmp_data_dir):
    today = dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    day = {k: (today + dt.timedelta(days=k)).isoformat() for k in (-1, 0, 1, 2)}
    sessions = [{"date": day[k], "sport": "run", "name": f"Run {k}", "planned_tss": 30,
                 "planned_duration_s": 1800, "done": k == 0} for k in day]
    plan = {"plan_id": "t-push", "athlete_id": "athlete", "starting_ctl": 40,
            "start_date": monday.isoformat(), "weeks": [
        {"week_index": 1, "start_date": monday.isoformat(), "phase": "base", "sessions": sessions}]}
    plan["waivers"] = [{"code": i.code, "reason": "Only the push range is under test."}
                       for i in validate_plan(TrainingPlan.model_validate(plan)).errors]
    assert _pushed(tmp_data_dir, plan) == [day[1], day[2]]
    assert _pushed(tmp_data_dir, plan, "--end", day[1]) == [day[1]]
    assert _pushed(tmp_data_dir, plan, "--start", day[-1], "--end", day[1]) == [day[-1], day[1]]

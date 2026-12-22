"""What has been trained so far, kept next to the plan and out of the spec.

The spec says what is planned. Progress changes every few days, so it lives in
``data/plans/<plan_id>-done.yaml``, written by ``trinity mark-done``:

    plan_id: goal-2028-b
    done_through: 2026-12-20
    notes:
      - {date: 2026-12-16, sport: run, text: "2x20 at 3:37 and 3:38, HR 167 at the end"}

``build-plan`` lays it over the plan. Notes go into their own field, never into
the description: the description is parsed for prescribed work, so "did 2x20' @
212 W" written there would change the planned load.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from trinity.models.common import Sport
from trinity.models.plan import EventCategory, PlannedSession, TrainingPlan
from trinity.storage.paths import done_log_path


class DoneLogError(ValueError):
    pass


class DoneNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: dt.date
    sport: Sport
    text: str = Field(min_length=1)


class DoneLog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str
    done_through: dt.date | None = None
    notes: list[DoneNote] = Field(default_factory=list)


def load(plan_id: str) -> DoneLog:
    path = done_log_path(plan_id)
    if not path.exists():
        return DoneLog(plan_id=plan_id)
    try:
        return DoneLog.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (ValidationError, yaml.YAMLError) as exc:
        raise DoneLogError(f"cannot read {path}: {exc}") from exc


def save(log: DoneLog) -> Path:
    path = done_log_path(log.plan_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = log.model_dump(mode="json")
    # Real dates, so the file reads "2026-12-20" without quotes.
    data["done_through"] = log.done_through
    data["notes"] = [{"date": n.date, "sport": n.sport.value, "text": n.text} for n in log.notes]
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100),
                    encoding="utf-8")
    return path


def parse_note(raw: str) -> DoneNote:
    """``DATE:SPORT:text``. The text may contain colons (paces do)."""
    parts = raw.split(":", 2)
    if len(parts) != 3:
        raise DoneLogError(f"note must be DATE:SPORT:text, got {raw!r}")
    try:
        return DoneNote(date=dt.date.fromisoformat(parts[0].strip()),
                        sport=Sport(parts[1].strip().lower()), text=parts[2].strip())
    except (ValueError, ValidationError) as exc:
        raise DoneLogError(f"note must be DATE:SPORT:text with sport one of "
                           f"{', '.join(s.value for s in Sport)}, got {raw!r}") from exc


def _session_for(plan: TrainingPlan, note: DoneNote) -> PlannedSession | None:
    """The session a note belongs to: the longest in that sport on that day."""
    hits = [s for s in plan.all_sessions() if s.date == note.date and s.sport is note.sport
            and s.category is not EventCategory.NOTE]
    return max(hits, key=lambda s: s.planned_duration_s, default=None)


def update(plan: TrainingPlan, *, through: dt.date, notes: list[DoneNote]) -> DoneLog:
    """The plan's log with a new ``done_through`` and the notes added. A note for
    the same day and sport replaces the earlier one."""
    first = min((s.date for s in plan.all_sessions()), default=plan.start_date)
    last = max((s.date for s in plan.all_sessions()), default=plan.start_date)
    if not first <= through <= last:
        raise DoneLogError(f"{through} is outside the plan ({first} to {last})")
    for n in notes:
        if _session_for(plan, n) is None:
            raise DoneLogError(f"the plan has no {n.sport.value} session on {n.date}")
    log = load(plan.plan_id)
    log.done_through = through
    new = {(n.date, n.sport): n for n in [*log.notes, *notes]}
    log.notes = sorted(new.values(), key=lambda n: (n.date, n.sport.value))
    return log


def done_through(plan_id: str, spec_meta: dict) -> dt.date | None:
    """The log's date, or the spec's own ``done_through`` where there is no log."""
    logged = load(plan_id).done_through
    if logged:
        return logged
    given = spec_meta.get("done_through")
    return dt.date.fromisoformat(str(given)) if given else None


def overlay(plan: TrainingPlan, spec_meta: dict) -> TrainingPlan:
    """Mark sessions done and attach their notes, in place."""
    through = done_through(plan.plan_id, spec_meta)
    if through:
        for s in plan.all_sessions():
            s.done = s.date <= through and s.category is not EventCategory.NOTE
    for note in load(plan.plan_id).notes:
        session = _session_for(plan, note)
        # The spec can change after a note was written; the note then has no home.
        if session is not None:
            session.done_note = note.text
    return plan

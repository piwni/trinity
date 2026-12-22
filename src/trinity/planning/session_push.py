"""Rules for putting one session on the calendar.

`push` sends a whole plan; this is the daily case, where the coach writes or
changes a single workout. Three things can go wrong without anyone noticing, and
each has a check here:

- hard work goes out on a red-readiness day (``readiness_gate``);
- a changed session lands next to the planned one instead of replacing it
  (``event_to_replace``);
- intervals.icu accepts the text but drops a step or a target, so the watch shows
  something else than the coach wrote (``stored_problems``).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from trinity.models.common import Sport
from trinity.models.plan import (
    EventCategory,
    IntensityClass,
    PlannedSession,
    Target,
    TargetType,
    WorkoutStep,
)
from trinity.models.readiness import ReadinessFlag, ReadinessReport
from trinity.planning.prescription import (
    WORK_FROM,
    Segment,
    content_class,
    derive_intensity,
)
from trinity.planning.workout_builder import (
    EXTERNAL_ID_PREFIX,
    SPORT_TO_TYPE,
    fmt_target,
)

# A readiness report older than this says nothing about the session's day.
READINESS_MAX_AGE_DAYS = 2

_ORDER = {IntensityClass.EASY: 0, IntensityClass.MODERATE: 1, IntensityClass.HARD: 2}
_THRESHOLD_ANCHOR = {Sport.RUN: "run_threshold_s_per_km", Sport.SWIM: "css_s_per_100m"}


class SessionPushError(ValueError):
    pass


# --- how hard is it, really -------------------------------------------------
def _target_intensity(t: Target, sport: Sport, anchors: dict) -> float | None:
    """The target as a share of threshold, or None when it cannot be known."""
    if t.type is TargetType.RPE and t.low_pct is not None:
        rpe = t.low_pct * 10
        return 1.0 if rpe >= 8 else 0.85 if rpe >= 6 else 0.6
    pct = [v for v in (t.low_pct, t.high_pct) if v is not None]
    if pct:
        return sum(pct) / len(pct)
    absolute = [v for v in (t.low_abs, t.high_abs) if v is not None]
    if not absolute:
        return None
    mid = sum(absolute) / len(absolute)
    if t.type is TargetType.POWER and anchors.get("ftp_w"):
        return mid / anchors["ftp_w"]
    threshold = anchors.get(_THRESHOLD_ANCHOR.get(sport, ""))
    if t.type is TargetType.PACE and threshold:
        return threshold / mid
    return None


def _step_minutes(step: WorkoutStep, sport: Sport, share: float, anchors: dict) -> float:
    if step.duration_s is not None:
        return step.duration_s / 60
    threshold = anchors.get(_THRESHOLD_ANCHOR.get(sport, ""))
    if step.distance_m is None or not threshold:
        return 0.0
    per_unit = 100 if sport is Sport.SWIM else 1000
    return step.distance_m / per_unit * threshold / share / 60


def _segments(steps: list[WorkoutStep], sport: Sport, anchors: dict,
              reps: int = 1) -> list[Segment]:
    out: list[Segment] = []
    for step in steps:
        if step.is_repeat:
            out += _segments(step.substeps, sport, anchors, reps * step.reps)
            continue
        share = _target_intensity(step.target, sport, anchors)
        if share is not None and share >= WORK_FROM[sport]:
            out.append(Segment(reps * _step_minutes(step, sport, share, anchors), share))
    return out


def structure_duration_s(steps: list[WorkoutStep]) -> int:
    """Total time of the timed steps (steps set by distance count as zero)."""
    return sum(s.reps * structure_duration_s(s.substeps) if s.is_repeat else s.duration_s or 0
               for s in steps)


def effective_intensity(session: PlannedSession, anchors: dict) -> IntensityClass:
    """The session's label, upgraded if its text or its steps are harder."""
    minutes = (session.planned_duration_s or structure_duration_s(session.structure)) / 60
    label = derive_intensity(session.intensity_class, session.description, session.sport,
                             anchors=anchors, session_minutes=minutes)
    found = content_class(_segments(session.structure, session.sport, anchors), minutes)
    return found if found is not None and _ORDER[found] > _ORDER[label] else label


# --- readiness gate ---------------------------------------------------------
@dataclass(frozen=True)
class Gate:
    blocked: bool
    message: str | None = None


def readiness_gate(session: PlannedSession, intensity: IntensityClass,
                   report: ReadinessReport | None) -> Gate:
    """Red readiness blocks moderate and hard work. Easy sessions always pass, and
    a missing or old report warns, because it can neither clear nor block."""
    if session.category is not EventCategory.WORKOUT or intensity is IntensityClass.EASY:
        return Gate(False)
    if report is None:
        return Gate(False, "no readiness check on file; run `trinity readiness` first")
    age = (session.date - report.date).days
    if age > READINESS_MAX_AGE_DAYS:
        return Gate(False, f"the last readiness check is from {report.date}, {age} days before "
                           "this session; run `trinity fetch` and `trinity readiness`")
    if report.overall_flag is ReadinessFlag.RED:
        return Gate(True, f"readiness is RED ({report.date}: {report.recommended_action}) and "
                          f"this session is {intensity.value}")
    return Gate(False)


# --- which event does it replace --------------------------------------------
def event_to_replace(session: PlannedSession, external_id: str,
                     events: list[dict]) -> dict | None:
    """The calendar event this session should overwrite, if there is one.

    An event with the same id always wins. Otherwise a single Trinity workout in
    the same sport on that day is taken as the one being changed, since a
    renamed session gets a new id and would be added next to it. With several
    candidates the choice is the author's, so this raises.
    """
    same_id = [e for e in events if e.get("external_id") == external_id]
    if same_id:
        return same_id[0]
    if session.external_id or session.category is not EventCategory.WORKOUT:
        return None  # the author named an id that is not there yet: a new event
    day, kind = session.date.isoformat(), SPORT_TO_TYPE[session.sport]
    ours = [e for e in events
            if str(e.get("external_id") or "").startswith(EXTERNAL_ID_PREFIX)
            and e.get("category") == EventCategory.WORKOUT.value
            and e.get("type") == kind and str(e.get("start_date_local", "")).startswith(day)]
    if len(ours) > 1:
        listed = "; ".join(f"{e.get('name')} ({e['external_id']})" for e in ours)
        raise SessionPushError(
            f"{day} already has {len(ours)} {session.sport.value} sessions: {listed}. "
            "Set \"external_id\" in the session file to the one to replace, or to a new id "
            "to add another.")
    return ours[0] if ours else None


def event_time(event: dict) -> dt.time:
    return dt.datetime.fromisoformat(event["start_date_local"]).time()


# --- did it arrive ----------------------------------------------------------
_DOC_KEY = {TargetType.POWER: "power", TargetType.PACE: "pace", TargetType.HR: "hr"}
_NUMBER = re.compile(r"(\d+):(\d\d)|(\d+)")


def _sent_values(step: WorkoutStep, sport: Sport) -> set[int]:
    """The numbers in the target text as sent, paces in seconds. "/100m" is a unit."""
    text = fmt_target(step, sport).replace("/100m", "")
    return {int(m[1]) * 60 + int(m[2]) if m[1] else int(m[3]) for m in _NUMBER.finditer(text)}


def _compare(sent: list[WorkoutStep], stored: list[dict], sport: Sport, where: str) -> list[str]:
    if len(sent) != len(stored):
        return [f"{where}: sent {len(sent)} step(s), stored {len(stored)}"]
    out: list[str] = []
    for i, (a, b) in enumerate(zip(sent, stored, strict=True), start=1):
        at = f"{where} step {i}"
        if a.is_repeat:
            if b.get("reps") != a.reps:
                out.append(f"{at}: sent {a.reps} repeats, stored {b.get('reps') or 'none'}")
            else:
                out += _compare(a.substeps, b.get("steps") or [], sport, at)
            continue
        if a.distance_m is not None:
            if round(b.get("distance") or 0) != round(a.distance_m):
                out.append(f"{at}: sent {a.distance_m:g} m, stored {b.get('distance') or 'none'}")
        elif b.get("duration") != a.duration_s:
            out.append(f"{at}: sent {a.duration_s} s, stored {b.get('duration') or 'none'}")
        key, text = _DOC_KEY.get(a.target.type), fmt_target(a, sport)
        if key is None or not text:
            continue
        target = b.get(key) or {}
        got = {round(target[k]) for k in ("start", "end", "value") if target.get(k) is not None}
        if not got:
            out.append(f"{at}: the {key} target {text} was dropped")
        elif got != _sent_values(a, sport):
            out.append(f"{at}: sent {text}, stored {sorted(got)} {target.get('units', '')}".rstrip())
    return out


def stored_problems(session: PlannedSession, stored: dict | None) -> list[str]:
    """Differences between the session sent and the event read back."""
    if stored is None:
        return ["the event is not on the calendar"]
    if session.category is not EventCategory.WORKOUT or not session.structure:
        return []
    doc = stored.get("workout_doc") or {}
    return _compare(session.structure, doc.get("steps") or [], session.sport, "workout")

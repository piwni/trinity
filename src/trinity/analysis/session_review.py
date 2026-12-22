"""Planned against done, for one session.

Collects what the coach needs to judge a session: what was planned, what was
done, the reps one by one, and the drift over the session. It reports numbers and
says what is missing. Whether the session was good is the agent's call.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

from trinity.analysis.durability import aerobic_decoupling
from trinity.analysis.sports import sport_family
from trinity.models.common import Sport
from trinity.planning.prescription import WORK_FROM

REVIEWED_SPORTS = ("swim", "bike", "run")

MIN_REP_S = 30
# A lap this close to the session's best sustained lap belongs to a rep...
REP_SHARE = 0.90
# ...and the easy laps between reps must be at least this much slower, or the
# session is steady with some ups and downs, not intervals.
GAP_SHARE = 0.85
# Shorter laps are button presses and rounding, not a recovery.
MIN_LAP_S = 10
_ANCHOR = {"bike": "ftp_w", "run": "run_threshold_s_per_km"}


def pick_activity(activities: list[dict], sport: str) -> tuple[dict | None, list[dict]]:
    """The day's longest activity in a sport, and the others in that sport."""
    mine = sorted((a for a in activities if sport_family(a.get("type")) == sport),
                  key=lambda a: a.get("moving_time") or 0, reverse=True)
    return (mine[0], mine[1:]) if mine else (None, [])


def _delta_pct(done: float | None, planned: float | None) -> float | None:
    if not done or not planned:
        return None
    return round((done - planned) / planned * 100, 1)


def pick_planned(sport: str, activity: dict, events: list[dict],
                 plan_sessions: list[dict]) -> dict | None:
    """What was planned: the calendar event first (it holds the latest version of
    the session), then the active plan. The event the provider paired with the
    activity wins; otherwise the one closest in duration."""
    moving = activity.get("moving_time") or 0
    ours = [e for e in events if e.get("category") == "WORKOUT"
            and sport_family(e.get("type")) == sport]
    paired = [e for e in ours if activity.get("paired_event_id")
              and e.get("id") == activity["paired_event_id"]]
    if ours:
        e = (paired or sorted(ours, key=lambda x: abs((x.get("moving_time") or 0) - moving)))[0]
        return {"source": "calendar", "name": e.get("name"),
                "duration_s": e.get("moving_time") or None,
                "tss": e.get("icu_training_load") or None,
                "description": e.get("description")}
    mine = [s for s in plan_sessions if s["category"] == "WORKOUT" and s["sport"] == sport]
    if not mine:
        return None
    s = min(mine, key=lambda x: abs(x["planned_duration_s"] - moving))
    return {"source": "plan", "name": s["name"], "duration_s": s["planned_duration_s"] or None,
            "tss": s["planned_tss"] or None, "intensity": s["intensity_class"],
            "description": s["description"]}


def _pace(sport: str, seconds: float | None, metres: float | None) -> float | None:
    """Seconds per km for a run, per 100 m for a swim."""
    if not seconds or not metres or sport not in ("run", "swim"):
        return None
    return round(seconds / metres * (1000 if sport == "run" else 100), 1)


def _lap(sport: str, lap: dict) -> dict:
    out = {
        "type": (lap.get("type") or "").lower() or None,
        "duration_s": lap.get("moving_time"),
        "distance_m": round(lap["distance"]) if lap.get("distance") else None,
        "avg_hr": lap.get("average_heartrate"),
        "max_hr": lap.get("max_heartrate"),
    }
    if sport == "bike":
        out["avg_w"] = lap.get("average_watts")
    else:
        key = "pace_s_per_km" if sport == "run" else "pace_s_per_100m"
        out[key] = _pace(sport, lap.get("moving_time"), lap.get("distance"))
    return out


def summarise_reps(sport: str, laps: list[dict], anchors: dict | None = None) -> dict | None:
    """The work reps of an interval session, first against last.

    A rep is a run of consecutive laps near the session's best sustained speed or
    power. The provider's own tags cannot be used for this: a watch that laps
    every kilometre turns 2x20 minutes into nineteen "work" laps, and its
    intensity figure rates a tired cool-down as hard as the work. Swims are left
    to the laps, because a pool session mixes distances and a first-to-last
    comparison across them means nothing. With a known threshold, blocks below
    work intensity are not reps either: easy running split by walk breaks.
    """
    if sport not in ("bike", "run"):
        return None
    laps = [lap for lap in laps if (lap["duration_s"] or 0) >= MIN_LAP_S]
    sustained = [_output(sport, lap) for lap in laps if lap["duration_s"] >= MIN_REP_S]
    best = max(sustained, default=0.0)
    if not best:
        return None
    blocks: list[list[dict]] = []
    gaps: list[list[dict]] = [[]]
    for lap in laps:
        if _output(sport, lap) >= REP_SHARE * best:
            if gaps[-1] or not blocks:
                blocks.append([])
                gaps.append([])
            blocks[-1].append(lap)
        else:
            gaps[-1].append(lap)
    between = [_output(sport, _join(sport, g)) for g in gaps[1:-1] if g]
    if len(blocks) < 2 or max(between, default=best) > GAP_SHARE * best:
        return None
    reps = [_join(sport, b) for b in blocks]
    longest = max((r["duration_s"] for r in reps), default=0)
    # Strides, openers and a last push are not reps of the main set.
    reps = [r for r in reps if r["duration_s"] >= max(MIN_REP_S, longest / 2)]
    key = "avg_w" if sport == "bike" else "pace_s_per_km"
    if len(reps) < 2 or any(not r[key] for r in reps):
        return None
    mean = sum(r[key] for r in reps) / len(reps)
    if threshold := (anchors or {}).get(_ANCHOR[sport]):
        share = mean / threshold if sport == "bike" else threshold / mean
        if share < WORK_FROM[Sport(sport)]:
            return None
    first, last = reps[0], reps[-1]
    # Pace counts down as it gets faster, so flip it: positive is always a fade.
    change = (last[key] - first[key]) / first[key] * 100
    return {
        "count": len(reps), "measure": key, "reps": reps,
        "mean": round(mean, 1),
        "first": first[key], "last": last[key],
        "fade_pct": round(-change if sport == "bike" else change, 1),
        "hr_first": first["avg_hr"], "hr_last": last["avg_hr"],
    }


def _output(sport: str, lap: dict) -> float:
    """Watts, or speed in m/s: higher is harder."""
    if sport == "bike":
        return float(lap.get("avg_w") or 0)
    return (lap["distance_m"] or 0) / lap["duration_s"] if lap["duration_s"] else 0.0


def _join(sport: str, laps: list[dict]) -> dict:
    secs = sum(lap["duration_s"] or 0 for lap in laps)
    metres = sum(lap["distance_m"] or 0 for lap in laps)

    def weighted(key: str) -> float | None:
        known = [(lap[key], lap["duration_s"]) for lap in laps
                 if lap.get(key) and lap["duration_s"]]
        total = sum(t for _, t in known)
        return round(sum(v * t for v, t in known) / total, 1) if total else None

    out = {"duration_s": secs, "distance_m": metres or None, "avg_hr": weighted("avg_hr")}
    if sport == "bike":
        out["avg_w"] = weighted("avg_w")
    else:
        out["pace_s_per_km"] = _pace(sport, secs, metres)
    return out


def drift(sport: str, activity: dict, streams: dict[str, dict]) -> dict | None:
    """First half against second half, for runs and rides."""
    if sport not in ("run", "bike"):
        return None
    if any(k not in streams for k in ("time", "distance", "heartrate")):
        return None
    cols = {"t": streams["time"]["data"], "dist": streams["distance"]["data"],
            "hr": streams["heartrate"]["data"]}
    power = sport == "bike" and "watts" in streams
    if power:
        cols["watts"] = streams["watts"]["data"]
    # On a trainer the device may hold the power, so a fade is not a measurement.
    indoor = sport == "bike" and (activity.get("type") == "VirtualRide"
                                  or bool(activity.get("trainer")) or "latlng" not in streams)
    ref = None
    if sport == "run" and activity.get("moving_time") and activity.get("distance"):
        ref = activity["moving_time"] / (activity["distance"] / 1000)
    res = aerobic_decoupling(pd.DataFrame(cols), output="power" if power else "speed",
                             reference_pace_s_per_km=ref, measure_fade=not indoor)
    if res is None:
        return None
    return {"decoupling_pct": res.decoupling_pct, "fade_pct": res.fade_pct,
            "first_half_hr": res.first_half_hr, "second_half_hr": res.second_half_hr,
            "stopped_s": res.stopped_s, "trustworthy": res.trustworthy}


def build_review(day: dt.date, sport: str, activity: dict, *, others: list[dict],
                 planned: dict | None, detail: dict, streams: dict[str, dict],
                 anchors: dict | None = None) -> dict:
    moving, metres = activity.get("moving_time"), activity.get("distance")
    laps = [_lap(sport, lap) for lap in detail.get("icu_intervals") or []]
    reps = summarise_reps(sport, laps, anchors)
    halves = drift(sport, activity, streams)
    done = {
        "name": activity.get("name"), "type": activity.get("type"),
        "duration_s": moving, "elapsed_s": activity.get("elapsed_time"),
        "distance_m": round(metres) if metres else None,
        "tss": activity.get("icu_training_load"),
        "avg_hr": activity.get("average_heartrate"), "max_hr": activity.get("max_heartrate"),
    }
    if sport == "bike":
        done["avg_w"] = activity.get("icu_average_watts") or activity.get("average_watts")
        done["np_w"] = activity.get("icu_weighted_avg_watts")
    else:
        key = "pace_s_per_km" if sport == "run" else "pace_s_per_100m"
        done[key] = _pace(sport, moving, metres)

    missing, notes = [], []
    if planned is None:
        missing.append("no planned session in this sport on the calendar or in the active plan")
    if not laps:
        missing.append("no laps or reps on the activity")
    if sport != "swim" and halves is None:
        missing.append("no first-half/second-half drift: streams are missing or too short")
    if halves and not halves["trustworthy"]:
        notes.append("the drift disagrees with the device's own pace; do not use it")
    if halves and reps:
        notes.append("interval session: read the reps, not the drift")
    if others:
        notes.append(f"{len(others)} more {sport} activity(ies) that day, not reviewed here")
    return {
        "date": day.isoformat(), "sport": sport,
        "planned": planned, "done": done,
        "vs_plan": {
            "duration_pct": _delta_pct(moving, (planned or {}).get("duration_s")),
            "tss_pct": _delta_pct(done["tss"], (planned or {}).get("tss")),
        },
        "reps": reps, "laps": laps, "drift": halves,
        "others": [{"name": a.get("name"), "duration_s": a.get("moving_time")} for a in others],
        "notes": notes, "missing": missing,
    }

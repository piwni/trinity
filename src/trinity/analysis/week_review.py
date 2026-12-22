"""Planned against done, for one week, from the local store.

Matches each planned session to an activity, totals each sport, and puts the
week's load and recovery next to the athlete's own baseline. Works offline: it
only reads what `trinity fetch` already stored.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

from trinity.analysis import metrics
from trinity.analysis.sports import sport_family

SPORTS = ("swim", "bike", "run", "strength", "other")


def monday_of(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def _planned_family(session: dict) -> str:
    if session["sport"] == "other":
        return "strength" if "strength" in session["name"].lower() else "other"
    return session["sport"]


def match_sessions(planned: list[dict], done: list[dict], through: dt.date) -> dict:
    """Pair planned sessions with activities of the same sport.

    Same day first, then anywhere in the week, because moving a session is not
    missing it. Within a day the closest duration wins. Planned sessions after
    ``through`` are still to come, not missed.
    """
    due = [s for s in planned if dt.date.fromisoformat(s["date"]) <= through]
    free = list(range(len(done)))
    pairs: dict[int, tuple[int, bool]] = {}
    for same_day in (True, False):
        options = sorted(
            (abs(done[j]["duration_s"] - s["planned_duration_s"]), i, j)
            for i, s in enumerate(planned) if i not in pairs
            for j in free
            if _planned_family(s) == done[j]["family"]
            and (not same_day or done[j]["date"].isoformat() == s["date"]))
        for _, i, j in options:
            if i in pairs or j not in free:
                continue
            pairs[i] = (j, not same_day)
            free.remove(j)

    def brief(s: dict) -> dict:
        return {"date": s["date"], "sport": _planned_family(s), "name": s["name"],
                "intensity": s["intensity_class"],
                "minutes": round(s["planned_duration_s"] / 60), "tss": round(s["planned_tss"])}

    def did(a: dict) -> dict:
        return {"date": a["date"].isoformat(), "sport": a["family"], "name": a["name"],
                "minutes": round(a["duration_s"] / 60), "tss": round(a["tss"])}

    completed = [{"planned": brief(planned[i]), "done": did(done[j]), "moved": moved}
                 for i, (j, moved) in sorted(pairs.items())]
    return {
        "completed": completed,
        "missed": [brief(s) for i, s in enumerate(planned) if i not in pairs and s in due],
        "to_come": [brief(s) for i, s in enumerate(planned) if i not in pairs and s not in due],
        "extra": [did(done[j]) for j in free],
    }


def _week_mean(wellness: pd.DataFrame, column: str) -> float | None:
    if wellness.empty or column not in wellness:
        return None
    vals = pd.to_numeric(wellness[column], errors="coerce").dropna()
    return round(float(vals.mean()), 1) if len(vals) else None


def _recovery(wellness: pd.DataFrame, monday: dt.date, through: dt.date) -> dict:
    if wellness.empty:
        return {}
    week = wellness[(wellness["date"] >= monday) & (wellness["date"] <= through)]
    # The baseline ends the day before, so the week is not compared with itself.
    before = wellness[wellness["date"] < monday]
    base = metrics.hrv_rhr_baselines(before, monday - dt.timedelta(days=1)) if len(before) else {}
    return {
        "hrv_ms": _week_mean(week, "hrv_rmssd_ms"),
        "hrv_baseline_60d_ms": base.get("hrv_baseline_60d_ms"),
        "hrv_swc_ms": base.get("hrv_swc_ms"),
        "resting_hr_bpm": _week_mean(week, "resting_hr_bpm"),
        "resting_hr_baseline_bpm": base.get("resting_hr_baseline_bpm"),
        "sleep_hours": _week_mean(week, "sleep_hours"),
        "weight_kg": _week_mean(week, "weight_kg"),
        "days_with_data": int(len(week)),
    }


def _load(activities: pd.DataFrame, wellness: pd.DataFrame, day: dt.date) -> dict | None:
    fetched = metrics.fetched_combined_load(wellness, as_of=day)
    if fetched:
        return fetched
    past = activities[activities["date"] <= day]
    return metrics.latest_load(past).get("combined") if len(past) else None


def build_review(monday: dt.date, activities: pd.DataFrame, wellness: pd.DataFrame,
                 plan: dict | None, *, data_through: dt.date) -> dict:
    sunday = monday + dt.timedelta(days=6)
    through = min(sunday, data_through)
    rows = (activities[(activities["date"] >= monday) & (activities["date"] <= sunday)]
            if not activities.empty else activities)
    done = [{"date": r.date, "family": sport_family(r.sport),
             "name": None if pd.isna(r.name_) else r.name_,
             "duration_s": float(r.duration_s or 0), "distance_m": float(r.distance_m or 0),
             "tss": float(r.tss or 0)}
            for r in rows.rename(columns={"name": "name_"}).itertuples()]
    # Race transitions are recorded as activities but are not sessions.
    if not rows.empty:
        keep = rows["sport"].ne("transition").tolist()
        done = [d for d, k in zip(done, keep, strict=True) if k]

    planned = [s for w in (plan or {}).get("weeks", []) for s in w["sessions"]
               if s["category"] != "NOTE"
               and monday.isoformat() <= s["date"] <= sunday.isoformat()]
    week = next((w for w in (plan or {}).get("weeks", [])
                 if w["start_date"] == monday.isoformat()), None)
    due = [s for s in planned if s["date"] <= through.isoformat()]

    by_sport = {}
    for sport in SPORTS:
        d = [a for a in done if a["family"] == sport]
        p = [s for s in planned if _planned_family(s) == sport]
        if d or p:
            by_sport[sport] = {
                "sessions": len(d), "planned_sessions": len(p),
                "hours": round(sum(a["duration_s"] for a in d) / 3600, 2),
                "planned_hours": round(sum(s["planned_duration_s"] for s in p) / 3600, 2),
                "km": round(sum(a["distance_m"] for a in d) / 1000, 1),
                "tss": round(sum(a["tss"] for a in d)),
                "planned_tss": round(sum(s["planned_tss"] for s in p)),
            }

    tss, due_tss = sum(a["tss"] for a in done), sum(s["planned_tss"] for s in due)
    start_load = _load(activities, wellness, monday - dt.timedelta(days=1))
    end_load = _load(activities, wellness, through)
    ramp = (round(end_load["ctl"] - start_load["ctl"], 1) if start_load and end_load else None)

    missing = []
    if plan is None:
        missing.append("no active plan, so nothing to compare the week with")
    elif not planned:
        missing.append(f"the active plan ({plan['plan_id']}) has no sessions this week")
    if not done:
        missing.append("no activities stored for this week")
    if through < sunday:
        missing.append(f"data ends {through}; later days are not in this review")
    recovery = _recovery(wellness, monday, through)
    if not recovery.get("days_with_data"):
        missing.append("no wellness data this week")

    before = (activities[activities["date"] < monday] if not activities.empty else activities)
    return {
        "week_start": monday.isoformat(), "week_end": sunday.isoformat(),
        "data_through": through.isoformat(),
        "plan_id": (plan or {}).get("plan_id"),
        "phase": (week or {}).get("phase"), "is_recovery": (week or {}).get("is_recovery"),
        "totals": {
            "tss": round(tss), "hours": round(sum(a["duration_s"] for a in done) / 3600, 2),
            "planned_tss": round(sum(s["planned_tss"] for s in planned)),
            "planned_hours": round(sum(s["planned_duration_s"] for s in planned) / 3600, 2),
            "planned_tss_so_far": round(due_tss),
            "tss_pct_of_plan_so_far": round(tss / due_tss * 100) if due_tss else None,
        },
        "by_sport": by_sport,
        "sessions": match_sessions(planned, done, through),
        "load": {"start": start_load, "end": end_load, "ctl_change": ramp},
        "recovery": recovery,
        "previous_weeks": metrics.weekly_summary(before, weeks=4),
        "missing": missing,
    }

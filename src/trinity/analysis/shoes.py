"""Shoe mileage against a cited lifespan.

The ledger (``data/shoes/pairs.yaml``, private) says which pairs exist, which
role each one takes, and how many kilometres were already counted by hand.
Runs on or after a pair's ``count_from`` are added from the activity store.
A run is fast when its name says so (threshold, VO2, hills, a race, ``Run 4x10``);
everything else is easy. ``Carrera`` is not a race: on a Spanish-language watch
it is just the word for a run.

Amber starts at a fraction of the low end of the lifespan. Red starts at the
high end. Both bounds are typical ranges, not a promise for one athlete.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from trinity.models.shoes import ShoeFlag, ShoePairResult, ShoeReport

ROLES = {"easy", "fast"}


class ShoeLedgerError(ValueError):
    """The shoe ledger is missing a field, or two pairs claim the same run."""


def load_ledger(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ShoeLedgerError(f"No shoe ledger at {path}")
    with path.open(encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    if not isinstance(doc, dict) or not isinstance(doc.get("pairs"), list):
        raise ShoeLedgerError(f"{path} needs a top-level 'pairs' list")
    return doc


def is_fast_run(name: str | None, rules: dict[str, Any]) -> bool:
    text = name or ""
    lowered = text.lower()
    for marker in rules.get("fast_name_markers") or []:
        if str(marker).lower() in lowered:
            return True
    pattern = rules.get("fast_interval_pattern")
    return bool(pattern and re.search(pattern, text))


def evaluate(
    activities: pd.DataFrame,
    ledger: dict[str, Any],
    rules: dict[str, Any],
    *,
    as_of: dt.date,
) -> ShoeReport:
    pairs = [_normalize_pair(raw, rules) for raw in ledger.get("pairs") or []]
    _reject_duplicate_ids(pairs)
    added = {p["id"]: 0.0 for p in pairs}
    unassigned = 0.0
    window_start = _window_start(pairs)

    for run in _run_rows(activities):
        role = "fast" if is_fast_run(run["name"], rules) else "easy"
        claimed = [p for p in pairs if _covers(p, run["date"], role)]
        if len(claimed) > 1:
            ids = ", ".join(p["id"] for p in claimed)
            raise ShoeLedgerError(
                f"{run['date']} {role} run is claimed by more than one pair: {ids}"
            )
        if len(claimed) == 1:
            added[claimed[0]["id"]] += run["km"]
        elif window_start is not None and run["date"] >= window_start:
            unassigned += run["km"]

    fraction = float(rules["alerts"]["amber_fraction_of_low"])
    results: list[ShoePairResult] = []
    for pair in pairs:
        used = pair["opening_km"] + added[pair["id"]]
        low, high = pair["lifespan_km"]
        flag = _flag(used, low, high, fraction)
        active = pair["retired"] is None or as_of <= pair["retired"]
        results.append(ShoePairResult(
            id=pair["id"],
            name=pair["name"],
            role=pair["role"],
            shoe_class=pair["shoe_class"],
            active=active,
            used_km=round(used, 2),
            lifespan_km_low=low,
            lifespan_km_high=high,
            flag=flag,
            message=_message(pair["name"], used, low, high, flag, active),
        ))

    report = ShoeReport(as_of=as_of, pairs=results, unassigned_km=round(unassigned, 2))
    report.alerts = [p.message for p in results if p.active and p.flag is not ShoeFlag.GREEN]
    return report.recompute_overall()


def _normalize_pair(raw: dict, rules: dict) -> dict:
    if not isinstance(raw, dict):
        raise ShoeLedgerError("each pair must be a mapping")
    missing = [k for k in ("id", "name", "shoe_class", "role", "bought") if raw.get(k) in (None, "")]
    if missing:
        raise ShoeLedgerError(f"pair {raw.get('id') or raw.get('name') or '?'} missing {', '.join(missing)}")
    role = str(raw["role"])
    if role not in ROLES:
        raise ShoeLedgerError(f"pair {raw['id']} role must be easy or fast, not {role!r}")
    shoe_class = str(raw["shoe_class"])
    override = raw.get("lifespan_km")
    if override:
        if not (isinstance(override, list) and len(override) == 2):
            raise ShoeLedgerError(f"pair {raw['id']} lifespan_km must be [low, high]")
        lifespan = (float(override[0]), float(override[1]))
    else:
        spec = (rules.get("classes") or {}).get(shoe_class) or {}
        band = spec.get("lifespan_km")
        if not (isinstance(band, list) and len(band) == 2):
            raise ShoeLedgerError(f"pair {raw['id']} has no lifespan for class {shoe_class!r}")
        lifespan = (float(band[0]), float(band[1]))
    if lifespan[0] <= 0 or lifespan[1] < lifespan[0]:
        raise ShoeLedgerError(f"pair {raw['id']} lifespan must be a positive low-to-high range")
    return {
        "id": str(raw["id"]),
        "name": str(raw["name"]),
        "role": role,
        "shoe_class": shoe_class,
        "bought": _date(raw["bought"], raw["id"], "bought"),
        "retired": _date(raw.get("retired"), raw["id"], "retired") if raw.get("retired") else None,
        "count_from": _date(raw["count_from"], raw["id"], "count_from") if raw.get("count_from") else None,
        "opening_km": float(raw.get("opening_km") or 0),
        "lifespan_km": lifespan,
    }


def _date(value: Any, pair_id: str, field: str) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError as exc:
        raise ShoeLedgerError(f"pair {pair_id} {field} is not a date: {value!r}") from exc


def _reject_duplicate_ids(pairs: list[dict]) -> None:
    seen: set[str] = set()
    for pair in pairs:
        if pair["id"] in seen:
            raise ShoeLedgerError(f"duplicate pair id {pair['id']}")
        seen.add(pair["id"])


def _window_start(pairs: list[dict]) -> dt.date | None:
    starts = [p["count_from"] for p in pairs if p["count_from"] is not None]
    return min(starts) if starts else None


def _covers(pair: dict, day: dt.date, role: str) -> bool:
    if pair["role"] != role or pair["count_from"] is None:
        return False
    if day < pair["count_from"] or day < pair["bought"]:
        return False
    return pair["retired"] is None or day <= pair["retired"]


def _run_rows(activities: pd.DataFrame) -> list[dict]:
    if activities is None or activities.empty or "sport" not in activities.columns:
        return []
    runs = activities[activities["sport"].astype(str).str.lower() == "run"]
    rows = []
    for rec in runs.to_dict(orient="records"):
        day = rec.get("date")
        if isinstance(day, dt.datetime):
            day = day.date()
        elif not isinstance(day, dt.date):
            day = dt.date.fromisoformat(str(day)[:10])
        rows.append({
            "date": day,
            "name": rec.get("name"),
            "km": float(rec.get("distance_m") or 0) / 1000,
        })
    return rows


def _flag(used: float, low: float, high: float, amber_fraction: float) -> ShoeFlag:
    if used >= high:
        return ShoeFlag.RED
    if used >= amber_fraction * low:
        return ShoeFlag.AMBER
    return ShoeFlag.GREEN


def _message(name: str, used: float, low: float, high: float, flag: ShoeFlag, active: bool) -> str:
    state = "in rotation" if active else "retired"
    span = f"{low:.0f}-{high:.0f} km"
    if flag is ShoeFlag.RED:
        return f"{name}: {used:.0f} km is past {span} ({state})."
    if flag is ShoeFlag.AMBER:
        return f"{name}: {used:.0f} km is inside {span} ({state})."
    return f"{name}: {used:.0f} km of {span} ({state})."

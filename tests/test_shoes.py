"""Shoe mileage: assign runs to a pair, then flag the pair against its lifespan."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
import pytest
import yaml

from trinity.analysis.shoes import ShoeLedgerError, evaluate, is_fast_run, load_ledger
from trinity.knowledge import load_shoe_rules
from trinity.models.shoes import ShoeFlag

RULES = {
    "alerts": {"amber_fraction_of_low": 0.8},
    "fast_name_markers": ["threshold", "vo2", "tempo", "anaerobic", "sprint", "hill", "intervals", "race"],
    "fast_interval_pattern": r"(?i)\brun\s+\d+\s*x\s*\d+",
    "classes": {
        "daily": {"lifespan_km": [500, 800]},
        "race": {"lifespan_km": [200, 300]},
    },
}


def _runs(*rows: tuple[str, str, float]) -> pd.DataFrame:
    return pd.DataFrame([
        {"date": dt.date.fromisoformat(d), "sport": "run", "name": name, "distance_m": km * 1000}
        for d, name, km in rows
    ])


def _pair(**overrides) -> dict:
    base = {
        "id": "peg",
        "name": "Pegasus",
        "shoe_class": "daily",
        "role": "easy",
        "bought": "2026-12-17",
        "opening_km": 0,
        "count_from": "2026-12-18",
    }
    base.update(overrides)
    return base


def test_fast_names_cover_hills_sprints_and_intervals_but_not_a_spanish_garmin_run():
    assert is_fast_run("Wroclaw - Run easy + 6x8s hills", RULES)
    assert is_fast_run("Wroclaw - Sprint", RULES)
    assert is_fast_run("Wroclaw - Anaerobic", RULES)
    assert is_fast_run("Wroclaw - Run 4x10", RULES)
    assert is_fast_run("Wroclaw - VO2 10x2", RULES)
    assert is_fast_run("10 km intervals", RULES)
    assert not is_fast_run("Wroclaw Carrera", RULES)
    assert not is_fast_run("Wroclaw Running", RULES)
    assert not is_fast_run("Morning Run", RULES)
    assert not is_fast_run("chill run", RULES)
    assert not is_fast_run("grace note", RULES)
    assert not is_fast_run(None, RULES)


def test_new_runs_split_by_role_and_opening_km_is_kept():
    ledger = {
        "pairs": [
            _pair(id="hoka", name="Hoka", role="easy", bought="2025-07-11",
                  retired="2026-12-17", opening_km=100, count_from=None),
            _pair(id="peg", name="Pegasus", role="easy"),
            _pair(id="kip", name="Kiprun", shoe_class="race", role="fast",
                  bought="2026-12-17", count_from="2026-12-18"),
        ]
    }
    acts = _runs(
        ("2026-12-17", "Wroclaw Running", 15.0),          # before count_from
        ("2026-12-18", "Wroclaw Running", 10.0),          # easy -> pegasus
        ("2026-12-18", "Wroclaw - Run 2x20", 16.0),       # fast -> kiprun
        ("2026-12-19", "Wroclaw - Threshold", 12.0),
    )
    report = evaluate(acts, ledger, RULES, as_of=dt.date(2026, 12, 19))
    by_id = {p.id: p for p in report.pairs}
    assert by_id["hoka"].used_km == 100
    assert by_id["hoka"].active is False
    assert by_id["peg"].used_km == 10
    assert by_id["kip"].used_km == 28
    assert report.unassigned_km == 0


def test_a_run_on_a_transition_day_is_fast_even_when_the_name_is_plain():
    ledger = {"pairs": [
        _pair(id="peg", name="Pegasus", role="easy"),
        _pair(id="kip", name="Kiprun", shoe_class="race", role="fast"),
    ]}
    acts = pd.DataFrame([
        {"date": dt.date(2026, 12, 18), "sport": "run", "name": "Sieraków 2026 - Run", "distance_m": 21000},
        {"date": dt.date(2026, 12, 18), "sport": "transition", "name": "T2", "distance_m": 200},
    ])
    report = evaluate(acts, ledger, RULES, as_of=dt.date(2026, 12, 18))
    by_id = {p.id: p for p in report.pairs}
    assert by_id["kip"].used_km == 21
    assert by_id["peg"].used_km == 0


def test_amber_below_the_low_end_says_approaching_and_red_says_past():
    ledger = {"pairs": [
        _pair(id="near", name="Near", opening_km=400, count_from=None, retired="2026-12-31"),
        _pair(id="done", name="Done", opening_km=800, count_from=None, retired="2026-12-31"),
    ]}
    report = evaluate(_runs(), ledger, RULES, as_of=dt.date(2026, 12, 19))
    by_id = {p.id: p for p in report.pairs}
    assert "approaching" in by_id["near"].message
    assert "inside" not in by_id["near"].message
    assert "past" in by_id["done"].message


def test_missing_name_or_distance_does_not_crash_or_look_like_zero_life():
    acts = pd.DataFrame([{
        "date": dt.date(2026, 12, 18), "sport": "run",
        "name": float("nan"), "distance_m": float("nan"),
    }])
    report = evaluate(acts, {"pairs": [_pair()]}, RULES, as_of=dt.date(2026, 12, 18))
    assert report.pairs[0].used_km == 0
    assert report.pairs[0].flag is ShoeFlag.GREEN


def test_same_day_swap_gives_the_day_to_the_new_pair():
    ledger = {"pairs": [
        _pair(id="old", name="Old", bought="2026-01-01", count_from="2026-01-01",
              retired="2026-06-01", opening_km=0),
        _pair(id="new", name="New", bought="2026-06-01", count_from="2026-06-01"),
    ]}
    report = evaluate(
        _runs(("2026-05-31", "Morning Run", 8), ("2026-06-01", "Morning Run", 5)),
        ledger, RULES, as_of=dt.date(2026, 6, 1),
    )
    by_id = {p.id: p for p in report.pairs}
    assert by_id["old"].used_km == 8
    assert by_id["old"].active is False
    assert by_id["new"].used_km == 5


def test_an_active_pair_without_count_from_is_rejected():
    with pytest.raises(ShoeLedgerError):
        evaluate(_runs(), {"pairs": [_pair(count_from=None)]}, RULES, as_of=dt.date(2026, 12, 19))


def test_amber_near_the_low_end_and_red_at_the_high_end():
    ledger = {"pairs": [
        _pair(id="near", opening_km=400, count_from="2026-01-01"),   # 400/500 = 0.8
        _pair(id="done", name="Done", opening_km=800, count_from="2026-01-01"),
        _pair(id="fresh", name="Fresh", opening_km=10, count_from="2026-01-01"),
    ]}
    report = evaluate(_runs(), ledger, RULES, as_of=dt.date(2026, 12, 19))
    by_id = {p.id: p for p in report.pairs}
    assert by_id["near"].flag is ShoeFlag.AMBER
    assert by_id["done"].flag is ShoeFlag.RED
    assert by_id["fresh"].flag is ShoeFlag.GREEN
    assert report.overall_flag is ShoeFlag.RED
    assert any("Done" in line for line in report.alerts)


def test_retired_pair_does_not_raise_the_active_alert():
    ledger = {"pairs": [
        _pair(id="old", name="Old", opening_km=900, retired="2026-12-17", count_from=None),
        _pair(id="new", name="New", opening_km=0),
    ]}
    report = evaluate(_runs(), ledger, RULES, as_of=dt.date(2026, 12, 19))
    assert report.overall_flag is ShoeFlag.GREEN
    assert report.alerts == []


def test_overlapping_active_pairs_of_the_same_role_are_rejected():
    ledger = {"pairs": [
        _pair(id="a"),
        _pair(id="b", name="Other"),
    ]}
    with pytest.raises(ShoeLedgerError):
        evaluate(_runs(("2026-12-18", "Morning Run", 5)), ledger, RULES,
                 as_of=dt.date(2026, 12, 18))


def test_a_run_after_the_rotation_starts_with_no_pair_is_unassigned():
    ledger = {"pairs": [_pair(role="fast", shoe_class="race")]}
    report = evaluate(_runs(("2026-12-18", "Morning Run", 8)), ledger, RULES,
                      as_of=dt.date(2026, 12, 18))
    assert report.unassigned_km == 8
    assert report.pairs[0].used_km == 0


def test_shipped_rules_and_sample_ledger_load():
    rules = load_shoe_rules()
    assert rules["alerts"]["amber_fraction_of_low"] == 0.8
    sample = Path("data/fixtures/shoes.sample.yaml")
    loaded = load_ledger(sample)
    report = evaluate(_runs(("2026-01-10", "Easy jog", 5)), loaded, rules,
                      as_of=dt.date(2026, 1, 10))
    assert report.pairs
    # The sample file is the documented shape, not a second copy of the logic.
    text = yaml.safe_load(sample.read_text())
    assert text["pairs"][0]["role"] in ("easy", "fast")

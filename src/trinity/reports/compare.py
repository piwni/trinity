"""Side-by-side view of two plans over the same weeks.

    trinity compare-plans SPEC_A.yaml SPEC_B.yaml --start 2026-11-30

A weekly table of hours, TSS, run km and session counts for both plans, then a
day-by-day table for every week where the plans differ. Weeks are paired by
start date. Without ``--end`` the view runs to the last week that differs.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import yaml

from trinity.reports.horizon import DOW, esc, fmt_h, summarize
from trinity.reports.season_report import hms, sport_icon
from trinity.storage.paths import plan_path, reports_dir


def _key(s: dict) -> tuple:
    return (s.get("sport"), s.get("name"), s.get("planned_duration_s"),
            s.get("description") or "", bool(s.get("is_brick")))


def _by_date(sessions: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for s in sessions:
        out.setdefault(s["date"], []).append(s)
    return out


def _summary(sessions: list[dict]) -> dict:
    sm = summarize(sessions)
    sm["tss"] = round(sum(s.get("planned_tss") or 0 for s in sessions
                          if s.get("category") != "NOTE"))
    return sm


def compare_plans(plan_a: dict, plan_b: dict, *, start: dt.date,
                  end: dt.date | None = None) -> list[dict]:
    """Pair the two plans' weeks from ``start`` and mark what differs.

    Each item has ``start_date``, ``week_index``, ``a``/``b`` summaries (with
    ``tss``), ``a_days``/``b_days`` (sessions by ISO date), ``changed`` and the
    sorted ``changed_days``.
    """
    weeks_a = {w["start_date"]: w for w in plan_a["weeks"]}
    weeks_b = {w["start_date"]: w for w in plan_b["weeks"]}
    paired = []
    for start_date in sorted(set(weeks_a) | set(weeks_b)):
        wk_start = dt.date.fromisoformat(start_date)
        if wk_start + dt.timedelta(days=6) < start or (end and wk_start > end):
            continue
        wa, wb = weeks_a.get(start_date), weeks_b.get(start_date)
        sa, sb = (wa or {}).get("sessions", []), (wb or {}).get("sessions", [])
        da, db = _by_date(sa), _by_date(sb)
        changed_days = sorted(d for d in set(da) | set(db)
                              if [_key(s) for s in da.get(d, [])] != [_key(s) for s in db.get(d, [])])
        paired.append({
            "start_date": start_date,
            "week_index": (wb or wa)["week_index"],
            "phase_a": (wa or {}).get("phase"), "phase_b": (wb or {}).get("phase"),
            "rec_a": bool((wa or {}).get("is_recovery")), "rec_b": bool((wb or {}).get("is_recovery")),
            "a": _summary(sa), "b": _summary(sb),
            "a_days": da, "b_days": db,
            "changed": bool(changed_days), "changed_days": changed_days,
        })
    if end is None:
        last = max((i for i, w in enumerate(paired) if w["changed"]), default=0)
        paired = paired[:last + 1]
    return paired


def _counts(sm: dict) -> str:
    return f"{sm['n_swim']}/{sm['n_bike']}/{sm['n_run']}"


def _delta(x: float, unit: str = "") -> str:
    if abs(x) < 0.05:
        return "–"
    return f"{x:+.1f}{unit}" if unit else f"{x:+.0f}"


def _cell(sessions: list[dict]) -> str:
    if not sessions:
        return "<span class='mut'>Rest</span>"
    out = []
    for s in sessions:
        brk = " <span class='tag t-moderate'>brick</span>" if s.get("is_brick") else ""
        out.append(f"<div class='ses'><b>{sport_icon(s)}{esc(s['name'])}</b>{brk} "
                   f"<span class='mono'>{hms(s['planned_duration_s'])}</span>"
                   f"<div class='small'>{esc(s.get('description') or '')}</div></div>")
    return "".join(out)


def render_comparison(weeks: list[dict], *, label_a: str, label_b: str, note: str = "",
                      focus_a: dict[int, str] | None = None,
                      focus_b: dict[int, str] | None = None) -> str:
    focus_a, focus_b = focus_a or {}, focus_b or {}
    first = dt.date.fromisoformat(weeks[0]["start_date"])
    last_end = dt.date.fromisoformat(weeks[-1]["start_date"]) + dt.timedelta(days=6)
    span = f"{first.strftime('%-d %b %Y')} – {last_end.strftime('%-d %b %Y')}"
    n_changed = sum(w["changed"] for w in weeks)

    parts: list[str] = []
    A = parts.append
    A("<!doctype html><html><head><meta charset='utf-8'>")
    A(f"<title>{esc(label_a)} vs {esc(label_b)} · {span}</title>")
    A(f"<style>{CSS}</style></head><body>")
    A(f"<h1>{esc(label_a)} vs {esc(label_b)}</h1>")
    A(f"<p class='sub'>{span}. {len(weeks)} weeks, {n_changed} of them different.</p>")
    if note:
        A(f"<p class='note'>{esc(note)}</p>")

    ta = _summary([s for w in weeks for d in w["a_days"].values() for s in d])
    tb = _summary([s for w in weeks for d in w["b_days"].values() for s in d])
    A("<table class='kpi'><tr><th></th><th class='r'>Total</th><th class='r'>TSS</th>"
      "<th class='r'>Swim</th><th class='r'>Bike</th><th class='r'>Run</th>"
      "<th class='r'>Run km</th><th class='r'>Strength</th></tr>")
    for label, t in ((label_a, ta), (label_b, tb)):
        A(f"<tr><th>{esc(label)}</th><td class='r mono'>{fmt_h(t['total_s'])}</td>"
          f"<td class='r mono'>{t['tss']}</td><td class='r mono'>{fmt_h(t['swim_s'])}</td>"
          f"<td class='r mono'>{fmt_h(t['bike_s'])}</td><td class='r mono'>{fmt_h(t['run_s'])}</td>"
          f"<td class='r mono'>{t['run_km']:.0f}</td><td class='r mono'>{fmt_h(t['strength_s'])}</td></tr>")
    A("</table>")

    A("<h2>Week by week</h2>")
    A("<table class='index'><tr><th rowspan='2'>Week</th><th rowspan='2'>Start</th>"
      f"<th colspan='5' class='ga'>{esc(label_a)}</th><th colspan='5' class='gb'>{esc(label_b)}</th>"
      "<th colspan='2'>Change</th></tr><tr>"
      + "<th class='r'>Hours</th><th class='r'>TSS</th><th class='r'>Bike h</th>"
        "<th class='r'>Run km</th><th class='r'>S/B/R</th>" * 2
      + "<th class='r'>Hours</th><th class='r'>TSS</th></tr>")
    for w in weeks:
        a, b = w["a"], w["b"]
        cls = " class='chg'" if w["changed"] else ""
        if w["rec_a"] and w["rec_b"]:
            rec = " · rec"
        elif w["rec_a"] or w["rec_b"]:
            rec = f" · rec in {esc(label_a if w['rec_a'] else label_b)}"
        else:
            rec = ""
        A(f"<tr{cls}><td>{w['week_index']}{rec}</td><td class='mono'>{esc(w['start_date'])}</td>"
          + "".join(f"<td class='r mono'>{fmt_h(x['total_s'])}</td><td class='r mono'>{x['tss']}</td>"
                    f"<td class='r mono'>{fmt_h(x['bike_s'])}</td><td class='r mono'>{x['run_km']:.0f}</td>"
                    f"<td class='r mono'>{_counts(x)}</td>" for x in (a, b))
          + f"<td class='r mono'>{_delta((b['total_s'] - a['total_s']) / 3600, ' h')}</td>"
            f"<td class='r mono'>{_delta(b['tss'] - a['tss'])}</td></tr>")
    A("</table>")

    for w in weeks:
        wk_start = dt.date.fromisoformat(w["start_date"])
        wk_end = wk_start + dt.timedelta(days=6)
        head = f"Week {w['week_index']} · {wk_start.strftime('%-d %b')} – {wk_end.strftime('%-d %b')}"
        if not w["changed"]:
            A(f"<p class='same'><b>{head}</b> · Same in both plans.</p>")
            continue
        a, b = w["a"], w["b"]
        A("<section class='week'>")
        A(f"<h2>{head}</h2>")
        A("<table class='side'><tr><th class='day'>Day</th>"
          f"<th>{esc(label_a)} · {fmt_h(a['total_s'])} · TSS {a['tss']}</th>"
          f"<th>{esc(label_b)} · {fmt_h(b['total_s'])} · TSS {b['tss']}</th></tr>")
        fa, fb = focus_a.get(w["week_index"], ""), focus_b.get(w["week_index"], "")
        if fa or fb:
            A(f"<tr class='foc'><td></td><td>{esc(fa)}</td><td>{esc(fb)}</td></tr>")
        for i in range(7):
            day = wk_start + dt.timedelta(days=i)
            iso = day.isoformat()
            cls = " class='chg'" if iso in w["changed_days"] else ""
            A(f"<tr{cls}><td class='day mono'>{DOW[i]} {day.strftime('%-d.%m')}</td>"
              f"<td>{_cell(w['a_days'].get(iso, []))}</td><td>{_cell(w['b_days'].get(iso, []))}</td></tr>")
        A("</table></section>")

    A("</body></html>")
    return "\n".join(parts)


def build_comparison(spec_a: Path, spec_b: Path, *, start: dt.date, end: dt.date | None = None,
                     label_a: str | None = None, label_b: str | None = None, note: str = "",
                     out_html: Path | None = None) -> tuple[Path, int, int]:
    """Write the comparison page for two season specs. Returns ``(path, weeks, changed)``."""
    specs = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in (spec_a, spec_b)]
    ids = [s["meta"]["plan_id"] for s in specs]
    plans = [json.loads(plan_path(i).read_text(encoding="utf-8")) for i in ids]
    focus = [{int(w["index"]): w.get("focus", "") for w in s["weeks"]} for s in specs]
    weeks = compare_plans(plans[0], plans[1], start=start, end=end)
    if not weeks:
        raise ValueError(f"no weeks to compare from {start}")
    page = render_comparison(weeks, label_a=label_a or ids[0], label_b=label_b or ids[1],
                             note=note, focus_a=focus[0], focus_b=focus[1])
    out_html = out_html or reports_dir() / f"compare-{ids[0]}-vs-{ids[1]}.html"
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(page, encoding="utf-8")
    return out_html, len(weeks), sum(w["changed"] for w in weeks)


CSS = """
:root { --ink:#14181f; --mut:#5b6675; --line:#d7dde6; --accent:#0b66c3; }
* { box-sizing: border-box; }
body { font: 10.5px/1.4 -apple-system, "Helvetica Neue", Arial, sans-serif; color: var(--ink); margin: 0; }
h1 { font-size: 22px; margin: 0 0 4px; letter-spacing: -0.3px; }
h2 { font-size: 14px; margin: 10px 0 4px; }
p { margin: 4px 0; }
.sub, .mut { color: var(--mut); }
.note { background: #f3f5f8; border-left: 3px solid var(--accent); padding: 6px 10px; margin: 8px 0 12px; }
table { border-collapse: collapse; width: 100%; margin: 6px 0; font-size: 10px; }
th, td { border: 1px solid var(--line); padding: 3px 6px; text-align: left; vertical-align: top; }
th { background: #eef2f7; font-size: 9px; text-transform: uppercase; letter-spacing: .3px; }
th.ga { background: #e3ebf5; } th.gb { background: #e7f3ea; }
td.r, th.r { text-align: right; }
table.kpi { width: auto; } table.kpi td { min-width: 64px; }
tr.chg td { background: #fffaf0; }
tr.foc td { color: var(--mut); font-size: 9.4px; font-style: italic; background: #fafbfc; }
.mono { font-family: "SF Mono", Menlo, Consolas, monospace; font-size: 9.6px; }
.small { font-size: 9.2px; color: var(--mut); }
.day { color: var(--mut); width: 64px; }
table.side td + td { width: 46%; }
.ses + .ses { margin-top: 4px; padding-top: 4px; border-top: 1px dashed var(--line); }
.same { color: var(--mut); margin: 6px 0; }
.tag { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 8.5px; font-weight: 700; text-transform: uppercase; }
.t-moderate { background: #fff1d6; color: #9a6b00; }
.ico { display: inline-block; width: 12px; height: 12px; margin-right: 3px; vertical-align: -2px; }
.ico svg { width: 12px; height: 12px; display: block; }
.i-swim { color: #0b66c3; } .i-bike { color: #c2410c; }
.i-run { color: #127a3f; } .i-strength { color: #6d28d9; }
.week { break-before: page; }
.week tr { break-inside: avoid; }
@page { size: A4 landscape; margin: 10mm 10mm 12mm; }
"""

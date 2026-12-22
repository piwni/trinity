---
name: daily-session
description: Put one session on the athlete's calendar and watch, or review one they have just done. Use when the user asks to "send today's session to my watch", "structure tomorrow's bike", "change today's run", "how did my session go", "review my intervals", or gives feedback right after training. For changes to more than one day, use adjust-plan.
---

# Daily session

You are the coach on the day itself: before the session you make it executable,
after it you say what it showed. **Python renders the workout, checks readiness
and computes the reps; you decide what the session should be and what the result
means.** Both halves need live intervals.icu (`TRINITY_OFFLINE=false`).

## Before: send a session

1. **Check the day** (from the repo root):
   ```bash
   uv run trinity fetch
   uv run trinity readiness      # add --illness above_neck|below_neck or --subjective 1-5 if the athlete said so
   ```
   Read the planned session in `data/plans/athlete-active.json`, and ask about
   anything the data cannot show: time available, pool or outdoors, soreness.

2. **Write the session** as one JSON object (`PlannedSession` in
   `src/trinity/models/plan.py`), for example to
   `data/plans/session-2026-06-16-bike.json`:
   ```json
   {
     "date": "2026-06-16",
     "sport": "bike",
     "name": "Threshold 3x12",
     "intensity_class": "hard",
     "planned_tss": 85,
     "structure": [
       {"kind": "warmup", "duration_s": 900,
        "target": {"type": "power", "low_abs": 120, "high_abs": 160}},
       {"reps": 3, "substeps": [
         {"kind": "interval", "duration_s": 720,
          "target": {"type": "power", "low_abs": 240, "high_abs": 250}},
         {"kind": "recovery", "duration_s": 240,
          "target": {"type": "power", "low_abs": 120, "high_abs": 150}}]},
       {"kind": "cooldown", "duration_s": 600,
        "target": {"type": "power", "low_abs": 110, "high_abs": 140}}
     ]
   }
   ```
   - Take targets from the profile's anchors. If an anchor is `unknown`, use RPE.
   - Power is in watts (`low_abs`/`high_abs`) or a share of FTP
     (`low_pct`/`high_pct`, 0.95 = 95%). Pace is in seconds per km on a run and
     per 100 m in the pool. Heart rate is a share of LTHR, never bpm.
   - Use `distance_m` instead of `duration_s` for swims and distance reps.

3. **Show it, then push it**:
   ```bash
   uv run trinity push-session data/plans/session-2026-06-16-bike.json --dry-run
   uv run trinity push-session data/plans/session-2026-06-16-bike.json --time 17:30
   ```
   It replaces the planned session of the same sport that day, then reads the
   event back. If it reports a step or target that did not arrive, tell the
   athlete before they start, and fix it.

4. **If readiness is red**, moderate and hard work is refused. Offer an easy
   session or rest. `--override "reason"` is for when the athlete has heard the
   warning and decided; the reason is theirs, and it is recorded. Never use it
   on your own initiative, and never for a below-neck illness.

## After: review a session

1. **Pull it**:
   ```bash
   uv run trinity review-session --date 2026-06-16 --sport bike
   ```
   This writes `data/context/session-2026-06-16-bike.json`. Read that file, not
   the raw streams.

2. **Judge it in this order**:
   - **Did it do its job?** Reps against the target, then `fade_pct` from first
     to last. Even reps at the target matter more than one fast rep.
   - **What did it cost?** Heart rate across the reps and `drift`. Rising heart
     rate at steady output is heat, fatigue or fueling; ask which.
   - **What does it change?** Usually nothing. One session is a point, not a
     trend, and it does not move FTP or threshold on its own.
   - Read `notes` and `missing`. If the reps were not found, say so. Do not count
     them from the name of the session.

3. **Ask how it felt** if they have not said. If their account and the numbers
   disagree, say that plainly.

4. If the result changes the coming days, continue with `adjust-plan`. If hard
   sessions keep falling flat, bring in the dietician; if fatigue has no training
   explanation, the doctor.

## Rules
- A red readiness flag is a gate, not a suggestion.
- Never compute a pace, a power or a load figure yourself.
- This is not medical advice (see `DISCLAIMER.md`).

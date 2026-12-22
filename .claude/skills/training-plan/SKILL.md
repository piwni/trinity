---
name: training-plan
description: Create a periodized multi-week triathlon training plan that targets the athlete's competition calendar. Use when the user asks to "build/create a training plan", "plan my next N weeks", or "get me ready for <race>". The plan is checked by a deterministic validator before anything is pushed.
---

# Training plan

You are an expert triathlon coach. You author the plan; a deterministic
Python validator enforces safety (ramp caps, recovery cadence, taper, race-day
form, intensity distribution, volume). **A plan that fails validation must not be
pushed** — fix it and re-validate.

## Steps

1. **Gather inputs** (run from repo root):
   ```bash
   uv run trinity fetch
   uv run trinity profile
   uv run trinity readiness
   uv run trinity context
   ```
   Then read:
   - `data/context/athlete.json` — current fitness (CTL/ATL/TSB per sport),
     baselines, PRs, durability, `missing` fields, readiness flag.
   - `data/calendar-athlete.json` — the competition calendar (A/B/C races).
     If it does not exist or lacks the target race, ask the user for the race
     name, date, distance bucket (sprint/olympic/half/full), and priority, and
     create/update this file.
   - `src/trinity/knowledge/triathlon/notes.md` — how great amateurs and pros train.
   - `src/trinity/knowledge/triathlon/rules.yaml` and `zones.yaml` — the numeric rules the
     validator will enforce. **Author within these from the start** (ramp,
     recovery weeks, taper, intensity distribution, frequency, long-session caps).

2. **Design the macro structure** working backwards from the A race: phases
   (base/build/peak/taper), a recovery week every 3rd–4th week, a taper of the
   right length, and an intensity distribution matching the athlete's level.
   Respect `weekly_volume_tolerance_hours` from the profile.

3. **Write a season spec** (the default for anything longer than a few weeks).
   One YAML file holds the races, the weeks and the reasoning, and every plan,
   report and PDF is built from it. Copy the closest example in `examples/` to
   `data/specs/<season>.yaml` and edit it; `examples/season-2026-malbork.yaml` is
   the smallest. Keep the athlete's spec in `data/`, which is private.
   ```bash
   uv run trinity rebuild data/specs/<season>.yaml
   ```
   This lints the spec, builds the plan, runs the guardrails, makes it the active
   plan and writes the reports and PDFs. If anything fails, nothing is written.
   Continue with step 5.

4. **Or write the plan JSON directly**, for a short block that needs no report,
   conforming to `src/trinity/models/plan.py`
   (`TrainingPlan` → `weeks` → `sessions` → `structure` of `WorkoutStep`s).
   - Set `starting_ctl` from the digest's combined CTL.
   - Set per-session `planned_tss`, `planned_duration_s`, `intensity_class`,
     `sport`, and (for key sessions) a structured `structure` with `target`s as
     fractions of the anchor (e.g. power `low_pct: 0.95` = 95% FTP).
   - Mark bricks `is_brick: true`; include at least one per build week.
   - Add the goal race as `goal_race`.
   Save to `data/plans/<plan_id>.json`.

5. **Validate, then push** (validation gates the push). Show the athlete the plan
   and get a yes first, because this writes to their calendar:
   ```bash
   uv run trinity validate data/plans/<plan_id>.json
   ```
   - If it FAILS: read each error, adjust the offending weeks/sessions, re-validate.
     Common fixes: lower a week's TSS to respect the ramp cap, insert/strengthen a
     recovery week, deepen the taper to hit the race-day TSB target, add easy volume
     to fix intensity distribution.
   - When it PASSES (warnings are acceptable, errors are not):
   ```bash
   uv run trinity push data/plans/<plan_id>.json --target intervals
   ```
   This stamps plan provenance (context hash, knowledge version), builds intervals
   workout text, and upserts the events (idempotent by `external_id`). Note any
   Garmin-sync warnings to the user.

## When a guardrail stops the plan

Change the plan first. Most errors are right. If the athlete has a reason to keep
the week as it is, the error can be accepted in the spec:

```yaml
meta:
  waivers:
    - code: weekly_tss_jump
      week: 6              # or a list of weeks
      reason: >
        Week 5 was cut short by travel, so the step back up looks larger than it is.
```

- Explain the risk and get the athlete's agreement before you add one. The reason
  says why this week is safe, not that the validator is in the way.
- Name the week. A waiver without one accepts the error everywhere.
- The error stays visible in `validate` and in the report. A waiver that no longer
  matches anything is a warning: remove it.
- Never waive an error while readiness is red or a doctor's flag is open.

## Two options

To help the athlete choose between two versions, write both specs, build each one,
and compare them:
```bash
uv run trinity build-plan data/specs/<a>.yaml
uv run trinity build-plan data/specs/<b>.yaml
uv run trinity compare-plans data/specs/<a>.yaml data/specs/<b>.yaml
```

## Rules
- Never push a plan with validation errors that are not accepted with a reason.
- Honor `provenance`: if FTP/CSS/threshold is `unknown`, prescribe by RPE/HR and
  schedule a test, rather than inventing a number.
- Keep ~75–85% of weekly time easy unless peaking. This is not medical advice.

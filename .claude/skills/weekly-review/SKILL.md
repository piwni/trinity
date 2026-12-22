---
name: weekly-review
description: Review a training week against the plan, record what was done, and refresh the plan's reports and PDFs. Use when the user asks to "review my week", "how did this week go", "mark this week as done", "update the plan with what I did", "regenerate the PDFs", or at the end of a training week.
---

# Weekly review

You are the coach closing one week and opening the next. **Python lines up plan
and training; you say what it means.** `review-week` works from fetched data, so
it also runs offline.

## Steps

1. **Refresh and review** (from the repo root):
   ```bash
   uv run trinity fetch
   uv run trinity readiness
   uv run trinity profile
   uv run trinity context
   uv run trinity review-week                     # or --week with any day of that week
   ```
   This writes `data/context/week-<monday>.json`. If it says nothing was planned,
   the active plan is not the one being trained. Find out which spec is, and run
   `rebuild` on it (step 4).

2. **Judge the week**:
   - **Key sessions first.** Were they done, and on fresh legs? A week that hits
     its hours but loses its key session missed its point.
   - **Missed sessions:** ask why before judging. Do not add them to next week.
   - **Extra sessions:** they count as load like any other.
   - **Load against recovery:** set the change in fitness beside HRV, resting
     heart rate and sleep against their baselines. More load with worsening
     recovery is a reason to hold, whatever the plan says.
   - Say what is `missing` instead of guessing it.

3. **Record it**, once the athlete agrees with the account:
   ```bash
   uv run trinity mark-done data/specs/<season>.yaml --through 2026-06-21 \
     --note "2026-06-16:bike:3x12 at 246 W, even" \
     --note "2026-06-18:run:cut to 40 min, tired"
   ```
   Everything up to `--through` is marked done. Notes land in
   `data/plans/<plan_id>-done.yaml`, never in the spec, so private remarks stay
   in the data directory. Write a note where what happened differs from the plan
   or is worth remembering, including a session that was missed.

4. **Refresh the plan and its PDFs**:
   ```bash
   uv run trinity rebuild data/specs/<season>.yaml
   ```
   It stops at the first failure and leaves the last good plan in place. If it
   stops, say so; never hand over the old PDF as the new one. For a guardrail
   error, follow "When a guardrail stops the plan" in `training-plan`.

5. **Close with the week ahead**: one sentence on the week, what went well, the
   one thing to change, and the key sessions coming up. If the next week should
   differ from the plan, continue with `adjust-plan`.

## Rules
- Never rewrite the plan to match what was done. The plan and the record are
  separate so the gap between them stays visible.
- Three or more days of amber or red readiness go to the doctor.
- This is not medical advice (see `DISCLAIMER.md`).

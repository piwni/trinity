# Changelog

## 0.1.0 (2026-12-22)

First release. One athlete, run locally, with intervals.icu as the live source.

### The team

- Three agents: a coach who leads, a doctor and a dietician, each with its own
  digest, rulebook and procedures.
- Skills for the everyday jobs: building the profile, planning a season,
  adjusting a plan, sending and reviewing a session, closing a week, reviewing
  health and nutrition, and writing a note for a human professional.
- A [runbook](docs/RUNBOOK.md) that gives each job as a sentence to ask and, where
  there is one, as commands to run by hand.

### Commands

- **Data:** `fetch`, `analyze`, `readiness`, `profile`, `context`. They run offline
  on a made-up athlete until you add a key.
- **Plans:** `rebuild` (plan, guardrails, reports and PDFs in one step),
  `build-plan`, `validate`, `push`, `mark-done`, `compare-plans`, `build-report`,
  `build-horizon`, `render-pdf`.
- **Daily:** `push-session` checks readiness, sends one workout and confirms it
  arrived; `review-session` and `review-week` set plan against training.
- **Health and food:** `health`, `nutrition`, `fitatu-import`, `food-gaps`, `food-map`.
- **Deeper analysis:** `durability`, `aero`, `shoes`.

### Safety

- A plan that breaks a guardrail is not pushed. An error can be accepted only with
  a written reason in the season spec, and it stays visible.
- A red readiness flag blocks moderate and hard sessions sent with `push-session`.
  An override needs a reason, which is recorded.
- `push` leaves past days and finished sessions on the calendar as they are.

### Known limits

- One athlete per data folder.
- Run distances in the short view (`build-horizon`) are estimated from one
  athlete's paces.
- `push` does not delete calendar events for sessions dropped from a plan.
- Fitatu is the only food log that can be imported.
- Recovery data from Open Wearables is not connected yet.

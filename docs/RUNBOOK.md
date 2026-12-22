# Runbook

How to run Trinity day to day. Every job can be done two ways:

- **Ask**: say it to the coach. This is the default. The coach runs the commands,
  reads the results, brings in the doctor or the dietician when needed, and
  answers in plain language.
- **By hand**: run the `trinity` commands yourself. Same numbers, same checks,
  no AI. You do the judging.

The two mix freely, because both work on the same files in `data/`. Start a plan
with the coach, check it by hand, or the other way round.

The guardrails are the same either way. A plan with errors is not pushed, and a
red readiness flag stops a hard session.

> Trinity is not medical advice. See [`DISCLAIMER.md`](../DISCLAIMER.md).

## Setup

### Install

The agents and their skills live in the repository, so clone it:

```bash
git clone --branch v0.1.0 https://github.com/piwni/trinity.git
cd trinity
uv sync --extra dev
```

If you only want the commands, without the agents:
`uv tool install git+https://github.com/piwni/trinity@v0.1.0`. Then drop `uv run`
from the commands below. Data goes to `data/` in the folder you run them from.

### Try it without an account

```bash
uv run trinity fetch
uv run trinity profile
uv run trinity readiness
uv run trinity context
```

This uses a made-up athlete and never touches the network.

### Go live

1. Copy `.env.example` to `.env`.
2. Fill in `INTERVALS_API_KEY` (intervals.icu, Settings, Developer Settings) and
   set `TRINITY_OFFLINE=false`.
3. Turn on workout sync to Garmin Connect in intervals.icu, so sessions reach
   your watch.
4. Clear the demo data and load your own history:
   ```bash
   uv run trinity fetch --reset --since 2025-01-01
   ```

### Talk to the coach

- **Claude Code**: `claude --agent coach`. It calls the doctor and the dietician
  itself.
- **Cursor or Grok Build**: open the repository and ask. The three agents in
  `.claude/agents/` are available as subagents, and the skills load by
  themselves. Start with "Act as the coach" if you want one voice.

The doctor and the dietician can also be asked directly.

### Look after your data

`data/` is ignored by git, so nothing private is published, and nothing is backed
up either. A local repository inside it gives you history: `git init` in `data/`,
with no remote. Back the folder up as you would any private document.

## Coach

### Build or refresh the profile

**Ask:** "Build my profile. I raced Olympic in 2:25 last June and my lab FTP is 260 W."

**By hand:**
```bash
uv run trinity fetch
uv run trinity analyze
uv run trinity readiness
uv run trinity profile
uv run trinity context
```
Races and lab values that intervals.icu does not know go into
`data/profiles/athlete.json`.

### Plan a season

**Ask:** "Plan my season: Olympic on 13 June, half on 9 August as the main race,
goal 5:15. I have 9 hours a week."

**By hand:** copy the closest spec from `examples/`, edit races, targets and
weeks, then build everything in one go:
```bash
mkdir -p data/specs
cp examples/season-2026-malbork.yaml data/specs/my-season.yaml
uv run trinity rebuild data/specs/my-season.yaml
```
`rebuild` stops at the first problem and leaves the last good plan in place. If you
want to keep a week that breaks a rule, accept that error with a reason under
`meta.waivers`. The example specs show how.

### Put the plan on the calendar

**Ask:** "Push the next four weeks to my calendar."

**By hand:**
```bash
uv run trinity push data/plans/athlete-active.json --end 2027-02-07 --dry-run
uv run trinity push data/plans/athlete-active.json --end 2027-02-07
```
Days before today and sessions marked done are left alone. Every other day in the
range gets the plan's version, including one you changed with `push-session`; use
`--start` to begin after it. Sessions dropped from the plan stay on the calendar
until you delete them there.

### Adjust to real life

**Ask:** "I have a cold, above the neck, and I travel Thursday to Saturday. Fix my week."

**By hand:** check readiness, edit the affected weeks in the spec, rebuild, push:
```bash
uv run trinity fetch
uv run trinity readiness --illness above_neck
uv run trinity rebuild data/specs/my-season.yaml
uv run trinity push data/plans/athlete-active.json --end 2027-01-10
```

### Send one session to the watch

**Ask:** "Structure today's bike as 3x12 at threshold and send it to my watch for 17:30."

**By hand:** write the session as JSON (there is an example in
[`daily-session`](../.claude/skills/daily-session/SKILL.md)), then:
```bash
uv run trinity fetch
uv run trinity readiness
uv run trinity push-session data/plans/session.json --dry-run
uv run trinity push-session data/plans/session.json --time 17:30
```
It replaces the planned session, then reads it back to check that every step and
target arrived.

### Review a session

**Ask:** "How did today's intervals go? The last one felt awful."

**By hand** (needs live intervals.icu):
```bash
uv run trinity review-session --date 2027-01-05 --sport bike
```

### Review the week

**Ask:** "Review my week."

**By hand:**
```bash
uv run trinity fetch
uv run trinity review-week --week 2027-01-04
```

### Mark sessions done and refresh the PDFs

**Ask:** "Mark everything through Sunday as done, note that I cut Thursday's run short,
and give me the new PDF."

**By hand:**
```bash
uv run trinity mark-done data/specs/my-season.yaml --through 2027-01-10 --note "2027-01-07:run:cut to 40 min, tired"
uv run trinity rebuild data/specs/my-season.yaml
```
Notes are kept in `data/plans/<plan_id>-done.yaml`. The PDFs land in
`data/reports/` and need Chrome or Chromium; `--no-pdf` skips them.

### Compare two versions of a plan

**Ask:** "Make a version with one run less per week and show me both side by side."

**By hand:**
```bash
uv run trinity build-plan data/specs/plan-a.yaml
uv run trinity build-plan data/specs/plan-b.yaml
uv run trinity compare-plans data/specs/plan-a.yaml data/specs/plan-b.yaml
```

### See only the coming weeks

**Ask:** "Give me a short view of the plan until the end of March."

**By hand:**
```bash
uv run trinity build-horizon data/specs/my-season.yaml --end 2027-03-31
```
Its run kilometres are estimated from one athlete's paces, so read them as rough.

### Check durability and aerodynamics

**Ask:** "Do I fade late in long runs?" or "What did the disc wheel give me?"

**By hand** (needs live intervals.icu):
```bash
uv run trinity durability --days 400
uv run trinity aero --races "2026-05-30:My 70.3:disc,2026-07-12:My quarter:no-aero"
```

### Check shoe mileage

**Ask:** "Which of my shoes are worn out?"

**By hand:** list your pairs once, then check them any time:
```bash
mkdir -p data/shoes
cp data/fixtures/shoes.sample.yaml data/shoes/pairs.yaml
uv run trinity shoes
```

### Write a brief for a human coach

**Ask:** "Write a two-page brief about me and this plan for a human coach, as PDF."

**By hand:** write it in markdown, then:
```bash
uv run trinity render-pdf data/reports/coach-brief.md
```

### Questions that need judgment

These have no command of their own. The coach works from the digests:

- **Ask:** "Give me a pacing plan for Sunday's race, with the forecast."
- **Ask:** "Here is how the race went. What cost me the time?"
- **Ask:** "What would 5 kg less, or 20 W more, change on this course?"
- **Ask:** "Is my swim getting better?"
- **Ask:** "Review this plan as an outside expert who disagrees with it."

**By hand:** not available. The numbers behind the answers are in
`data/context/`, `data/profiles/` and the season report.

## Dietician

### Import the food log

**Ask:** "I dropped my new Fitatu exports in the inbox. Import them and fill the gaps."

**By hand:** put the CSV files in `data/raw/fitatu/_inbox/`, then:
```bash
uv run trinity fitatu-import
uv run trinity food-gaps
```
`food-gaps` lists foods with blank nutrients. To fill them from the USDA database,
group the products that are the same food in `data/food_concepts.json`:
```json
{"concepts": {"oats": {
  "query": "oats rolled dry", "must": ["oats"], "confidence": "medium",
  "products": ["Name exactly as food-gaps prints it"]}}}
```
Then look them up and import again, so the filled values are used:
```bash
uv run trinity food-map
uv run trinity fitatu-import
```
A new food needs `FDC_API_KEY` in `.env`. Only Fitatu exports can be imported today.

### Check fueling for a training block

**Ask:** "Am I eating enough for this block?"

**By hand:**
```bash
uv run trinity fetch
uv run trinity nutrition
```
The result is in `data/context/nutrition-athlete.json`.

### Plan race fueling

**Ask:** "Plan my eating for race week and race morning. Start is at 7:00."

**By hand:** not available. The rules the dietician works from are in
[`nutrition/notes.md`](../src/trinity/knowledge/nutrition/notes.md).

### Write a note for a human dietitian

**Ask:** "Write a one-page note I can take to my dietitian, as PDF."

**By hand:**
```bash
uv run trinity render-pdf data/reports/dietitian-note.md
```
For a spoken version, save the text as plain text and run
`uv run python scripts/speak_openai.py data/reports/note.txt -o data/reports/note.mp3`.
This sends the text to OpenAI and needs `OPENAI_API_KEY`.

## Doctor

### Enter lab results

**Ask:** "Here is my blood test. Add it, and show me what you entered."

**By hand:** copy the template once, then add each result exactly as printed, with
the lab's own range:
```bash
mkdir -p data/health
cp data/fixtures/health.sample.yaml data/health/records.yaml
uv run trinity health
```
The template's values are invented. Replace all of them.

### Review health

**Ask:** "Have the doctor look at my blood test together with my eating and sleep."

**By hand:**
```bash
uv run trinity fetch
uv run trinity readiness
uv run trinity nutrition
uv run trinity health
```
The result is in `data/context/health-athlete.json`. `unknown` means it cannot be
judged, not that it is fine.

### Write a note for a physician

**Ask:** "Write a one-page note for my doctor's appointment, as PDF."

**By hand:**
```bash
uv run trinity render-pdf data/reports/physician-note.md
```

## When something goes wrong

| What you see | What to do |
| --- | --- |
| `intervals.icu answered 401` | Check `INTERVALS_API_KEY` in `.env`. A value exported in your shell wins over `.env`: run `unset INTERVALS_API_KEY` and try again. |
| Numbers that are not yours | You are on the made-up athlete. Set `TRINITY_OFFLINE=false`, then fetch with `--reset`. |
| `review-week` finds nothing planned | The active plan is not the one you train by. Run `rebuild` on the right spec. |
| `Stopped: fix these errors` | The plan breaks a guardrail. Change the week, or accept the error with a reason in the spec. |
| `BLOCKED: readiness is RED` | Take the easy day. `--override "reason"` exists, and the reason is recorded. |
| A session is missing on the watch | Check that it is in intervals.icu, then sync the watch in Garmin Connect. |
| HTML but no PDF | Install Chrome or Chromium, then run `render-pdf` on the HTML file. |

## Maintainer

### Release a version

1. Set `version` in `pyproject.toml` and `__version__` in
   `src/trinity/__init__.py`, move the changelog entries under the new number,
   and update the version in the install lines (README and this file).
2. Merge to `main` and wait for CI to pass.
3. Check the build outside the checkout:
   ```bash
   uv build
   cd "$(mktemp -d)"
   uvx --from /path/to/trinity/dist/trinity-X.Y.Z-py3-none-any.whl trinity fetch
   ```
4. Look through the diff since the last tag for keys, names and health details.
5. Tag and publish:
   ```bash
   git tag -a vX.Y.Z -m "Trinity X.Y.Z"
   git push origin vX.Y.Z
   gh release create vX.Y.Z --title "Trinity X.Y.Z" --notes-file notes.md
   ```

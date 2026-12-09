# Adaptive production planner: Kenari Electronics

An AI-assisted material supply and production planning system for a (fictional) electronics contract manufacturer. Every
day, and whenever something changes, it reads the factory briefing and the free-text inbox (WhatsApp, email, alerts in
English and Malay), re-optimises tomorrow's production and today's purchases, explains the plan in plain words, and shows
a planner what changed and what needs a human decision.

Built for SHRDC-EEP Capstone 3. The original assignment brief is in [docs/ASSIGNMENT.md](docs/ASSIGNMENT.md); the factory
simulator (`app/`), data (`history/`, `scenarios/practice*.json`) and `baseline_client.py` were provided with it.

## Demo

[![Watch the Kenari Planner demo (2:53)](docs/demo/demo_thumbnail.jpg)](docs/demo/kenari_planner_demo.mp4)

A 3-minute walkthrough with captions (1080p): signing in, approving and rejecting plan decisions, the six dashboard
pages, a live WhatsApp message in Malay that triggers a re-plan, a prompt-injection message being held for review, a
dry-run check, and the plan being committed as the next day starts. Click the image to play it, or
[download the video](docs/demo/kenari_planner_demo.mp4).

## Results

Total cost in RM (lower is better) against the provided baseline client, 25 working days per scenario:

| Scenario | Baseline | This planner | Saving | On time (baseline → planner) |
|---|---|---|---|---|
| practice1 | 60,669 | 36,993 | 39 % | 33 % → 56 % |
| practice2 | 63,310 | 27,495 | 57 % | 61 % → 86 % |
| stress_breakdowns (new) | 60,721 | 36,820 | 39 % | 27 % → 52 % |
| stress_hostile (new) | 61,873 | 37,244 | 40 % | 34 % → 57 % |
| stress_supply (new) | 74,509 | 25,793 | 65 % | 36 % → 86 % |
| **Total** | **321,082** | **164,345** | **49 %** | |

- **Fast replanning:** re-optimised plan within 2 s of any event (target); measured p95 170–340 ms, slowest 1.04 s.
- **Message understanding:** 97 % field accuracy (rules), 94 % with the AI (OpenAI `gpt-6-luna`); 5 of 5 prompt-injection
  messages caught with 0 false alarms; no hallucinated ids.
- **Zero shortage events** in every planner run (the baseline had up to 23).
- **AI cost:** about USD 0.012 per 25-day scenario (≈ RM 0.04 a month) with `gpt-6-luna`.
- **Test-day rehearsal** (practice controls off, auto clock): 25/25 days planned and committed on time.

Details: [evaluation report](docs/evaluation.md) · [cost estimate](docs/cost_estimate.md).

## How it works

```
inbox message / new day / new order ──► read briefing ──► extract facts ──► re-optimise ──► validate ──► explain ──► commit
          (live event stream)                          (rules now, AI      (deterministic   (local +     (template now,   (before the
                                                       refines in the      scheduler and    simulator    AI text in the   day ends)
                                                       background)         purchasing)      dry run)     background)
```

- **AI for language, code for decisions.** The AI turns messages into structured facts (breakdowns, part changes,
  supplier delays, quality holds, yield drops) and writes plan explanations. Scheduling, overtime, purchasing and
  expedites are decided by deterministic optimisation that mirrors the simulator's rules exactly, so plans are feasible,
  reproducible and fast.
- **Safety:** every AI answer is schema-checked and every id must exist in the master data and in the message; suspicious
  messages are held for a person; AI explanations are rejected if they contain a number or id not in the planner's facts;
  every plan is validated before submission; if the AI fails, a rule-based extractor takes over.
- **Human approval** for expedites and overtime above thresholds, held messages, and unclear facts.
- **Kenari Planner control tower** (dashboard): Overview, Production Planning (job queue + station Gantt), Material &
  Inventory, Machine Monitoring, AI Planner & Events (dry-run validation, approvals, before/after) and Reports &
  Analytics; token login with approver / viewer roles, light and dark modes.

Full design (architecture, AI-vs-code split, optimisation, uncertainty, security, load, AI harness): [docs/design.md](docs/design.md).

## Quick start

Requirements: Python 3.10+.

```
pip install -r requirements.txt
cp .env.example .env            # then fill in: OpenAI key and model, prices, dashboard logins
```

Start the simulator (port 8090 by default; set `PORT` if it is taken), then the planner with its dashboard:

```
python app/server.py
python -m planner.dashboard --url http://127.0.0.1:8090
```

Open http://127.0.0.1:8100 and sign in with a token from `DASHBOARD_TOKENS`. The planner works without AI credentials
too (rule-based extraction and template explanations).

Other entry points:

| Command | What it does |
|---|---|
| `python -m planner.service --url URL` | Live planner without the dashboard (listens to the event stream, replans, commits) |
| `python -m planner.run --url URL --scenario practice1.json` | Batch run: one plan per day, prints the final report |
| `python -m planner.benchmark --url URL` | Planner vs baseline on the practice scenarios |
| `python -m planner.evaluate --url URL` | Full evaluation, writes `docs/evaluation_results.md` |
| `python -m planner.eval_extraction [--llm]` | Message-parsing accuracy (rules, or the AI with `--llm`) |
| `python -m planner.make_scenarios` | Regenerates the three stress scenarios |
| `python -m planner.cost_estimate` | AI token and money estimate, writes `docs/cost_estimate.md` |
| `python -m planner.test_pipeline` / `test_dashboard` | Offline tests (no simulator or API key needed) |

Practice controls (`--scenario`, `--day-seconds`) need the simulator started with `ALLOW_RESET=1` (the default).

## Configuration

All settings come from environment variables or `.env` (see [.env.example](.env.example)); `.env` is git-ignored.

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY`, `LLM_MODEL` | OpenAI key and model used for message reading and explanations |
| `LLM_PRICE_IN`, `LLM_PRICE_OUT` | Model price in USD per million tokens, for cost tracking |
| `DASHBOARD_TOKENS` | Logins: `name:role:token,...` with role `approver` or `viewer` |
| `SIM_URL` | Simulator address (or pass `--url`) |
| `APPROVE_EXPEDITE_RM`, `APPROVE_OVERTIME_RM`, `APPROVE_PURCHASE_RM` | Thresholds for human approval |

## Project layout

```
app/          simulator (provided)          planner/      the planning system and dashboard
history/      60 days of history (provided) docs/         design, evaluation, cost estimate, screenshots, brief
scenarios/    practice + stress scenarios   baseline_client.py   provided baseline
```

## Where each requirement is answered

| Assignment item | Where |
|---|---|
| §4.1 Understand the changes (messages → facts, vague messages) | [design §4, §6](docs/design.md), `planner/llm.py`, `planner/facts_store.py` |
| §4.2 Forecast and replenish | [design §5](docs/design.md), `planner/replenish.py` |
| §4.3 Re-plan production | [design §5](docs/design.md), `planner/scheduler.py`, `planner/engine.py` |
| §4.4 Explain plans and changes, flag human decisions | [design §7](docs/design.md), `planner/explain.py` |
| §4.5 Replan fast, target response time | [design §12](docs/design.md), `planner/service.py` |
| §4b Planner visibility | [design §8 with screenshots](docs/design.md), `planner/dashboard.py`, `planner/static/` |
| §5 Security, load management, AI harness | [design §9–11](docs/design.md) |
| §5 Evaluation report | [docs/evaluation.md](docs/evaluation.md) |
| §5 Cost estimation | [docs/cost_estimate.md](docs/cost_estimate.md) |
| §6 Test-day run | [design §12b](docs/design.md) (rehearsal and checklist) |

## Known limitations

- Most of the remaining late penalty comes from overseas-only parts with a 15-day lead time (IC-WIFI / IC-WIFI2).
- The rule extractor was tuned on the practice messages; the AI is expected to handle new wording better, and the two
  cross-check each other.

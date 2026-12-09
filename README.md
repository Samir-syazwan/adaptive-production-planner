# Kenari Planner: adaptive production planning with LangGraph and Nuxt

An AI-assisted material supply and production planning system for a (fictional) electronics contract manufacturer,
Kenari Electronics Sdn Bhd. Every day, and whenever something changes, it reads the factory briefing and the free-text
inbox (WhatsApp, email, alerts in English and Malay), re-optimises tomorrow's production and today's purchases, explains
the plan in plain words, and shows a planner what changed and what needs a human decision.

This is the **framework edition** of the project: the planning workflow is a **LangGraph** state graph, the AI calls are
**LangChain** chains on OpenAI, the API is **FastAPI**, and the planner dashboard is a **Nuxt 4** app.

Built for SHRDC-EEP Capstone 3. The original assignment brief is in [docs/ASSIGNMENT.md](docs/ASSIGNMENT.md); the factory
simulator (`backend/app/`), data (`backend/history/`, `backend/scenarios/practice*.json`) and `backend/baseline_client.py`
were provided with it.

## Demo

[![Watch the Kenari Planner demo (2:51)](docs/demo/demo_thumbnail.jpg)](docs/demo/kenari_planner_demo.mp4)

A 3-minute walkthrough with captions (1080p): the LangGraph run paused at the approval gate, rejecting a decision (the
graph loops back to the optimiser), the six dashboard pages, the workflow card, a live WhatsApp message in Malay read by a
LangChain chain, a prompt-injection message being held, a dry-run check, and the approved plan being committed as the next
day starts. [Download the video](docs/demo/kenari_planner_demo.mp4).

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

- **Same plans as the original edition**, to the ringgit: the framework changes the wiring, not the decisions.
- **Fast replanning:** within 2 s of any event (target); live LangGraph service p95 199 ms, slowest 1.10 s.
- **Message understanding:** 97 % field accuracy (rules), 96 % with the AI through LangChain (OpenAI `gpt-6-luna`);
  3 of 3 prompt-injection messages caught with 0 false alarms; no hallucinated ids.
- **Zero shortage events** in every planner run (the baseline had up to 23).
- **Human approval through LangGraph:** the run pauses with `interrupt()`, a rejection re-optimises, approve-all commits.
- **AI cost:** about USD 0.012–0.014 per 25-day scenario with `gpt-6-luna`.
- **Live rehearsal** (auto clock, AI on): 25/25 days planned and committed on time.

Details: [evaluation report](docs/evaluation.md) · [cost estimate](docs/cost_estimate.md) · [design](docs/design.md).

## Why LangGraph

Of the frameworks considered (LangChain/LangGraph, CrewAI, Google ADK), LangGraph fits this problem best:

| Need in this project | LangGraph / LangChain feature used |
|---|---|
| A fixed, auditable pipeline (read → understand → optimise → validate → explain → approve → commit), not free-roaming agents | `StateGraph` with explicit nodes and edges; deterministic code in every decision node |
| Human approval of expensive decisions, with re-planning after a rejection | `interrupt()` at the approval gate, resumed with `Command(resume=...)`; a rejection routes back to `optimise` |
| Pause and resume a run safely | Checkpointer (`InMemorySaver`), one thread per run |
| Retries on flaky AI calls without retrying refusals or bad output | Node `RetryPolicy` on transient OpenAI errors only |
| Strict structured output from the model | LangChain LCEL chain: `ChatPromptTemplate | ChatOpenAI.bind(response_format=strict JSON schema)` |
| Works with the only key available (OpenAI) | `langchain-openai` |

CrewAI is built around role-playing agents that decide what to do next, which conflicts with "AI for language, code for
decisions" and with a 2-second replan target. Google ADK is designed around Gemini and agent tool use. The AI here only
reads messages and writes explanations; scheduling, purchasing and expedites stay deterministic optimisation that mirrors
the simulator exactly.

```
                    ┌───────────────── LangGraph replanning workflow (backend/planner/graph.py) ─────────────────┐
 event ──► read_briefing ──► understand_messages ──► optimise ──► validate ──► explain ──► approval_gate ──► END
 (SSE)          │              rules now; AI (LangChain     (deterministic)   (rules)    (template;     │  ▲
                │              graph) refines in the                                     AI later)     │  │ interrupt():
                ▼              background                         ▲                                    │  │ planner decides
            finished                                              └──────── reject / restore ──────────┘  │
                                                                                                           │
 commit: dry run, then POST /plan shortly before the day ends (auto clock) or once approved (manual clock)
```

## How it works

- **AI for language, code for decisions.** LangChain chains turn messages into structured facts (breakdowns, part
  changes, supplier delays, quality holds, yield drops) and write plan explanations. Scheduling, overtime, purchasing and
  expedites are decided by deterministic optimisation, so plans are feasible, reproducible and fast.
- **Safety:** every AI answer is schema-checked and every id must exist in the master data and in the message; suspicious
  messages are held for a person; AI explanations are rejected if they contain a number or id not in the planner's facts;
  every plan is validated before submission; if the AI fails, a rule-based extractor takes over.
- **Human approval** for expedites and overtime above thresholds, large purchases, held messages and unclear facts. With
  `--require-approval` the LangGraph run pauses at the approval gate until a planner decides.
- **Kenari Planner control tower** (Nuxt): Overview (alert briefing and decisions pop-up), Production Planning (job queue +
  station Gantt), Material & Inventory, Machine Monitoring, AI Planner & Events (LangGraph workflow status, approvals,
  dry-run validation, before/after) and Reports & Analytics; token login with approver / viewer roles, light and dark modes.

## Quick start

Requirements: Python 3.10+, Node.js 20+.

```
cd backend
pip install -r requirements.txt
cp .env.example .env            # then fill in: OpenAI key and model, prices, dashboard logins

cd ../frontend
npm install
npm run generate                # builds the dashboard into frontend/.output/public
```

Start the simulator (port 8090 by default; set `PORT` if it is taken), then the planner with its dashboard:

```
cd backend
python app/server.py
python -m planner.web --url http://127.0.0.1:8090
```

Open http://127.0.0.1:8100 and sign in with a token from `DASHBOARD_TOKENS`. The planner works without AI credentials
too (rule-based extraction and template explanations).

For dashboard development, run `npm run dev` in `frontend/` (http://localhost:3000); it proxies `/api` to the backend on
port 8100 (set `KENARI_API` to change it).

Other entry points (run in `backend/`):

| Command | What it does |
|---|---|
| `python -m planner.web --url URL [--scenario practice1.json] [--day-seconds 30] [--require-approval]` | Planner service + API + dashboard |
| `python -m planner.service --url URL` | Live planner without the dashboard (listens to the event stream, runs the graph, commits) |
| `python -m planner.run --url URL --scenario practice1.json` | Batch run: one plan per day, prints the final report |
| `python -m planner.benchmark --url URL` | Planner vs baseline on the practice scenarios |
| `python -m planner.evaluate --url URL [--llm]` | Full evaluation, writes `docs/evaluation_results.md` |
| `python -m planner.eval_extraction [--llm]` | Message-reading accuracy (rules, or the AI with `--llm`) |
| `python -m planner.make_scenarios` | Regenerates the three stress scenarios |
| `python -m planner.cost_estimate` | AI token and money estimate, writes `docs/cost_estimate.md` |
| `python -m planner.test_pipeline` / `test_dashboard` | Offline tests (no simulator or API key needed) |

Practice controls (`--scenario`, `--day-seconds`) need the simulator started with `ALLOW_RESET=1` (the default).

## Configuration

All settings come from environment variables or `backend/.env` (see [backend/.env.example](backend/.env.example)); `.env`
is git-ignored.

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY`, `LLM_MODEL` | OpenAI key and model used (through LangChain) for message reading and explanations |
| `LLM_PRICE_IN`, `LLM_PRICE_OUT` | Model price in USD per million tokens, for cost tracking |
| `DASHBOARD_TOKENS` | Logins: `name:role:token,...` with role `approver` or `viewer` |
| `SIM_URL` | Simulator address (or pass `--url`) |
| `APPROVE_EXPEDITE_RM`, `APPROVE_OVERTIME_RM`, `APPROVE_PURCHASE_RM` | Thresholds for human approval |

## Project layout

```
backend/
  app/ history/ scenarios/ baseline_client.py   provided simulator, data and baseline (+ three stress scenarios)
  Dockerfile docker-compose.yml                  provided container setup for the simulator (`docker compose up` in backend/)
  planner/
    graph.py         LangGraph replanning workflow (nodes, approval interrupt, checkpointer)
    llm.py           LangChain chains + LangGraph message-reading graph (cache, retry policy, breaker, tracing)
    explain.py       template explanation + guarded AI explanation
    service.py       event listener, graph runs, commit timing, plan versions
    web.py           FastAPI: API, SSE, security, serves the built Nuxt app
    engine.py scheduler.py replenish.py model.py validate.py   deterministic optimisation
    facts_store.py extract_rules.py extract_schema.py           message facts, rules, schema and grounding
    views.py         dashboard state document
frontend/            Nuxt 4 app (pages/, components/, composables/useKenari.ts)
docs/                design, evaluation, cost estimate, screenshots, brief
```

## Where each requirement is answered

| Assignment item | Where |
|---|---|
| §4.1 Understand the changes (messages → facts, vague messages) | [design §4, §6](docs/design.md), `backend/planner/llm.py`, `facts_store.py` |
| §4.2 Forecast and replenish | [design §5](docs/design.md), `backend/planner/replenish.py` |
| §4.3 Re-plan production | [design §5](docs/design.md), `backend/planner/graph.py`, `engine.py`, `scheduler.py` |
| §4.4 Explain plans and changes, flag human decisions | [design §7](docs/design.md), `backend/planner/explain.py`, approval gate in `graph.py` |
| §4.5 Replan fast, target response time | [design §12](docs/design.md), `backend/planner/service.py` |
| §4b Planner visibility | [design §8 with screenshots](docs/design.md), `frontend/` |
| §5 Security, load management, AI harness | [design §9–11](docs/design.md) |
| §5 Evaluation report | [docs/evaluation.md](docs/evaluation.md) |
| §5 Cost estimation | [docs/cost_estimate.md](docs/cost_estimate.md) |
| §6 Test-day run | [design §12b](docs/design.md) |

## Known limitations

- Most of the remaining late penalty comes from overseas-only parts with a 15-day lead time (IC-WIFI / IC-WIFI2).
- The rule extractor was tuned on the practice messages; the AI is expected to handle new wording better, and the two
  cross-check each other.
- The checkpointer is in memory: a restart of the planner starts a fresh graph run from the current briefing (nothing is
  lost, because every run starts by reading the simulator's state).

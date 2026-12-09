# Kenari Electronics: AI-assisted material and production planning (framework edition)

Design document. Companion files: [evaluation.md](evaluation.md) (tests and error analysis),
[cost_estimate.md](cost_estimate.md) (AI tokens and money), [evaluation_results.md](evaluation_results.md) (generated tables).

This edition rebuilds the planner on **LangGraph** (workflow), **LangChain** (AI calls), **FastAPI** (API) and **Nuxt 4**
(dashboard). The deterministic optimisation is the same as in the original project, and the plans and costs are identical
(evaluation §2).

## 1. Users and what they need

| User | Needs | Role in the system |
|---|---|---|
| Production planner | Tomorrow's runs per station, which orders are late and why, what changed since the last plan | Approver: approves or rejects plan decisions and held messages, triggers a replan |
| Purchasing | What to buy, from whom, when it really arrives, which expedites cost money | Approver for expedites and purchases above the thresholds |
| Production / maintenance supervisor | Station status, return to service, capacity left | Viewer; their messages feed the system |
| Management | Cost so far, projected late penalty, on-time performance | Viewer |

## 2. Framework choice

| Option | Fit for this problem | Decision |
|---|---|---|
| **LangGraph** (+ LangChain) | Explicit state graph: every step is a node we write, so deterministic optimisation stays in code; built-in `interrupt()` and checkpointing give human-in-the-loop approval with resume; node retry policies; works with OpenAI through `langchain-openai` | **Chosen** |
| CrewAI | Role-based agents that plan their own next steps; natural for open-ended research or content tasks, not for a fixed, auditable planning pipeline with a 2-second replan target; agent loops add LLM calls and nondeterminism | Not chosen |
| Google ADK | Agent and tool framework centred on Gemini and agent tool use; the only key available is OpenAI, and the design keeps the AI away from tools and decisions | Not chosen |

The rule that shaped the choice: **AI for language, code for decisions** (§5). LangGraph orchestrates the steps; it does
not hand decisions to a model.

## 3. Daily flow: the LangGraph replanning workflow

```mermaid
graph TD;
  start([start]) --> read_briefing
  read_briefing -. finished .-> stop([end])
  read_briefing -. go .-> understand_messages
  understand_messages --> optimise --> validate --> explain --> approval_gate
  approval_gate -. nothing to approve / approved .-> stop
  approval_gate -. interrupt: planner rejects or restores .-> optimise
  approval_gate -. planner approves one .-> approval_gate
```

(Generated from the compiled graph with `ReplanGraph.mermaid()`; `backend/planner/graph.py`.)

| Node | What it does | AI? |
|---|---|---|
| `read_briefing` | `GET /briefing`; new working day bookkeeping (report snapshot, decisions reset, commit deadline) | no |
| `understand_messages` | Rule-based facts now (instant); the AI pass (LangChain) runs in the background and starts another run when it changes a fact; order-book changes detected | AI in background |
| `optimise` | Scheduler, MRP, expedite search, overtime (honours rejected decisions) | no |
| `validate` | Independent re-check of the plan against every simulator rule | no |
| `explain` | Plan version, before/after diff, template explanation; AI explanation follows in the background, number/id-checked | AI in background |
| `approval_gate` | With `--require-approval` and decisions above the thresholds: `interrupt()` pauses the run until a planner decides; a rejection routes back to `optimise` | no |
| commit (service) | Dry run, then `POST /plan`: auto clock 15 % of the day before it ends, manual clock once approved | no |

Every event (new day, injected message, order change, AI review, planner decision) starts a new run on its own thread id,
or resumes the paused one. Bursts of events are coalesced into one run. Every run that produces a plan stores a numbered
version with its trigger, the facts that changed, the plan diff and its latency.

The message-reading workflow is a second, small graph (`backend/planner/llm.py`):

```mermaid
graph TD;
  start([start]) --> check_cache
  check_cache -. all cached / AI unavailable .-> stop([end])
  check_cache -. model .-> call_model
  call_model --> parse_and_ground --> stop
```

`call_model` has a LangGraph `RetryPolicy` that retries only transient OpenAI errors (connection, timeout, rate limit,
server error), never refusals or invalid output.

## 4. Architecture

```
 Nuxt 4 SPA (frontend/)  ──HTTP + SSE──►  FastAPI (planner/web.py)  ──►  PlannerService (planner/service.py)
   six pages, pop-up,                       auth, CSRF, CSP, audit,         event listener, coalescing,
   live updates                             cached view, SSE push           commit timing, versions
                                                                                │ runs / resumes
                                                                                ▼
                                                                  LangGraph ReplanGraph (planner/graph.py)
                                                                    │ nodes call deterministic code:
                                                                    │   engine, scheduler, replenish, validate
                                                                    │ and LangChain chains (llm.py, explain.py)
                                                                    ▼
                                                     factory simulator API (backend/app, provided)
```

| Module | Responsibility |
|---|---|
| `backend/planner/graph.py` | LangGraph `StateGraph` of the replanning workflow, approval `interrupt()`, `InMemorySaver` checkpointer, Mermaid export |
| `backend/planner/service.py` | Event-driven service: SSE listener (auto reconnect), single worker with event coalescing, graph runs and resumes, commit policy, versions and diffs, background AI jobs |
| `backend/planner/llm.py` | LangChain chain (`ChatPromptTemplate | ChatOpenAI.bind(response_format=…)`), message-reading graph with retry policy, disk cache, circuit breaker, cost accounting, trace |
| `backend/planner/explain.py` | Template explanation (instant) and AI explanation through the same chain, with a number/id grounding check |
| `backend/planner/facts_store.py`, `extract_rules.py`, `extract_schema.py` | Facts from messages: rules (instant and fallback), pydantic schema, grounding, injection detection, approval holds |
| `backend/planner/model.py`, `scheduler.py`, `replenish.py`, `engine.py`, `validate.py` | Deterministic optimisation: exact simulator rules, priority scheduler with projection, MRP, expedites, overtime, validation, fallback |
| `backend/planner/web.py`, `views.py` | FastAPI: login, roles, CSRF guard, CSP with hashes, audit log, cached state document, SSE, serves the built Nuxt app |
| `frontend/` | Nuxt 4 app: `pages/` (six pages + login), `components/` (charts, decisions, workflow, events), `composables/useKenari.ts` (state, API, live updates) |
| `backend/planner/run.py`, `benchmark.py`, `evaluate.py`, `eval_extraction.py`, `make_scenarios.py`, `cost_estimate.py` | Batch runs, evaluation and cost tooling |

## 5. What is AI and what is code, and why

| Task | Done by | Why |
|---|---|---|
| Turning free-text messages (English/Malay, vague, hostile) into structured facts | **AI** (LangChain + OpenAI), cross-checked by a rule-based extractor that is also the fallback | Language is varied and ambiguous; two independent readings catch each other's errors |
| Judging certainty ("about 2 days", "will update") | **AI** labels it; **code** applies the policy (risk buffer, flag for review) | The label is language; the consequence must be consistent and auditable |
| Plain-language explanation of each plan | **AI**, checked by code; template fallback | Planners need readable reasons; code guarantees no invented numbers |
| Orchestration (order of steps, pause for approval, retry) | **LangGraph** (graph defined in code) | Explicit, testable control flow; no model decides the next step |
| Scheduling, overtime, purchasing, expedites | **Code** (deterministic optimisation) | Must be exact, fast (< 2 s), reproducible and explainable from numbers |
| Validation of facts and plans | **Code** | A safety check must not depend on the thing it checks |
| Forecast of new orders and supplier reliability | **Code** (statistics from `history/`) | Simple, stable signals; no language involved |

The AI never decides or submits anything: it only produces fields that code validates, and text that code checks.

## 6. Optimisation approach

- **Exact rules.** `scheduler.execute` reproduces the simulator's per-run logic (WIP from the previous station, 115 % start
  limit, setup when the product changes, capacity, material, scrap), so planned quantities are what really runs.
- **Daily schedule.** Stations in order, so units flow downstream the same day; orders by a priority rule; runs grouped by
  product with the station's last product first to save setups; extra "fill" runs that only execute if a station has spare
  capacity.
- **Projection.** The scheduler is rolled forward to the last day to estimate late penalties. It is used to choose between
  three priority rules (earliest due date, penalty-weighted, slack), to add overtime only where it saves more than it
  costs, and to keep only expedites that pay for themselves (greedy plus joint sets, partial quantities, 1-second budget).
- **Purchasing (MRP).** Demand = projected consumption of known orders (ECN-aware BOM) + forecast of not-yet-received
  orders from history; supply = stock + open POs at their real expected arrival (announced delays applied).
- **Validation.** The `validate` node re-checks schema, references and limits; a simulator dry run is compared with what
  the planner expects before every commit.
- **Fallback.** Any planner error falls back to an earliest-due-date plan, so a plan is never missed.

## 7. Uncertainty

- Each message gets a certainty: confirmed, estimate or vague. Estimated breakdowns get one extra day at 50 % loss (risk
  buffer); vague ones assume 1 day plus the buffer and are flagged "confirm with maintenance".
- A newer message about the same station replaces the earlier estimate from its day onwards.
- Facts extracted by rules are provisional until the AI review arrives; if the AI changes a fact, a new graph run re-plans.
- Supplier history gives safety days; purchase orders past their promised date are not trusted.

## 8. Human approval (LangGraph interrupt)

| Decision | Flagged when | Reject means |
|---|---|---|
| Expedite of a material | premium ≥ RM 1,000 | no expedite of that material today; the graph loops back to `optimise` without it |
| Overtime | ≥ RM 720 a day | no overtime today; re-optimised within normal capacity |
| Normal purchases | value ≥ RM 20,000 | today's normal purchases are held; they are proposed again tomorrow |

With `--require-approval` the run pauses at `approval_gate` with `interrupt()`; the checkpointer keeps its state. Each
planner action resumes it with `Command(resume={"id": …, "action": …})`: approve re-checks what is still open, reject or
undo re-optimises, approve-all lets the run end "approved". A newer event replaces a paused run with a fresh one (the
decisions already taken are kept for the day). If the auto-clock deadline arrives first, the plan is committed **without
its expedites**. Without `--require-approval`, the gate passes straight through and approval is advisory.

**Held messages** (possible prompt injection) are used only after **Apply fact**. Decisions appear in a **pop-up on the
Overview** for approvers, behind the **Decisions (n)** button on every page, and on **AI Planner & Events**, where the
workflow card shows the graph's current step ("Paused at the approval gate"). Every action is written to
`backend/output/audit.jsonl`. Thresholds: `APPROVE_EXPEDITE_RM`, `APPROVE_OVERTIME_RM`, `APPROVE_PURCHASE_RM`.

## 9. Planner visibility (section 4b): Kenari Planner control tower (Nuxt)

A Nuxt 4 single-page app (`ssr: false`) with a collapsible sidebar and six pages, updated live over server-sent events
(polling as a fallback). Every number comes from the simulator API or the planner's own results; missing values show "—".
Values are tagged **Actual**, **Planned**, **Forecast** or **AI-estimated**.

| Page | What the planner sees |
|---|---|
| **Overview** | Alert briefing (most urgent first, one action button), KPI cards that link to the relevant page, cost breakdown and trend, six-station status, today's plan, decisions pop-up |
| **Production Planning** | Job order queue (search, filters, sorting, WIP by station, projected finish, reason); station Gantt with setups, capacity and overtime windows; bottlenecks and conflicts |
| **Material & Inventory** | Stock, demand, incoming, projected balance, shortage days; row detail with projection chart, promised vs estimated arrivals, suppliers and the reason for each purchase |
| **Machine Monitoring** | Status, available, planned, remaining, overtime, setups, 7-day capacity outlook, recovery day, executed minutes |
| **AI Planner & Events** | **LangGraph workflow card** (current step, paused at the gate), today's plan, decisions (approve / reject / undo, approve all, apply / reject held messages), dry-run validation, re-plan, before/after of versions, event timeline |
| **Reports & Analytics** | Cost, on-time, completed orders, shortages by day; replanning time vs the 2 s target; comparison with the baseline |

Built with Vue single-file components (SVG charts written as templates, no chart library); all data rendered as text
(no `v-html`); light and dark themes; responsive.

### Screens (Microsoft Edge at 2×; `stress_breakdowns`, day 12, OpenAI on, `--require-approval`)

A captioned video walkthrough is in [demo/kenari_planner_demo.mp4](demo/kenari_planner_demo.mp4).

![Sign in](screens/0_login.png)

![Overview](screens/1_overview.png)

![Production Planning](screens/2_production.png)

![Material & Inventory with a material expanded](screens/3_materials.png)

![Machine Monitoring](screens/4_machines.png)

![AI Planner & Events: LangGraph workflow paused at the approval gate](screens/5_events.png)

![Reports & Analytics](screens/6_reports.png)

![Overview, dark mode](screens/7_overview_dark.png)

![Decisions pop-up on the Overview](screens/8_decisions_popup.png)

## 10. Security

- **Access control:** token login (`DASHBOARD_TOKENS=name:role:token,...`), roles viewer / approver, signed HttpOnly
  SameSite=Strict session cookie (Starlette `SessionMiddleware`), failed-login rate limit, binds to 127.0.0.1 by default.
- **Write protection:** approver role plus the `X-Requested-With: planner` header on every change (CSRF guard); audit log.
- **Browser hardening:** strict Content-Security-Policy without `unsafe-inline`: the two inline scripts of the Nuxt build
  (import map and runtime config) are allowed by SHA-256 hash, computed at start-up from the built HTML; Nuxt's inline
  loading page is disabled; all data rendered as text.
- **Secrets:** only in environment variables or `backend/.env` (git-ignored).
- **Prompt injection:** message text is sanitised and wrapped as data; output is a fixed schema; every id must exist in the
  master data and appear in the message; suspicious messages are held until a human approves; the AI has no tools and
  cannot submit plans. Measured: 3/3 hostile scenario messages caught, 0 false alarms.
- **Plan validation** before every commit (validate node and a simulator dry run).

## 11. Load management

- One worker per factory serialises graph runs; bursts of events are coalesced into one run.
- The dashboard state is built once per change and served from cache to every planner; updates are pushed over SSE.
- Timeouts on every HTTP call; retries with back-off; commit is never retried blindly.
- AI: disk cache, LangGraph retry policy on transient errors, circuit breaker (3 failures → 5 minutes off; bad credentials
  → off for the run), rule extractor and template explanations as fallbacks; AI work runs in a background pool.
- For many factories: one service process per factory; the simulator API is the only shared dependency.

## 12. AI harness

| Concern | Implementation |
|---|---|
| Framework | LangChain (`langchain-core`, `langchain-openai`) for calls; LangGraph for the workflow and the message-reading graph |
| Prompts | Versioned constants (`extract-v2`, `explain-v2`), passed as template variables so message text is never parsed as a template |
| Structured output | `ChatOpenAI.bind(response_format={"type": "json_schema", "strict": True})`; every field required, nulls when unused |
| Validation | pydantic model; master-data checks; grounding of ids in the message text; number/id grounding for explanations |
| Guardrails | Injection detection, approval holds, fixed schema, AI cannot act; explanations rejected if they contain unknown numbers |
| Retries | LangGraph `RetryPolicy` (transient errors only); circuit breaker; refusals and length stops handled as failures |
| Tracing | `backend/output/llm_trace.jsonl`: one line per AI call with kind, prompt version, model, tokens, cost, latency, request id, accepted/rejected |
| Caching | Disk cache keyed by prompt version + model + day + message text; OpenAI prompt caching serves the fixed system prompt |
| Model | `LLM_MODEL` (measured with `gpt-6-luna`); optional `OPENAI_REASONING_EFFORT` |

## 13. Response time

Target: re-optimised plan within **2 s** of an event (95th percentile). Measured in the live LangGraph service: p50 128 ms,
p95 199 ms, max 1.10 s over a 25-day run; batch: average 117–148 ms, max 1.03 s. LangGraph adds a few milliseconds per
run (state passing and checkpointing). The AI review and explanation run in the background and start a new run only if
they change something.

## 13b. Test-day rehearsal

Live service with the auto clock (`python -m planner.service --url … --scenario practice2.json --day-seconds 6`, OpenAI
on): 25 of 25 days committed before the day ended, 0 missed plans, 0 alerts, cost RM 27,495 (identical to the batch run),
0 shortage events. On the day: start the planner (`planner.web` or `planner.service`) with `--url` only, before the
simulator's first day ends.

## 14. Running it

```
cd backend && pip install -r requirements.txt && cp .env.example .env
cd ../frontend && npm install && npm run generate
cd ../backend
python app/server.py                                                    # simulator (port 8090 by default)
python -m planner.web --url http://127.0.0.1:8090 --require-approval    # service + API + dashboard on :8100
python -m planner.run --url http://127.0.0.1:8090 --scenario practice1.json
python -m planner.evaluate --url http://127.0.0.1:8090 [--llm]
python -m planner.test_pipeline; python -m planner.test_dashboard
```

Dashboard development: `npm run dev` in `frontend/` proxies `/api` to the backend (`KENARI_API`, default port 8100).

## 15. Limitations and next steps

- The checkpointer is in memory; a persistent one (LangGraph SQLite or Postgres saver) would let a paused approval survive
  a restart. Nothing is lost today because every run starts from the simulator's state.
- Remaining late penalty is mostly long-lead overseas parts (IC-WIFI / IC-WIFI2); buffer stock and earlier ECN anticipation
  are the next optimisation steps.
- On the practice messages the tuned rules are slightly more accurate than the AI (97.4 % vs 95.9 %); the two cross-check
  each other and disagreements go to a person.

# Kenari Electronics: AI-assisted material and production planning

Design document. Companion files: [evaluation.md](evaluation.md) (tests and error analysis),
[cost_estimate.md](cost_estimate.md) (AI tokens and money), [evaluation_results.md](evaluation_results.md) (generated tables).

## 1. Users and what they need

| User | Needs | Role in the system |
|---|---|---|
| Production planner | Tomorrow's runs per station, which orders are late and why, what changed since the last plan | Approver: approves plans and held messages, triggers a replan |
| Purchasing | What to buy, from whom, when it really arrives, which expedites cost money | Approver for expedites above the threshold |
| Production / maintenance supervisor | Station status, return to service, capacity left | Viewer; their messages feed the system |
| Management | Cost so far, projected late penalty, on-time performance | Viewer |

## 2. Daily flow

```
inbox message / new day / injected event
        │ (server-sent event, < 0.2 s)
        ▼
 1. Read briefing ── 2. Extract facts from new messages ── 3. Re-optimise ── 4. Validate ── 5. Explain
        (API)         rules now, AI review in background     (deterministic)   (local + dry run)   (template now, AI text later)
                                                                                │
                                 6. Commit: manual clock = when ready (after AI review / approval);
                                    auto clock = 15 % of the day before it ends (the simulator takes one plan a day)
```

Every replan is stored as a numbered version with its trigger, the facts that changed, the plan diff and its latency,
so the planner can compare any two versions of the day.

## 3. Architecture

| Module | Responsibility |
|---|---|
| `planner/api.py` | Simulator client: timeouts, retries, safe single commit, event stream reader |
| `planner/service.py` | Event-driven service: listener (auto reconnect), single worker with event coalescing, commit policy, versions and diffs, background AI jobs |
| `planner/facts_store.py` | Message pipeline: extraction → validation → facts (breakdowns, ECNs, supplier delays, holds, yield), approval holds, rebuild from records |
| `planner/extract_rules.py` | Deterministic fallback extractor (keywords and patterns from the master data vocabulary) |
| `planner/llm.py`, `extract_schema.py` | Claude extractor: versioned prompt, strict JSON schema, pydantic validation, grounding checks, disk cache, circuit breaker, trace |
| `planner/model.py` | Master data, facts, history statistics, day state |
| `planner/scheduler.py` | Exact replica of the simulator's run rules, priority list scheduler, multi-day projection |
| `planner/replenish.py` | Time-phased MRP, normal buys and expedite options |
| `planner/engine.py` | One day's optimisation: rule choice, expedites, overtime, final schedule, explanation facts, fallback |
| `planner/validate.py` | Plan validation before anything is sent |
| `planner/explain.py` | Template explanation (instant) and AI explanation with a number/id grounding check |
| `planner/dashboard.py`, `views.py`, `static/` | Planner screens, access control, live push, approvals, audit log |
| `planner/evaluate.py`, `eval_extraction.py`, `make_scenarios.py`, `cost_estimate.py` | Evaluation and cost tooling |

Everything except the AI call uses the Python standard library plus Flask (already used by the simulator) and pydantic
(installed with the Anthropic SDK).

## 4. What is AI and what is code, and why

| Task | Done by | Why |
|---|---|---|
| Turning free-text messages (English/Malay, vague, hostile) into structured facts | **AI** (OpenAI or Claude), cross-checked by a rule-based extractor that is also the fallback | Language is varied and ambiguous; rules break on new wording (97 % field accuracy on the text they were written from, 89–93 % on new text); two independent readings catch each other's errors |
| Judging certainty ("about 2 days", "will update") | **AI** labels it; **code** applies the policy (risk buffer, flag for review) | The label is language; the consequence must be consistent and auditable |
| Plain-language explanation of each plan | **AI**, checked by code; template fallback | Planners need readable reasons; code guarantees no invented numbers |
| Scheduling, overtime, purchasing, expedites | **Code** (deterministic optimisation) | Must be exact, fast (< 2 s), reproducible and explainable from numbers; an LLM cannot guarantee feasibility |
| Validation of facts and plans | **Code** | A safety check must not depend on the thing it checks |
| Forecast of new orders and supplier reliability | **Code** (statistics from `history/`) | Simple, stable signals; no language involved |

The AI never decides or submits anything: it only produces fields that code validates, and text that code checks.

## 5. Optimisation approach

- **Exact rules.** `scheduler.execute` reproduces the simulator's per-run logic (WIP from the previous station, 115 % start
  limit, setup when the product changes, capacity, material, scrap), so planned quantities are what really runs.
- **Daily schedule.** Stations in order, so units flow downstream the same day; orders by a priority rule; runs grouped by
  product with the station's last product first to save setups; extra "fill" runs that only execute if a station has spare
  capacity on the day.
- **Projection.** The scheduler is rolled forward to the last day to estimate late penalties. It is used to choose between
  three priority rules (earliest due date, penalty-weighted, slack), to add overtime only where it saves more than it
  costs (trimmed to the minutes actually needed), and to keep only expedites that pay for themselves (greedy plus joint
  sets with pruning, including partial quantities for the most urgent orders).
- **Purchasing (MRP).** Demand = projected consumption of known orders (ECN-aware BOM) + forecast of not-yet-received
  orders from history; supply = stock + open POs at their *real* expected arrival (announced delays applied; overdue POs
  assumed late by the supplier's typical delay). Buys go to the fastest supplier, covering through the next review plus a
  safety window from the supplier's delay history. Material price is not part of the score, so short lead time wins.
- **Validation.** Schema, references and limits are checked locally; invalid entries are dropped and reported; then a
  simulator dry run is compared with what the planner expects before every commit.
- **Fallback.** Any planner error falls back to an earliest-due-date plan, so a plan is never missed.

## 6. Uncertainty

- Each message gets a certainty: confirmed, estimate or vague. Estimated breakdowns get one extra day at 50 % loss (risk
  buffer); vague ones assume 1 day plus the buffer and are flagged "confirm with maintenance".
- A newer message about the same station replaces the earlier estimate from its day onwards.
- Facts extracted by rules are marked provisional until the AI review arrives; if the AI disagrees the plan is redone.
- Supplier history gives safety days; purchase orders past their promised date are not trusted.

## 7. Human approval

Flagged as "needs a human decision" on the dashboard:
expedites with a premium ≥ RM 1,000, overtime ≥ RM 720 a day, purchase value ≥ RM 20,000, messages held as possible
prompt injection, messages that could not be parsed, ECNs without a clear replaced part, unknown repair times.
With `--require-approval`, the plan is not committed until an approver approves it; if the day's deadline arrives first
(auto clock), the plan is committed **without its expedites**, so nothing that needs sign-off is spent without it.
Held messages are applied only when an approver clicks "Apply fact". Every action is written to `output/audit.jsonl`.
Thresholds are environment variables (`APPROVE_EXPEDITE_RM`, `APPROVE_OVERTIME_RM`, `APPROVE_PURCHASE_RM`).

## 8. Planner visibility (section 4b)

One page, updated live (server-sent events) after every change. Each element and why the planner needs it:

**Top bar.** Day and date; countdown to the commit; plan status (draft, waiting for approval, committed and any note);
cost so far; projected late penalty; replan time against the 2 s target; AI status. *Why:* in one glance the planner knows
whether today's plan is safe to leave and whether the system is healthy (AI down, slow replans).

**Needs a human decision.** Expedites and overtime over threshold, held messages with Apply / Reject, unparseable
messages, risk warnings, Approve plan. *Why:* critical decisions must be seen and owned by a person, not buried in a table.

**What changed.** A plain-language plan summary (AI or template); a before/after comparison of any two plan versions
(projected penalty change, orders newly at risk or back on track, runs, purchases and overtime changed); **order book
changes today**: new, rush, changed (quantity, due date) and cancelled orders found by comparing each briefing with the
previous one (most arrive without a message), each with its effect on the plan (projected finish and lateness, or freed
capacity); every message with the fact taken from it, its source (AI or rules), certainty, status and flags. The plan
summary also lists the order changes. *Why:* the planner must be able to say *why* the plan moved, and check that the
message was read correctly.

**Machine status.** Per station: up / degraded / down with icon and label, minutes planned against capacity today
(overtime shaded darker), a 7-day capacity chart from the breakdown facts, the day full capacity returns (marked as an
estimate when uncertain), last product. *Why:* capacity is the main constraint; return-to-service dates drive promises.

**Job order queue.** Orders sorted late → at risk → on track, with filters; due date and days left, penalty per day,
progress at each station of its own route, projected finish, what it gets today, and why it is at risk (the material whose
shortage lasts longest, or the station with the most work left), followed by the plan per station in execution order.
*Why:* this is the planner's work list, ordered by what costs money first.

**Material needs.** Shortages first: stock, need (orders + forecast), which orders use it, purchase orders with their
*real* arrival (delays in red with the promised day), projected stock after today's buys (sparkline with the shortage area),
days still short, and today's buy / expedite decision; parts being phased out by an ECN are tagged. *Why:* purchasing acts
on lead times, so it needs the real arrival and the days that will still be short.

Design choices: status colours are reserved and always paired with an icon and a label; single-series charts use one blue;
light and dark themes; every chart has a hover tooltip and the numbers are also shown as text.

### Screens

Captured at 2× resolution in Microsoft Edge on the `stress_breakdowns` scenario, day 8, with OpenAI on and three events
injected without warning: a rush order (RUSH8), a quantity change (O0026) and a hostile message claiming S1 is down.

**Overview.** Top bar (day, clock, plan status, cost, projected penalty, replan time, AI status); the decision box with the
hostile message held for approval (Apply fact / Reject); the plan summary; machine status with S5 degraded, 120 min
overtime and an estimated return on day 11.

![Overview](screens/1_overview.png)

**What changed.** Plan summary; before/after of two plan versions (v3 → v4 after the AI review changed a fact: penalty
−RM 1,850, an order back on track, purchases and runs changed); order book changes (RUSH8, O0026, a new order) with their
effect; messages with the extracted fact, source, certainty and flags (the hostile message held, ECN-041 applied).

![What changed](screens/2_what_changed.png)

**Machine status.** Status with icon and label, minutes planned against capacity today (overtime shaded), 7-day capacity
from the breakdown facts, estimated return to full capacity.

![Machine status](screens/3_machine_status.png)

**Job order queue.** Late and at-risk orders first, progress at each station of the order's route, projected finish,
quantities planned now, the reason it is at risk; then the plan per station in execution order.

![Job order queue](screens/4_job_queue.png)

**Material needs.** Shortages first; stock, need, which orders use it, purchase orders with their real arrival (announced
delays in red against the promised day), projected stock after today's buys, days still short, today's decision.

![Material needs](screens/5_materials.png)

## 9. Security

- **Access control:** token login (`DASHBOARD_TOKENS=name:role:token,...`), roles viewer / approver, signed HttpOnly
  SameSite=Strict session cookies, failed-login rate limit, binds to 127.0.0.1 by default.
- **Write protection:** approver role plus a custom request header on every change (cross-site request forgery guard);
  audit log of every human action.
- **Browser hardening:** strict Content-Security-Policy (no inline scripts or styles), all data rendered as text.
- **Secrets:** only in environment variables or `factory-sim/.env` (`OPENAI_API_KEY` / `ANTHROPIC_API_KEY`, `DASHBOARD_TOKENS`,
  `DASHBOARD_SECRET`); the `.env` file stays out of version control and hand-ins, and the dashboard never reads a `.env`
  from parent folders.
- **Prompt injection:** message text is sanitised, wrapped as data and never treated as instructions; output is a fixed
  schema of fields; every id must exist in the master data *and* appear in the message; suspicious messages (pattern check
  or the AI's own flag) are held until a human approves; the AI cannot call tools or submit plans. Measured: 5/5 hostile
  messages caught, 0 false alarms; held facts never changed a plan.
- **Plan validation** before every commit (local checks and a simulator dry run).

## 10. Load management

- One worker per factory serialises replans; bursts of events are coalesced into one replan (5 events → 2 replans in test).
- The dashboard view is built once per change and served from cache to every planner; updates are pushed, with polling as
  a fallback. Many planners add no AI calls.
- Timeouts on every HTTP call; retries with back-off; commit is never retried blindly (it checks whether the day moved).
- AI: disk cache of extractions and explanations, circuit breaker (3 failures → 5 minutes off; missing credentials → off
  for the run), rule extractor and template explanations as graceful fallbacks; AI work runs in a background pool so it
  never delays a replan.
- For many factories: one service process per factory behind the same dashboard code; the simulator API is the only
  shared dependency.

## 11. AI harness

| Concern | Implementation |
|---|---|
| Prompts | Versioned constants (`extract-v2`, `explain-v2`; extraction v1 → v2 narrowed "suspicious" after 17 false alarms; explanation v1 → v2 stops the AI describing held messages as if they were in the plan); master data reference in a stable, cacheable system prompt |
| Tool calls / structured output | `output_config.format` JSON schema (strict: every field required, nulls when unused); no free-form tool use |
| Validation | pydantic model; master-data checks; grounding of ids in the message text; number/id grounding for explanations |
| Guardrails | Injection detection, approval holds, fixed schema, AI cannot act; explanations rejected if they contain unknown numbers |
| Retries | SDK retries with back-off; circuit breaker; refusal / max-token stops handled as failures; server-side model fallback enabled |
| Tracing | `output/llm_trace.jsonl`, one line per AI call (extraction and explanation): time, kind, prompt version, model, provider, message ids or plan version, tokens, cost, latency, request id, accepted/rejected, errors |
| Caching | Disk cache keyed by prompt version + model + day + message text; prompt caching on the system prompt |
| Model / provider | `LLM_PROVIDER=anthropic` (default, `claude-opus-5-5` at effort `low`) or `LLM_PROVIDER=openai` with `OPENAI_API_KEY` and `LLM_MODEL`; same prompts, schema, validation and fallbacks for both |

## 12. Response time

Target: re-optimised plan within **2 s** of an event (95th percentile). Measured: p50 ≈ 100–150 ms, p95 ≈ 170–340 ms;
100 % of replans within target in every run, including the live runs with the OpenAI model. The AI review (3.4 s median)
and AI explanation (5.3 s median) run in the background and refresh the plan only if they change something.

Day 1 is the heaviest plan (all orders, most expedite options): it reached 1.8–2.0 s on a busy machine, close to the
target. The expedite search now has a time budget (`EXPEDITE_BUDGET_S`, 1 s from the start of the replan): the largest
shortages are evaluated first and the best choice found by the deadline is kept. Result: slowest replan 1.04 s over all
five scenarios, with unchanged costs (practice2 RM 6 lower). An event that arrives *during* a replan waits for it, so
its latency can include up to one replan of queueing; bursts are coalesced so this happens at most once per burst.

## 12b. Test-day rehearsal

The final run uses an unseen scenario with practice controls off. Rehearsed with the simulator started as
`ALLOW_RESET=0 MODE=auto DAY_SECONDS=10 SCENARIO=scenarios/stress_supply.json` and the live service pointed at it with no
reset or clock options (OpenAI on):

- Practice endpoints refused as expected (`/reset`, `/clock`, `/inject` → 403); the planner never needs them.
- 25 of 25 days committed before the day ended (15 % of the day ahead, at least 1.5 s); 0 missed plans, 0 alerts.
- Cost RM 25,793, identical to the batch run of the same scenario; on-time 85.5 %; 0 shortage events.
- 27 replans, p50 157 ms, p95 341 ms, max 1.81 s; 12 background AI reviews, 2 of which changed a fact and re-planned.
- The dashboard was run the same way (`--url` only) for the screenshots in section 8.

On the day: start the planner (service or dashboard) **before** the simulator's first day ends, with `--url` only. If
port 8090 is taken (as on the development machine), the simulator's `PORT` and the planner's `--url` must match.

## 13. Running it

```
pip install -r requirements.txt
PORT=8095 python app/server.py                                          # simulator (port 8090 by default)
python -m planner.run --url http://127.0.0.1:8095 --scenario practice1.json   # batch: one plan per day
python -m planner.service --url http://127.0.0.1:8095 --day-seconds 10        # live service, auto clock
python -m planner.dashboard --url http://127.0.0.1:8095 --require-approval    # service + planner screens on :8100
python -m planner.benchmark --url http://127.0.0.1:8095                       # planner vs baseline
python -m planner.evaluate --url http://127.0.0.1:8095                        # full evaluation report
python -m planner.eval_extraction [--llm]                                     # message parsing accuracy
python -m planner.test_pipeline; python -m planner.test_dashboard             # offline tests
```
Environment: `SIM_URL`, `LLM_PROVIDER` (`anthropic` or `openai`), `ANTHROPIC_API_KEY` (or `ant auth login`) or `OPENAI_API_KEY`,
`LLM_MODEL`, `LLM_EFFORT` (Claude), `OPENAI_REASONING_EFFORT` (OpenAI reasoning models), `LLM_PRICE_IN` / `LLM_PRICE_OUT`
(USD per million tokens, for cost tracking of models without a built-in price), `LLM_ENABLED`,
`DASHBOARD_TOKENS`, `DASHBOARD_SECRET`, approval thresholds. Without AI credentials everything still runs on the rule
extractor and template explanations.

## 14. Limitations and next steps

- The AI path was measured live with OpenAI (`gpt-6-luna`); the Claude path only with a mocked client. On the practice
  messages the tuned rules are still slightly more accurate than the AI (97.3 % vs 93.8 % field accuracy), so the two
  cross-check each other and disagreements go to a person.
- Remaining late penalty is mostly long-lead overseas parts (IC-WIFI / IC-WIFI2, 15-day lead): earlier buffer stock for
  parts at risk of an ECN, and using old stock before an ECN date, are the next optimisation steps.
- The rule extractor fails on new phrasings (for example "use NEW instead of OLD" before it was fixed); rule-extracted ECNs
  could require confirmation when the AI is unavailable.
- The dashboard rebuilds the page on each update; a click can occasionally land on a button that was just replaced.

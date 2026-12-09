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
| `planner/llm.py`, `extract_schema.py` | OpenAI extractor: versioned prompt, strict JSON schema, pydantic validation, grounding checks, disk cache, circuit breaker, trace |
| `planner/model.py` | Master data, facts, history statistics, day state |
| `planner/scheduler.py` | Exact replica of the simulator's run rules, priority list scheduler, multi-day projection |
| `planner/replenish.py` | Time-phased MRP, normal buys and expedite options |
| `planner/engine.py` | One day's optimisation: rule choice, expedites, overtime, final schedule, explanation facts, fallback |
| `planner/validate.py` | Plan validation before anything is sent |
| `planner/explain.py` | Template explanation (instant) and AI explanation with a number/id grounding check |
| `planner/dashboard.py`, `views.py`, `static/` (`js/app.js`, `core.js`, `charts.js`, `pages.js`) | Kenari Planner control tower: six pages, access control, live push, approvals, dry-run validation, daily history, audit log |
| `planner/evaluate.py`, `eval_extraction.py`, `make_scenarios.py`, `cost_estimate.py` | Evaluation and cost tooling |

Everything except the AI call uses the Python standard library plus Flask (already used by the simulator) and pydantic
(installed with the OpenAI SDK).

## 4. What is AI and what is code, and why

| Task | Done by | Why |
|---|---|---|
| Turning free-text messages (English/Malay, vague, hostile) into structured facts | **AI** (OpenAI), cross-checked by a rule-based extractor that is also the fallback | Language is varied and ambiguous; rules break on new wording (97 % field accuracy on the text they were written from, 89–93 % on new text); two independent readings catch each other's errors |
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

**Decisions an approver can approve or reject** (each with its cost and what rejecting it does):

| Decision | Flagged when | Reject means |
|---|---|---|
| Expedite of a material | premium ≥ RM 1,000 | no expedite of that material today; the plan is re-optimised without it |
| Overtime | ≥ RM 720 a day | no overtime today; the plan is re-optimised within normal capacity |
| Normal purchases | value ≥ RM 20,000 | today's normal purchases are held; they are proposed again tomorrow |

Rejecting re-plans immediately (the rejected option is excluded from the optimisation); **Undo** puts it back. Approvals and
rejections apply to the current working day. **Approve all** approves every open decision. A committed plan cannot be
changed. **Held messages** (possible prompt injection) are used only after **Apply fact**; **Reject** discards them. Other
review notes (unparseable messages, ECNs without a clear replaced part, unknown repair times, AI / rules disagreements) are
shown as items to check.

Where decisions appear: a **pop-up on the Overview** opens for approvers when new decisions arrive (Approve / Reject,
Approve all, Review details, Later; it reappears only for new decisions and stays open after the last one so a rejection can
still be undone), a **Decisions (n)** button in the top bar reopens it from any page, and the full list is on **AI Planner &
Events**.

With `--require-approval`, the plan is not committed until every decision is approved or rejected; if the day's deadline
arrives first (auto clock), the plan is committed **without its expedites**, so nothing that needs sign-off is spent
without it. Without it, approval is advisory and plans commit automatically. Every action (approve, reject, undo, apply
fact, dry run, login) is written to `output/audit.jsonl` with the user and day. Thresholds are environment variables
(`APPROVE_EXPEDITE_RM`, `APPROVE_OVERTIME_RM`, `APPROVE_PURCHASE_RM`).

## 8. Planner visibility (section 4b): Kenari Planner control tower

**Kenari Planner · Intelligent Manufacturing Control Tower** (Kenari Electronics Sdn Bhd; "Track orders, spot shortages and review
today’s production plan."), in a plum, lavender and violet theme. A web application with a collapsible sidebar and six pages, updated live over server-sent events
(polling as a fallback). Every number comes from the simulator API or the planner's own results; nothing is invented, and
missing values show "—". Values are tagged by kind: **Actual** (reported by the simulator), **Planned** (today's plan),
**Forecast** (planner projection) and **AI-estimated** (facts read from messages).

| Page | What the planner sees | Why it matters |
|---|---|---|
| **Overview** | Alert briefing at the top (the most urgent alert first, with one action button, and the other alerts listed with links); KPI cards (total cost, on-time delivery, completed and open orders, shortage risks) that drill into the relevant page; cost breakdown and trend; six-station status; today’s plan summary; decisions pop-up for approvers | One glance tells whether the day is on track and where to act first |
| **Production Planning** | Job order queue with search, filters and sorting (risk, due day, penalty, remaining units), WIP along each product's own route, projected finish and the reason it is late; Gantt timeline of today's runs and setups per station with capacity and overtime windows; bottlenecks, incomplete orders and dry-run conflicts | Shows what runs where today, which orders slip and why |
| **Material & Inventory** | Stock, demand (orders + forecast), incoming, projected balance and shortage days; click a row for the projection chart, promised vs estimated arrivals (supplier delays from messages), supplier options (lead time, MOQ, multiple, unit price), affected orders and the reason and estimated cost of each purchase | Purchasing acts on lead times and real arrivals, and needs the reason behind each buy |
| **Machine Monitoring** | Each station's status, available (estimated when degraded), planned, remaining, overtime, setups, nominal capacity, 7-day capacity from messages, recovery date, and executed minutes from the simulator when reported (manual clock) | Capacity is the main constraint; estimated and actual values are kept apart |
| **AI Planner & Events** | Today's plan summary, decisions needing review (approve / reject / undo each decision, approve all, apply / reject held messages), on-demand **dry-run validation** against the simulator, before/after comparison of plan versions; event timeline by day and category (breakdown, supplier delay, ECN, quality hold, yield drop, new / rush / changed / cancelled orders) with what happened, what is affected, what changed and the recommended action; unconfirmed estimates, pending AI review and possible manipulation are labelled | The planner can explain every change and keeps control of critical decisions |
| **Reports & Analytics** | Cost breakdown, total cost, on-time delivery, completed orders and shortage events by day (history kept by the planner), replanning time per replan against the 2 s target, comparison with the baseline client from the last offline evaluation | Shows performance over time and against the baseline |

States and design rules: loading skeletons, empty states, error, stale-data and disconnected banners; plain business
language with units (RM, minutes, units, working days); status colours reserved (green healthy, amber warning, red
critical, grey unavailable) and always paired with a label; one violet for single-series charts and a fixed categorical order
for cost categories; light and dark themes (toggle, remembered); responsive down to phone width; all message text is
rendered as plain text (untrusted data); a committed auto-mode plan is never resubmitted.

### Screens (HD, Microsoft Edge at 2×; `stress_breakdowns`, day 9, OpenAI on)

A captioned video walkthrough is in [demo/kenari_planner_demo.mp4](demo/kenari_planner_demo.mp4).

![Sign in](screens/0_login.png)

![Overview](screens/1_overview.png)

![Production Planning](screens/2_production.png)

![Material & Inventory with a material expanded](screens/3_materials.png)

![Machine Monitoring](screens/4_machines.png)

![AI Planner & Events with dry-run validation](screens/5_events.png)

![Reports & Analytics](screens/6_reports.png)

![Overview, dark mode](screens/7_overview_dark.png)

![Decisions pop-up on the Overview: approve or reject each decision](screens/8_decisions_popup.png)

## 9. Security

- **Access control:** token login (`DASHBOARD_TOKENS=name:role:token,...`), roles viewer / approver, signed HttpOnly
  SameSite=Strict session cookies, failed-login rate limit, binds to 127.0.0.1 by default.
- **Write protection:** approver role plus a custom request header on every change (cross-site request forgery guard);
  audit log of every human action.
- **Browser hardening:** strict Content-Security-Policy (no inline scripts or styles), all data rendered as text.
- **Secrets:** only in environment variables or `factory-sim/.env` (`OPENAI_API_KEY`, `DASHBOARD_TOKENS`,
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
| Retries | SDK retries with back-off; circuit breaker; refusals, length and content-filter stops handled as failures (rule extractor takes over) |
| Tracing | `output/llm_trace.jsonl`, one line per AI call (extraction and explanation): time, kind, prompt version, model, provider, message ids or plan version, tokens, cost, latency, request id, accepted/rejected, errors |
| Caching | Disk cache keyed by prompt version + model + day + message text; OpenAI's automatic prompt caching serves the fixed system prompt (measured) |
| Model | OpenAI (`OPENAI_API_KEY`), model set with `LLM_MODEL` (measured with `gpt-6-luna`); optional `OPENAI_REASONING_EFFORT` for reasoning models |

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
Environment: `SIM_URL`, `OPENAI_API_KEY`, `LLM_MODEL`, `OPENAI_REASONING_EFFORT` (reasoning models only),
`LLM_PRICE_IN` / `LLM_PRICE_OUT`
(USD per million tokens, for cost tracking of models without a built-in price), `LLM_ENABLED`,
`DASHBOARD_TOKENS`, `DASHBOARD_SECRET`, approval thresholds. Without AI credentials everything still runs on the rule
extractor and template explanations.

## 14. Limitations and next steps

- The AI path was measured live with OpenAI (`gpt-6-luna`). On the practice
  messages the tuned rules are still slightly more accurate than the AI (97.3 % vs 93.8 % field accuracy), so the two
  cross-check each other and disagreements go to a person.
- Remaining late penalty is mostly long-lead overseas parts (IC-WIFI / IC-WIFI2, 15-day lead): earlier buffer stock for
  parts at risk of an ECN, and using old stock before an ECN date, are the next optimisation steps.
- The rule extractor fails on new phrasings (for example "use NEW instead of OLD" before it was fixed); rule-extracted ECNs
  could require confirmation when the AI is unavailable.
- The dashboard rebuilds the page on each update; a click can occasionally land on a button that was just replaced.

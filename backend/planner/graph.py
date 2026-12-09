"""The replanning workflow as a LangGraph StateGraph.

    START -> read_briefing --(scenario finished)--> END
                  |
                  v
          understand_messages -> optimise -> validate -> explain -> approval_gate --(nothing to approve)--> END
                                    ^                                    |
                                    |      (planner rejects / restores)  |  interrupt(): waits for a human
                                    +------------------------------------+  decision, resumed with Command(resume=...)

- read_briefing: GET /briefing; new working day bookkeeping (report snapshot, decisions reset).
- understand_messages: rule-based facts now (instant); the AI pass (LangChain, its own small graph in llm.py) runs in
  the background and triggers another run when it changes a fact. Order-book changes are detected here too.
- optimise / validate: deterministic code (scheduler, MRP, expedite search, plan validator). No AI decides anything.
- explain: plan version with a before/after diff and a template explanation; the AI explanation (LangChain) follows
  in the background and is rejected if it contains any number or id not in the planner's facts.
- approval_gate: when the planner must approve (--require-approval) and the plan has decisions above the thresholds,
  the graph pauses with interrupt(). A rejection loops back to optimise with the rejected decision removed.
The graph is compiled with a checkpointer (InMemorySaver), which is what makes pausing and resuming possible.
"""
import time
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .engine import make_plan
from .explain import facts_for, template_explanation
from .model import Ctx
from .validate import validate


class PlanState(TypedDict, total=False):
    triggers: list           # events that caused this run
    t_event: float           # perf_counter() of the earliest event (for the response-time metric)
    briefing: dict
    finished: bool
    changes: list            # message facts changed by this run
    order_changes: list      # new / rush / changed / cancelled orders
    plan: dict
    expl: dict
    version: int             # plan version number produced by this run
    status: str              # "ready" (no approval needed or advisory) | "approved" | "finished"


class ReplanGraph:
    """Builds and runs the graph. Nodes read and update the PlannerService state under its lock."""

    def __init__(self, svc):
        self.svc = svc
        g = StateGraph(PlanState)
        g.add_node("read_briefing", self.read_briefing)
        g.add_node("understand_messages", self.understand_messages)
        g.add_node("optimise", self.optimise)
        g.add_node("validate", self.validate)
        g.add_node("explain", self.explain)
        g.add_node("approval_gate", self.approval_gate, destinations=("optimise", "approval_gate", END))
        g.add_edge(START, "read_briefing")
        g.add_conditional_edges("read_briefing", lambda s: "end" if s.get("finished") else "go", {"end": END, "go": "understand_messages"})
        g.add_edge("understand_messages", "optimise")
        g.add_edge("optimise", "validate")
        g.add_edge("validate", "explain")
        g.add_edge("explain", "approval_gate")
        self.app = g.compile(checkpointer=InMemorySaver())
        self.seq = 0

    def mermaid(self):
        return self.app.get_graph().draw_mermaid()

    # ------------------------------------------------------------------ running
    def run(self, triggers, t_event):
        """Start a new run on its own thread id. Returns (state, thread_id or None if it finished)."""
        self.seq += 1
        cfg = {"configurable": {"thread_id": f"run-{self.seq}"}}
        out = self.app.invoke(dict(triggers=sorted(set(triggers)), t_event=t_event), cfg)
        return out, (cfg if "__interrupt__" in out else None)

    def resume(self, cfg, decision):
        out = self.app.invoke(Command(resume=decision), cfg)
        return out, (cfg if "__interrupt__" in out else None)

    def drop(self, cfg):
        """Forget a paused run that a newer run replaced."""
        try:
            self.app.checkpointer.delete_thread(cfg["configurable"]["thread_id"])
        except Exception:
            pass

    # ------------------------------------------------------------------ nodes
    def read_briefing(self, s):
        svc = self.svc
        b = svc.client.briefing()
        if b["finished"]:
            svc._finish()
            return dict(finished=True, status="finished")
        svc._start_day(b)
        return dict(briefing=b, finished=False)

    def understand_messages(self, s):
        svc = self.svc
        with svc.lock:
            changes = svc.store.process(s["briefing"], defer_llm=True)
            order_changes = svc._order_changes(s["briefing"])
        return dict(changes=changes, order_changes=order_changes)

    def optimise(self, s):
        svc = self.svc
        with svc.lock:
            ctx = Ctx(svc.master, svc.store.facts)
            plan, expl = make_plan(ctx, svc.hist, s["briefing"], svc.constraints)
        svc._order_effects(s["order_changes"], expl, s["briefing"]["day"])
        return dict(plan=plan, expl=expl)

    def validate(self, s):
        """Independent re-check of the optimiser's output against every simulator rule before it can be committed."""
        svc = self.svc
        with svc.lock:
            plan, errors = validate(Ctx(svc.master, svc.store.facts), s["briefing"], s["plan"])
        expl = dict(s["expl"], validation_errors=list(s["expl"].get("validation_errors", [])) + [e for e in errors if e not in s["expl"].get("validation_errors", [])])
        return dict(plan=plan, expl=expl)

    def explain(self, s):
        ver = self.svc._add_version(s["briefing"], s["plan"], s["expl"], s["changes"], s["order_changes"], s["triggers"], s["t_event"])
        return dict(version=ver["n"])

    def approval_gate(self, s):
        svc = self.svc
        with svc.lock:
            ver = svc.versions[-1] if svc.versions else None
            blocking = svc._blocking(ver) if ver else []
            must_wait = svc.require_approval and blocking and svc.committed is None and not (ver or {}).get("advisory")
        if not must_wait:
            return Command(goto=END, update=dict(status="approved" if ver and not blocking else "ready"))
        decision = interrupt(dict(day=ver["day"], version=ver["n"], items=[i["id"] for i in blocking]))
        if decision.get("action") in ("reject", "restore"):  # the decision changed the constraints: re-optimise
            return Command(goto="optimise", update=dict(triggers=[f"decision_{decision['action']}"], t_event=time.perf_counter()))
        return Command(goto="approval_gate")              # approved one (or all): check what is still open

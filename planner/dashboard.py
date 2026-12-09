"""Planner dashboard: web page + JSON API + live push, running the planner service in the same process.

Security
- Access control: tokens from env DASHBOARD_TOKENS="name:role:token,..." (role = viewer | approver). If unset, one
  approver token is generated at start-up and printed once (development only). Sessions are signed cookies
  (DASHBOARD_SECRET, random if unset), HttpOnly + SameSite=Strict; failed logins are rate-limited.
- Every write needs the approver role and the X-Requested-With header (CSRF guard); every human action is written
  to output/audit.jsonl. Strict Content-Security-Policy; the page renders all data with textContent (no HTML injection).
- Binds to 127.0.0.1 unless --host is given.
Load: the view JSON is built once per change and served from cache to every planner; updates are pushed over SSE.

Usage: python -m planner.dashboard [--url SIM_URL] [--port 8100] [--scenario practice1.json] [--day-seconds 30]
                                   [--require-approval] [--no-llm]
"""
import argparse
import hmac
import json
import os
import queue
import secrets
import threading
import time

from flask import Flask, Response, abort, jsonify, request, send_from_directory, session

from . import config
from .api import SimClient
from .service import PlannerService, plan_diff
from . import views

STATIC = os.path.join(os.path.dirname(__file__), "static")


def load_tokens():
    raw = os.getenv("DASHBOARD_TOKENS", "").strip()
    tokens = {}
    for item in filter(None, (x.strip() for x in raw.split(","))):
        name, role, tok = item.split(":", 2)
        if role not in ("viewer", "approver") or len(tok) < 12:
            raise SystemExit(f"bad DASHBOARD_TOKENS entry for {name}: role must be viewer|approver, token >= 12 chars")
        tokens[tok] = (name, role)
    if not tokens:
        tok = secrets.token_urlsafe(18)
        tokens[tok] = ("planner", "approver")
        print(f"[dashboard] DASHBOARD_TOKENS not set; development login token (approver): {tok}")
    return tokens


def create_app(svc, tokens):
    app = Flask(__name__, static_folder=None)
    app.secret_key = os.getenv("DASHBOARD_SECRET") or secrets.token_hex(32)
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict", MAX_CONTENT_LENGTH=16 * 1024)
    cache = dict(seq=0, built=-1, view=None)
    cache_lock = threading.Lock()
    listeners, fails = [], {}
    audit_path = os.path.join(config.OUTPUT_DIR, "audit.jsonl")

    def bump(name="update", payload=None):
        cache["seq"] += 1
        msg = f"event: update\ndata: {json.dumps(dict(seq=cache['seq'], kind=name))}\n\n"
        for q in list(listeners):
            q.put(msg)

    svc.subscribers.append(lambda name, payload: bump(name, payload))

    def view():
        with cache_lock:
            if cache["built"] != cache["seq"] or cache["view"] is None:
                v = views.build(svc)
                v["seq"] = cache["seq"]
                cache["view"], cache["built"] = v, cache["seq"]
            return cache["view"]

    def audit(action, **kw):
        rec = dict(ts=time.time(), user=session.get("user"), role=session.get("role"), action=action, day=svc.day, **kw)
        with open(audit_path, "a") as f:
            f.write(json.dumps(rec) + "\n")

    def need(role="viewer"):
        if "user" not in session:
            abort(401)
        if role == "approver" and session.get("role") != "approver":
            abort(403)
        if request.method == "POST" and request.headers.get("X-Requested-With") != "planner":
            abort(400)

    @app.after_request
    def headers(r):
        r.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                                                "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["Cache-Control"] = "no-store"
        return r

    @app.get("/")
    def index():
        return send_from_directory(STATIC, "dashboard.html")

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(STATIC, name)

    @app.post("/api/login")
    def login():
        ip = request.remote_addr or "?"
        recent = [t for t in fails.get(ip, []) if time.time() - t < 300]
        if len(recent) >= 10:
            return jsonify(error="too many attempts, wait 5 minutes"), 429
        tok = str((request.get_json(silent=True) or {}).get("token", ""))
        match = next((v for k, v in tokens.items() if hmac.compare_digest(k.encode(), tok.encode())), None)
        if not match:
            fails[ip] = recent + [time.time()]
            return jsonify(error="invalid token"), 401
        session.clear()
        session["user"], session["role"] = match
        audit("login")
        return jsonify(user=match[0], role=match[1])

    @app.post("/api/logout")
    def logout():
        audit("logout")
        session.clear()
        return jsonify(ok=True)

    @app.get("/api/me")
    def me():
        if "user" not in session:
            return jsonify(user=None), 401
        return jsonify(user=session["user"], role=session["role"])

    @app.get("/api/state")
    def state():
        need()
        return jsonify(view())

    @app.get("/api/diff")
    def diff():
        need()
        a, b = request.args.get("a", type=int), request.args.get("b", type=int)
        with svc.lock:
            vs = {v["n"]: v for v in svc.versions}
        if a not in vs or b not in vs:
            return jsonify(error="unknown version"), 404
        return jsonify(a=a, b=b, diff=plan_diff(vs[a], vs[b]))

    @app.post("/api/approve-plan")
    def approve_plan():
        need("approver")
        svc.approve()
        audit("approve_plan", version=len(svc.versions))
        bump("approved")
        return jsonify(ok=True)

    @app.post("/api/facts/<msg_id>/<action>")
    def fact_action(msg_id, action):
        need("approver")
        if action not in ("approve", "reject") or len(msg_id) > 20:
            abort(400)
        ok = svc.approve_fact(msg_id) if action == "approve" else svc.reject_fact(msg_id)
        audit(f"fact_{action}", msg_id=msg_id, ok=ok)
        bump("fact")
        return jsonify(ok=ok)

    @app.post("/api/decisions/<item_id>/<action>")
    def decision(item_id, action):
        """Approve, reject (remove from today's plan and replan) or restore one plan decision."""
        need("approver")
        if action not in ("approve", "reject", "restore") or len(item_id) > 60:
            abort(400)
        out = svc.decide(item_id, action)
        audit(f"decision_{action}", decision=item_id, ok=out.get("ok"))
        bump("decision")
        return jsonify(out), (200 if out.get("ok") else 409)

    @app.post("/api/dryrun")
    def dryrun():
        """Validate the latest draft with the simulator's dry run (nothing is committed)."""
        need("approver")
        try:
            out = svc.dry_run_latest()
        except Exception as e:
            return jsonify(error=f"dry run failed: {e.__class__.__name__}"), 502
        audit("dry_run", version=out.get("version"), ok=out.get("ok"))
        bump("dryrun")
        return jsonify(out)

    @app.post("/api/replan")
    def replan():
        need("approver")
        svc.trigger("manual")
        audit("replan")
        return jsonify(ok=True)

    @app.get("/api/stream")
    def stream():
        need()
        q = queue.Queue(maxsize=100)
        listeners.append(q)

        def gen():
            try:
                yield f"event: update\ndata: {json.dumps(dict(seq=cache['seq'], kind='hello'))}\n\n"
                while True:
                    try:
                        yield q.get(timeout=15)
                    except queue.Empty:
                        yield ": keepalive\n\n"
            finally:
                listeners.remove(q)
        return Response(gen(), mimetype="text/event-stream", headers={"X-Accel-Buffering": "no"})

    return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None, help="simulator URL")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.getenv("DASHBOARD_PORT", "8100")))
    ap.add_argument("--scenario", default=None)
    ap.add_argument("--day-seconds", type=float, default=None)
    ap.add_argument("--require-approval", action="store_true")
    ap.add_argument("--no-llm", action="store_true")
    a = ap.parse_args()
    client = SimClient(a.url)
    if a.scenario:
        client.reset(a.scenario)
    if a.day_seconds:
        client.set_clock(mode="auto", day_seconds=a.day_seconds, paused=False)
    tokens = load_tokens()
    svc = PlannerService(client, use_llm=not a.no_llm, require_approval=a.require_approval, log=lambda *x: print(*x, flush=True))
    svc.start()
    app = create_app(svc, tokens)
    print(f"[dashboard] http://{a.host}:{a.port}")
    # load_dotenv=False: only factory-sim/.env (read by config.py) is used, never a .env found in parent folders
    app.run(host=a.host, port=a.port, threaded=True, load_dotenv=False)


if __name__ == "__main__":
    main()

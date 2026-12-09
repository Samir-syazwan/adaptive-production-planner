"""Kenari Planner web server (FastAPI): JSON API + live push for the Nuxt dashboard, running the planner service
(LangGraph workflow) in the same process. In production it also serves the built Nuxt app (frontend/.output/public).

Security
- Access control: tokens from env DASHBOARD_TOKENS="name:role:token,..." (role = viewer | approver). If unset, one
  approver token is generated at start-up and printed once (development only). Sessions are signed cookies
  (DASHBOARD_SECRET, random if unset), HttpOnly + SameSite=Strict; failed logins are rate-limited.
- Every write needs the approver role and the X-Requested-With header (CSRF guard); every human action is written
  to output/audit.jsonl. Strict Content-Security-Policy (inline scripts of the built page are allowed by hash only);
  the Nuxt app renders all data as text (no v-html).
- Binds to 127.0.0.1 unless --host is given.
Load: the view JSON is built once per change and served from cache to every planner; updates are pushed over SSE.

Usage: python -m planner.web [--url SIM_URL] [--port 8100] [--scenario practice1.json] [--day-seconds 30]
                             [--require-approval] [--no-llm]
"""
import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.middleware.sessions import SessionMiddleware

from . import config, views
from .api import SimClient
from .service import PlannerService, plan_diff

DIST = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", ".output", "public"))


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
        print(f"[web] DASHBOARD_TOKENS not set; development login token (approver): {tok}")
    return tokens


def _inline_hashes(dist):
    """CSP hashes of the inline <script>/<style> blocks the Nuxt build puts in its HTML (runtime config)."""
    hashes = {"script": set(), "style": set()}
    for name in ("index.html", "200.html"):
        try:
            html = open(os.path.join(dist, name), encoding="utf-8").read()
        except OSError:
            continue
        for kind in ("script", "style"):
            for m in re.finditer(rf"<{kind}(?![^>]*\bsrc=)[^>]*>(.*?)</{kind}>", html, re.S):
                if m.group(1).strip():
                    hashes[kind].add("'sha256-" + base64.b64encode(hashlib.sha256(m.group(1).encode()).digest()).decode() + "'")
    return hashes


def create_app(svc, tokens, dist=DIST):
    app = FastAPI(title="Kenari Planner API", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SessionMiddleware, secret_key=os.getenv("DASHBOARD_SECRET") or secrets.token_hex(32),
                       session_cookie="kp_session", same_site="strict", https_only=False, max_age=12 * 3600)
    cache = dict(seq=0, built=-1, view=None)
    cache_lock = threading.Lock()
    listeners, fails = [], {}
    audit_path = os.path.join(config.OUTPUT_DIR, "audit.jsonl")
    h = _inline_hashes(dist)
    csp = ("default-src 'self'; script-src 'self' " + " ".join(sorted(h["script"])) + "; style-src 'self' " + " ".join(sorted(h["style"]))
           + "; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

    def bump(name="update", payload=None):
        cache["seq"] += 1
        msg = f"event: update\ndata: {json.dumps(dict(seq=cache['seq'], kind=name))}\n\n"
        for q in list(listeners):
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass

    svc.subscribers.append(lambda name, payload: bump(name, payload))

    def view():
        with cache_lock:
            if cache["built"] != cache["seq"] or cache["view"] is None:
                v = views.build(svc)
                v["seq"] = cache["seq"]
                cache["view"], cache["built"] = v, cache["seq"]
            return cache["view"]

    def audit(request, action, **kw):
        s = request.session
        rec = dict(ts=time.time(), user=s.get("user"), role=s.get("role"), action=action, day=svc.day, **kw)
        os.makedirs(os.path.dirname(audit_path), exist_ok=True)
        with open(audit_path, "a") as f:
            f.write(json.dumps(rec) + "\n")

    def need(request, role="viewer"):
        s = request.session
        if "user" not in s:
            raise HTTPException(401, "sign in first")
        if role == "approver" and s.get("role") != "approver":
            raise HTTPException(403, "approver role needed")
        if request.method == "POST" and request.headers.get("x-requested-with") != "planner":
            raise HTTPException(400, "missing X-Requested-With header")

    @app.middleware("http")
    async def headers(request, call_next):
        r = await call_next(request)
        r.headers["Content-Security-Policy"] = csp
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/") or request.url.path.endswith(".html") or "." not in request.url.path:
            r.headers["Cache-Control"] = "no-store"
        return r

    @app.post("/api/login")
    async def login(request: Request):
        ip = request.client.host if request.client else "?"
        recent = [t for t in fails.get(ip, []) if time.time() - t < 300]
        if len(recent) >= 10:
            return JSONResponse(dict(error="too many attempts, wait 5 minutes"), 429)
        try:
            body = await request.json()
        except Exception:
            body = {}
        tok = str((body or {}).get("token", ""))[:200]
        match = next((v for k, v in tokens.items() if hmac.compare_digest(k.encode(), tok.encode())), None)
        if not match:
            fails[ip] = recent + [time.time()]
            return JSONResponse(dict(error="invalid token"), 401)
        request.session.clear()
        request.session["user"], request.session["role"] = match
        audit(request, "login")
        return dict(user=match[0], role=match[1])

    @app.post("/api/logout")
    async def logout(request: Request):
        audit(request, "logout")
        request.session.clear()
        return dict(ok=True)

    @app.get("/api/me")
    async def me(request: Request):
        if "user" not in request.session:
            return JSONResponse(dict(user=None), 401)
        return dict(user=request.session["user"], role=request.session["role"])

    @app.get("/api/state")
    def state(request: Request):
        need(request)
        return view()

    @app.get("/api/diff")
    def diff(request: Request, a: int, b: int):
        need(request)
        with svc.lock:
            vs = {v["n"]: v for v in svc.versions}
        if a not in vs or b not in vs:
            return JSONResponse(dict(error="unknown version"), 404)
        return dict(a=a, b=b, diff=plan_diff(vs[a], vs[b]))

    @app.get("/api/graph")
    def graph(request: Request):
        """The LangGraph workflow (Mermaid) and whether a run is waiting at the approval gate."""
        need(request)
        return dict(mermaid=svc.graph.mermaid(), paused=svc.paused is not None)

    @app.post("/api/approve-plan")
    def approve_plan(request: Request):
        need(request, "approver")
        svc.approve()
        audit(request, "approve_plan", version=len(svc.versions))
        bump("approved")
        return dict(ok=True)

    @app.post("/api/facts/{msg_id}/{action}")
    def fact_action(request: Request, msg_id: str, action: str):
        need(request, "approver")
        if action not in ("approve", "reject") or len(msg_id) > 20:
            raise HTTPException(400, "bad action")
        ok = svc.approve_fact(msg_id) if action == "approve" else svc.reject_fact(msg_id)
        audit(request, f"fact_{action}", msg_id=msg_id, ok=ok)
        bump("fact")
        return dict(ok=ok)

    @app.post("/api/decisions/{item_id}/{action}")
    def decision(request: Request, item_id: str, action: str):
        """Approve, reject (remove from today's plan and re-optimise) or restore one plan decision."""
        need(request, "approver")
        if action not in ("approve", "reject", "restore") or len(item_id) > 60:
            raise HTTPException(400, "bad action")
        out = svc.decide(item_id, action)
        audit(request, f"decision_{action}", decision=item_id, ok=out.get("ok"))
        bump("decision")
        return JSONResponse(out, 200 if out.get("ok") else 409)

    @app.post("/api/dryrun")
    def dryrun(request: Request):
        """Validate the latest draft with the simulator's dry run (nothing is committed)."""
        need(request, "approver")
        try:
            out = svc.dry_run_latest()
        except Exception as e:
            return JSONResponse(dict(error=f"dry run failed: {e.__class__.__name__}"), 502)
        audit(request, "dry_run", version=out.get("version"), ok=out.get("ok"))
        bump("dryrun")
        return out

    @app.post("/api/replan")
    def replan(request: Request):
        need(request, "approver")
        svc.trigger("manual")
        audit(request, "replan")
        return dict(ok=True)

    @app.get("/api/stream")
    async def stream(request: Request):
        need(request)
        q = queue.Queue(maxsize=100)
        listeners.append(q)

        async def gen():
            try:
                yield f"event: update\ndata: {json.dumps(dict(seq=cache['seq'], kind='hello'))}\n\n"
                idle = 0.0
                while not await request.is_disconnected():
                    try:
                        yield q.get_nowait()
                        idle = 0.0
                    except queue.Empty:
                        await asyncio.sleep(0.2)
                        idle += 0.2
                        if idle >= 15:
                            yield ": keepalive\n\n"
                            idle = 0.0
            finally:
                if q in listeners:
                    listeners.remove(q)
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})

    # ------------------------------------------------------------------ built Nuxt app (single-page app)
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        f = os.path.normpath(os.path.join(dist, path))
        if path and f.startswith(dist) and os.path.isfile(f):
            return FileResponse(f)
        for name in ("200.html", "index.html"):
            if os.path.isfile(os.path.join(dist, name)):
                return FileResponse(os.path.join(dist, name), media_type="text/html")
        return JSONResponse(dict(error="frontend not built: run `npm run generate` in frontend/"), 404)

    return app


def main():
    import uvicorn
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
        client.reset_manual(a.scenario) if not a.day_seconds else client.reset(a.scenario)
    if a.day_seconds:
        client.set_clock(mode="auto", day_seconds=a.day_seconds, paused=False)
    tokens = load_tokens()
    svc = PlannerService(client, use_llm=not a.no_llm, require_approval=a.require_approval, log=lambda *x: print(*x, flush=True))
    svc.start()
    app = create_app(svc, tokens)
    print(f"[web] http://{a.host}:{a.port}", flush=True)
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()

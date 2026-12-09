"""Web API access-control tests (FastAPI test client, stand-in service; no simulator needed).
Run: python -m planner.test_dashboard"""
import tempfile
import threading

from . import config

config.OUTPUT_DIR = tempfile.mkdtemp()

from fastapi.testclient import TestClient  # noqa: E402

from .web import create_app  # noqa: E402

VIEW_TOK, APPR_TOK = "viewer-token-123456", "approver-token-123456"


class FakeSvc:
    def __init__(self):
        self.subscribers, self.lock, self.versions, self.day = [], threading.RLock(), [], 1
        self.approved, self.triggers, self.facts = False, [], []

    def approve(self):
        self.approved = True

    def approve_fact(self, mid):
        self.facts.append(("approve", mid))
        return True

    def reject_fact(self, mid):
        self.facts.append(("reject", mid))
        return True

    def trigger(self, reason="manual"):
        self.triggers.append(reason)


def make():
    svc = FakeSvc()
    app = create_app(svc, {VIEW_TOK: ("vera", "viewer"), APPR_TOK: ("amir", "approver")}, dist=tempfile.mkdtemp())
    return svc, TestClient(app)


H = {"X-Requested-With": "planner"}


def test_requires_login_and_headers():
    _, app = make()
    c = app
    r = c.get("/api/state")
    assert r.status_code == 401
    assert "default-src 'self'" in r.headers["Content-Security-Policy"] and r.headers["X-Content-Type-Options"] == "nosniff"
    assert "unsafe-inline" not in r.headers["Content-Security-Policy"]
    assert c.post("/api/login", json={"token": "nope-nope-nope"}).status_code == 401


def test_viewer_cannot_write():
    svc, app = make()
    c = app
    assert c.post("/api/login", json={"token": VIEW_TOK}).json()["role"] == "viewer"
    assert c.post("/api/approve-plan", headers=H).status_code == 403
    assert c.post("/api/facts/M0001/approve", headers=H).status_code == 403
    assert not svc.approved and not svc.facts


def test_approver_needs_csrf_header():
    svc, app = make()
    c = app
    c.post("/api/login", json={"token": APPR_TOK})
    assert c.post("/api/approve-plan").status_code == 400          # missing X-Requested-With
    assert c.post("/api/approve-plan", headers=H).status_code == 200 and svc.approved
    assert c.post("/api/facts/M0002/reject", headers=H).json()["ok"] and svc.facts == [("reject", "M0002")]
    assert c.post("/api/facts/M0002/delete", headers=H).status_code == 400
    assert c.post("/api/replan", headers=H).status_code == 200 and svc.triggers == ["manual"]
    log = open(config.OUTPUT_DIR + "/audit.jsonl").read()
    assert '"approve_plan"' in log and '"amir"' in log


def test_session_cookie_flags():
    _, c = make()
    r = c.post("/api/login", json={"token": APPR_TOK})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert c.get("/api/me").json() == dict(user="amir", role="approver")


def test_login_rate_limit():
    _, app = make()
    c = app
    codes = [c.post("/api/login", json={"token": f"bad-token-{i:06d}"}).status_code for i in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    assert c.post("/api/login", json={"token": APPR_TOK}).status_code == 429  # locked even with a good token


def test_gantt_setups_and_timing():
    from types import SimpleNamespace
    from .views import _gantt
    m = SimpleNamespace(setup={"S1": 20})
    runs = [dict(order="A", product="P1", qty=10), dict(order="B", product="P1", qty=5), dict(order="C", product="P2", qty=4)]
    segs, setups = _gantt(m, "S1", runs, last_product="P1", ct_of=lambda p, s: 2.0)
    assert setups == 1  # P1 already on the station; one change to P2
    assert [(g["kind"], g["start"], g["end"]) for g in segs] == [("run", 0, 20), ("run", 20, 30), ("setup", 30, 50), ("run", 50, 58)]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

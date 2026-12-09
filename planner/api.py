"""Thin HTTP client for the simulator with timeouts and retries (stdlib only)."""
import json
import time
import urllib.error
import urllib.request

from . import config


class SimError(Exception):
    def __init__(self, status, detail):
        super().__init__(f"simulator error {status}: {detail}")
        self.status, self.detail = status, detail


class SimClient:
    def __init__(self, base=None, timeout=None, retries=None):
        self.base = (base or config.SIM_URL).rstrip("/")
        self.timeout = timeout or config.HTTP_TIMEOUT
        self.retries = retries or config.HTTP_RETRIES

    def _call(self, path, body=None, retries=None):
        data = json.dumps(body).encode() if body is not None else None
        err = None
        for attempt in range(retries or self.retries):
            try:
                req = urllib.request.Request(self.base + path, data=data, method="POST" if data is not None else "GET",
                                             headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:500]
                if e.code < 500:
                    raise SimError(e.code, detail) from None
                err = SimError(e.code, detail)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                err = SimError(0, str(e))
            time.sleep(0.3 * 2 ** attempt)
        raise err

    def master(self):
        return self._call("/master")

    def briefing(self):
        return self._call("/briefing")

    def report(self):
        return self._call("/report")

    def reset(self, scenario):
        return self._call("/reset", {"scenario": scenario})

    def reset_manual(self, scenario):
        """Practice: restart a scenario with the manual clock (a day advances only when a plan is submitted).
        Batch runs and the baseline client need this; a simulator left in auto mode would reject their plans."""
        out = self.reset(scenario)
        self.set_clock(mode="manual", paused=False)
        return out

    def clock(self):
        return self._call("/clock")

    def set_clock(self, **kw):
        return self._call("/clock", kw)

    def inject(self, event):
        return self._call("/inject", event)

    def stream(self, timeout=40):
        """Yield (event, data) from GET /events/stream (server-sent events). Ends when the connection drops."""
        req = urllib.request.Request(self.base + "/events/stream", headers={"Accept": "text/event-stream"})
        with urllib.request.urlopen(req, timeout=timeout) as r:  # server sends a keepalive every 15 s
            event, data = None, []
            for raw in r:
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    data.append(line[5:].strip())
                elif line == "" and event:
                    try:
                        payload = json.loads("\n".join(data)) if data else {}
                    except ValueError:
                        payload = {}
                    yield event, payload
                    event, data = None, []

    def dry_run(self, plan):
        return self._call("/plan?dry_run=1", plan)

    def submit(self, plan):
        """Commit a plan once. On a network failure, check whether the day advanced before retrying,
        so a plan is never applied twice."""
        try:
            return self._call("/plan", plan, retries=1)
        except SimError as e:
            if e.status != 0:
                raise
            if self.briefing()["day"] != plan["day"]:
                return {"day": plan["day"], "note": "committed (response lost)"}
            return self._call("/plan", plan, retries=1)

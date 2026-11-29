from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlparse
from urllib.request import ProxyHandler, Request, build_opener

from .database import HRDatabase, HRError

_EMP = r"/employees/([A-Za-z0-9]+)"
ROUTES = [
    ("GET", r"/health", lambda db, q, b: {"status": "ok"}),
    ("GET", r"/employees", lambda db, q, b: db.list_employees()),
    ("GET", r"/employees/lookup", lambda db, q, b: db.find_employee(q.get("q", ""))),
    ("GET", _EMP, lambda db, q, b, e: db.get_employee(e)),
    ("GET", _EMP + r"/leave/balance", lambda db, q, b, e: db.leave_balance(e)),
    ("GET", _EMP + r"/leave/requests", lambda db, q, b, e: db.leave_requests(e)),
    ("POST", _EMP + r"/leave/requests",
     lambda db, q, b, e: db.create_leave_request(e, b.get("leave_type"), b.get("start_date"), b.get("end_date"))),
    ("POST", _EMP + r"/leave/requests/([A-Za-z0-9-]+)/cancel",
     lambda db, q, b, e, req: db.cancel_leave_request(e, req)),
    ("GET", _EMP + r"/payslips", lambda db, q, b, e: db.payslips(e)),
    ("GET", _EMP + r"/payslips/(latest|\d{4}-\d{2})", lambda db, q, b, e, m: db.payslip(e, m)),
    ("GET", r"/payroll/next-payday", lambda db, q, b: db.next_payday()),
    ("GET", r"/benefits/plans", lambda db, q, b: db.benefit_plans(q.get("benefit"))),
    ("GET", _EMP + r"/benefits", lambda db, q, b, e: db.enrollments(e)),
    ("POST", _EMP + r"/benefits", lambda db, q, b, e: db.enroll(e, b.get("benefit"), b.get("tier"))),
    ("GET", r"/holidays", lambda db, q, b: db.holidays(upcoming_only=q.get("upcoming") == "1")),
    ("GET", r"/policies", lambda db, q, b: db.policies()),
    ("GET", r"/policies/search", lambda db, q, b: db.search_policies(q.get("q", ""))),
    ("GET", r"/policies/(\w+)", lambda db, q, b, k: db.policy(k)),
    ("GET", _EMP + r"/onboarding", lambda db, q, b, e: db.onboarding(e)),
    ("POST", _EMP + r"/onboarding/(\d+)/complete", lambda db, q, b, e, s: db.complete_onboarding_step(e, int(s))),
    ("GET", _EMP + r"/tickets", lambda db, q, b, e: db.tickets(e)),
    ("GET", _EMP + r"/team", lambda db, q, b, e: db.team(e)),
    ("GET", _EMP + r"/verification-letter", lambda db, q, b, e: db.verification_letter(e)),
    ("POST", r"/tickets",
     lambda db, q, b: db.create_ticket(b.get("employee_id", "anonymous"), b.get("subject", ""), b.get("transcript", ""))),
]


class _Handler(BaseHTTPRequestHandler):
    db: HRDatabase

    def log_message(self, *args):          
        pass

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def _dispatch(self, method: str) -> None:
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        status, payload = 404, {"error": f"No route for {method} {url.path}"}
        try:
            body = {}
            if method == "POST":
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
            for route_method, pattern, handler in ROUTES:
                match = re.fullmatch(pattern, url.path)
                if route_method == method and match:
                    payload = handler(self.db, query, body, *match.groups())
                    status = 201 if method == "POST" else 200
                    break
        except HRError as exc:
            status, payload = exc.status, {"error": exc.message}
        except json.JSONDecodeError:
            status, payload = 400, {"error": "Request body must be JSON"}
        except Exception as exc:  
            status, payload = 500, {"error": f"Internal error: {exc}"}
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class MockHRServer:
    """Runs the API on a background thread (port 0 picks a free port)."""

    def __init__(self, db: HRDatabase, host: str = "127.0.0.1", port: int = 0):
        handler = type("HRHandler", (_Handler,), {"db": db})
        self.httpd = ThreadingHTTPServer((host, port), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05},
                                       daemon=True)

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}"

    def start(self) -> "MockHRServer":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# --------------------------------------------------------------------------- client

class HRAPIError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message


class HRClient:
    

    def __init__(self, base_url: str, timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._opener = build_opener(ProxyHandler({}))   # never route localhost via a proxy

    def _call(self, method: str, path: str, body: dict | None = None, **query):
        url = self.base_url + path + (f"?{urlencode(query)}" if query else "")
        data = json.dumps(body).encode() if body is not None else None
        req = Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except HTTPError as exc:
            try:
                message = json.loads(exc.read() or b"{}").get("error", exc.reason)
            except json.JSONDecodeError:
                message = str(exc.reason)
            raise HRAPIError(exc.code, message) from None
        except (URLError, TimeoutError, ConnectionError) as exc:
            raise HRAPIError(503, f"HR system unavailable ({exc})") from None

    def list_employees(self):
        return self._call("GET", "/employees")

    def find_employee(self, query: str):
        return self._call("GET", "/employees/lookup", q=query)

    def leave_balance(self, emp_id):
        return self._call("GET", f"/employees/{emp_id}/leave/balance")

    def leave_requests(self, emp_id):
        return self._call("GET", f"/employees/{emp_id}/leave/requests")

    def create_leave_request(self, emp_id, leave_type, start_date, end_date):
        return self._call("POST", f"/employees/{emp_id}/leave/requests",
                          {"leave_type": leave_type, "start_date": start_date, "end_date": end_date})

    def cancel_leave_request(self, emp_id, request_id):
        return self._call("POST", f"/employees/{emp_id}/leave/requests/{request_id}/cancel", {})

    def payslips(self, emp_id):
        return self._call("GET", f"/employees/{emp_id}/payslips")

    def payslip(self, emp_id, month="latest"):
        return self._call("GET", f"/employees/{emp_id}/payslips/{month}")

    def next_payday(self):
        return self._call("GET", "/payroll/next-payday")

    def benefit_plans(self, benefit=None):
        return self._call("GET", "/benefits/plans", **({"benefit": benefit} if benefit else {}))

    def enrollments(self, emp_id):
        return self._call("GET", f"/employees/{emp_id}/benefits")

    def enroll(self, emp_id, benefit, tier):
        return self._call("POST", f"/employees/{emp_id}/benefits", {"benefit": benefit, "tier": tier})

    def holidays(self, upcoming=False):
        return self._call("GET", "/holidays", **({"upcoming": "1"} if upcoming else {}))

    def policies(self):
        return self._call("GET", "/policies")

    def search_policies(self, query):
        return self._call("GET", "/policies/search", q=query)

    def policy(self, key):
        return self._call("GET", f"/policies/{quote(key)}")

    def onboarding(self, emp_id):
        return self._call("GET", f"/employees/{emp_id}/onboarding")

    def complete_onboarding_step(self, emp_id, step):
        return self._call("POST", f"/employees/{emp_id}/onboarding/{step}/complete", {})

    def create_ticket(self, emp_id, subject, transcript):
        return self._call("POST", "/tickets", {"employee_id": emp_id, "subject": subject, "transcript": transcript})

    def tickets(self, emp_id):
        return self._call("GET", f"/employees/{emp_id}/tickets")

    def team(self, emp_id):
        return self._call("GET", f"/employees/{emp_id}/team")

    def verification_letter(self, emp_id):
        return self._call("GET", f"/employees/{emp_id}/verification-letter")


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Run the mock HR API")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", default=str(Path(__file__).parent / "data" / "hr.db"))
    args = parser.parse_args()
    server = MockHRServer(HRDatabase(args.db), port=args.port)
    print(f"Mock HR API listening on {server.url}  (Ctrl+C to stop)")
    try:
        server.httpd.serve_forever()
    except KeyboardInterrupt:
        server.httpd.server_close()

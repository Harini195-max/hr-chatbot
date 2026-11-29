
from __future__ import annotations

import argparse
import json
import threading
import uuid
import webbrowser
from collections import OrderedDict
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from hr_chatbot import DEFAULT_DB, HRBot, HRClient, HRDatabase, MockHRServer

STATIC = Path(__file__).parent / "hr_chatbot" / "static"
MAX_SESSIONS = 200


class Sessions:
    """One HRBot (conversation state) per browser session; oldest sessions are evicted."""

    def __init__(self, client: HRClient):
        self.client = client
        self.bots: OrderedDict[str, tuple[HRBot, threading.Lock]] = OrderedDict()
        self.lock = threading.Lock()

    def get(self, session_id: str) -> tuple[HRBot, threading.Lock]:
        with self.lock:
            if session_id not in self.bots:
                self.bots[session_id] = (HRBot(self.client, today=date.today()), threading.Lock())
                while len(self.bots) > MAX_SESSIONS:
                    self.bots.popitem(last=False)
            self.bots.move_to_end(session_id)
            return self.bots[session_id]

    def reset(self, session_id: str) -> None:
        with self.lock:
            self.bots.pop(session_id, None)


def analysis_of(bot: HRBot) -> dict:
    turn = bot.last_turn
    if turn is None:
        return {}
    a = turn.analysis
    return {
        "tokens": a.tokens,
        "pos": [f"{w}/{t}" for w, t in a.pos],
        "entities": [{"label": e.label, "text": e.text, "value": str(e.value)} for e in a.entities],
        "sentiment": {"label": a.sentiment.label, "score": a.sentiment.score},
        "intent": turn.intent,
        "confidence": turn.confidence,
        "from_context": turn.followup,
        "ranking": turn.ranking,
        "flows": [f.title for f in bot.ctx.flows],
        "contexts": {k: v["lifespan"] for k, v in bot.ctx.contexts.items()},
        "employee": bot.employee_id,
        "awaiting": bot.ctx.flow.awaiting if bot.ctx.flow else None,
        "flow": bot.ctx.flow.title if bot.ctx.flow else None,
        "flow_values": {k: str(v) for k, v in getattr(bot.ctx.flow, "values", {}).items()} if bot.ctx.flow else {},
    }


def make_handler(sessions: Sessions):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload) -> None:
            self._send(status, json.dumps(payload, default=str).encode(), "application/json")

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/employees":
                try:
                    return self._json(200, sessions.client.list_employees())
                except Exception as exc:
                    return self._json(500, {"error": str(exc)})
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, json.JSONDecodeError):
                return self._json(400, {"error": "invalid JSON"})
            session_id = str(body.get("session") or uuid.uuid4())

            if self.path == "/api/chat":
                message = str(body.get("message", ""))[:500]
                bot, lock = sessions.get(session_id)
                with lock:                                   # one turn at a time per conversation
                    response = bot.handle(message)
                    return self._json(200, {"session": session_id, **response.to_dict(),
                                            "analysis": analysis_of(bot)})
            if self.path == "/api/switch-user":
                emp_id = str(body.get("employee_id", "")).strip()
                bot, lock = sessions.get(session_id)
                with lock:
                    if emp_id:
                        try:
                            bot.ctx.employee = bot.client.get_employee(emp_id)
                        except Exception:
                            bot.ctx.employee = None
                    else:
                        bot.ctx.employee = None
                    return self._json(200, {"session": session_id, "ok": True, "employee": bot.ctx.employee})
            if self.path == "/api/reset":
                sessions.reset(session_id)
                return self._json(200, {"session": session_id, "ok": True})
            self._json(404, {"error": "not found"})

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Emma as a website")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--reset", action="store_true", help="recreate the mock HR database")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    if args.reset:
        Path(args.db).unlink(missing_ok=True)
    hr_api = MockHRServer(HRDatabase(args.db, today=date.today())).start()
    site = ThreadingHTTPServer((args.host, args.port), make_handler(Sessions(HRClient(hr_api.url))))
    url = f"http://{args.host}:{args.port}"
    print(f"Emma is running at {url}   (mock HR API at {hr_api.url})")
    print("Press Ctrl+C to stop.")
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        site.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        site.server_close()
        hr_api.stop()


if __name__ == "__main__":
    main()

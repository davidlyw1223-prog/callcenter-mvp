"""Tiny stand-in for the customer's workbench callback receiver."""

from __future__ import annotations

import json
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EVENTS: deque[dict[str, object]] = deque(maxlen=100)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/health"):
            self._send(200, {"ok": True})
            return
        if self.path.startswith("/events"):
            self._send(200, {"events": list(EVENTS)})
            return
        rows = []
        for item in EVENTS:
            rows.append(
                "<tr><td>{t}</td><td>{e}</td><td><code>{u}</code></td><td>{cause}</td></tr>".format(
                    t=item.get("received_at", ""),
                    e=item.get("event", ""),
                    u=item.get("uuid", ""),
                    cause=item.get("hangup_cause", ""),
                )
            )
        html = """<!doctype html>
<meta charset="utf-8">
<title>Webhook sink</title>
<style>
  body { font-family: sans-serif; margin: 24px; background: #f4f7f6; color: #14222b; }
  table { border-collapse: collapse; width: 100%; background: white; }
  td, th { border-bottom: 1px solid #dde5e4; text-align: left; padding: 8px; }
</style>
<h1>回调接收</h1>
<p>这是工单 / 工作台的本地替身。默认地址 <code>POST /events</code>。</p>
<p><a href="/events">JSON</a> · 页面每 3 秒刷新</p>
<table>
  <tr><th>时间</th><th>事件</th><th>通话</th><th>挂断原因</th></tr>
  %s
</table>
<script>setTimeout(() => location.reload(), 3000)</script>
""" % ("".join(rows) or "<tr><td colspan='4'>还没有回调</td></tr>")
        body = html.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode() or "{}")
        except json.JSONDecodeError:
            self._send(400, {"ok": False})
            return
        call = payload.get("call") if isinstance(payload, dict) else {}
        if not isinstance(call, dict):
            call = {}
        EVENTS.appendleft(
            {
                "received_at": datetime.now(timezone.utc).strftime("%H:%M:%S"),
                "event": payload.get("event") if isinstance(payload, dict) else "",
                "event_id": self.headers.get("X-CallCenter-Event-Id", ""),
                "uuid": call.get("uuid", ""),
                "hangup_cause": call.get("hangup_cause", ""),
                "caller": call.get("caller", ""),
                "callee": call.get("callee", ""),
            }
        )
        self._send(200, {"ok": True})

    def _send(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        print("%s - %s" % (self.address_string(), fmt % args))


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 8090), Handler)
    print("webhook sink on http://127.0.0.1:8090")
    server.serve_forever()


if __name__ == "__main__":
    main()

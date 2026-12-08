"""Outbound call-lifecycle webhooks with a short retry schedule."""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from typing import Any

import httpx

from .config import settings
from .db import Database
from .util import utc_now

log = logging.getLogger("webhooks")

# First delivery is immediate. These delays apply after attempt 1, 2, and 3.
BACKOFF_SEC = (2, 5, 15)


class WebhookDispatcher:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._stop = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._loop, name="webhooks", daemon=True).start()

    def emit(self, event_type: str, call: dict[str, Any]) -> str:
        event_id = str(uuid.uuid4())
        payload = {
            "event_id": event_id,
            "event": event_type,
            "occurred_at": utc_now(),
            "call": call,
        }
        self.db.insert_call_event(str(call.get("uuid") or ""), event_type, payload)
        self.db.enqueue_webhook(event_id, event_type, payload, settings.webhook_max_attempts)
        return event_id

    def _loop(self) -> None:
        with httpx.Client(timeout=3.0) as client:
            while not self._stop.is_set():
                try:
                    self._drain(client)
                except Exception:
                    log.exception("webhook drain failed")
                time.sleep(0.4)

    def _drain(self, client: httpx.Client) -> None:
        for row in self.db.due_webhooks(time.time()):
            attempts = int(row["attempts"]) + 1
            payload = json.loads(row["payload_json"])
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "callcenter-mvp/0.1",
                "X-CallCenter-Event": row["event_type"],
                "X-CallCenter-Event-Id": row["event_id"],
                # Phase 2 replaces this with HMAC-SHA256. See app.phase2.
                "X-CallCenter-Signature": "unsigned",
            }
            code: int | None = None
            error = ""
            ok = False
            try:
                response = client.post(settings.webhook_url, json=payload, headers=headers)
                code = response.status_code
                ok = 200 <= response.status_code < 300
                if not ok:
                    error = response.text[:300]
            except httpx.HTTPError as exc:
                error = str(exc)
            if ok:
                self.db.mark_webhook(
                    row["event_id"],
                    attempts=attempts,
                    status="delivered",
                    next_attempt_at=time.time(),
                    code=code,
                    error="",
                )
                log.info("webhook delivered %s %s", row["event_type"], row["event_id"])
                continue
            if attempts >= int(row["max_attempts"]):
                status = "failed"
                nxt = time.time()
            else:
                status = "pending"
                delay = BACKOFF_SEC[min(attempts - 1, len(BACKOFF_SEC) - 1)]
                nxt = time.time() + delay
            self.db.mark_webhook(
                row["event_id"],
                attempts=attempts,
                status=status,
                next_attempt_at=nxt,
                code=code,
                error=error or "non-2xx",
            )
            log.info("webhook %s attempt %s -> %s", row["event_id"], attempts, status)

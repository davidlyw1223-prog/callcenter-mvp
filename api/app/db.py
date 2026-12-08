"""SQLite storage for agents, IVR, CDRs, and the webhook outbox."""

from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any

from .config import settings
from .util import utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS skills (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  description TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS queues (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  skill_id INTEGER,
  strategy TEXT NOT NULL DEFAULT 'hunt',
  timeout_sec INTEGER NOT NULL DEFAULT 25
);
CREATE TABLE IF NOT EXISTS agents (
  extension TEXT PRIMARY KEY,
  display_name TEXT NOT NULL,
  password TEXT NOT NULL,
  skill_id INTEGER,
  status TEXT NOT NULL DEFAULT 'offline',
  registered INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ivr_menus (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  extension TEXT NOT NULL UNIQUE,
  welcome_text TEXT NOT NULL,
  invalid_text TEXT NOT NULL,
  unavailable_text TEXT NOT NULL,
  options_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cdrs (
  id INTEGER PRIMARY KEY,
  call_uuid TEXT NOT NULL UNIQUE,
  caller TEXT,
  callee TEXT,
  direction TEXT,
  started_at TEXT,
  answered_at TEXT,
  ended_at TEXT,
  duration_sec INTEGER,
  billsec INTEGER,
  hangup_cause TEXT,
  ivr_digit TEXT,
  sip_disposition TEXT,
  raw_json TEXT
);
CREATE TABLE IF NOT EXISTS call_events (
  id INTEGER PRIMARY KEY,
  call_uuid TEXT,
  event_type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS webhook_outbox (
  id INTEGER PRIMARY KEY,
  event_id TEXT NOT NULL UNIQUE,
  event_type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL,
  next_attempt_at REAL NOT NULL,
  status TEXT NOT NULL,
  last_status_code INTEGER,
  last_error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT NOT NULL,
  created_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def _write(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        with self._lock:
            self.conn.execute(sql, params)
            self.conn.commit()

    def _query(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self.conn.execute(sql, params))

    def seed(self) -> None:
        with self._lock:
            count = self.conn.execute("SELECT COUNT(*) AS n FROM agents").fetchone()["n"]
            if count:
                return
            now = utc_now()
            self.conn.execute(
                "INSERT INTO skills (id, name, description) VALUES (1, ?, ?), (2, ?, ?)",
                ("销售", "演示技能组：销售", "售后", "演示技能组：售后"),
            )
            self.conn.execute(
                "INSERT INTO queues (id, name, skill_id, strategy, timeout_sec) VALUES (1, ?, 1, 'hunt', 25), (2, ?, 2, 'hunt', 25)",
                ("销售队列", "售后队列"),
            )
            self.conn.execute(
                """INSERT INTO agents (extension, display_name, password, skill_id, status, registered, created_at, updated_at)
                   VALUES (?, ?, ?, 1, 'offline', 0, ?, ?), (?, ?, ?, 2, 'offline', 0, ?, ?)""",
                (
                    "1001",
                    "销售坐席",
                    settings.seed_password_1001,
                    now,
                    now,
                    "1002",
                    "售后坐席",
                    settings.seed_password_1002,
                    now,
                    now,
                ),
            )
            options = [
                {"digit": "1", "label": "销售", "action": "queue", "target": "1"},
                {"digit": "2", "label": "售后", "action": "queue", "target": "2"},
            ]
            self.conn.execute(
                """INSERT INTO ivr_menus (id, name, extension, welcome_text, invalid_text, unavailable_text, options_json)
                   VALUES (1, ?, ?, ?, ?, ?, ?)""",
                (
                    "演示欢迎语",
                    settings.ivr_extension,
                    "欢迎致电演示呼叫中心。销售请按1，售后请按2。",
                    "输入无效，请重试。",
                    "坐席忙，请稍后再拨。",
                    json.dumps(options, ensure_ascii=False),
                ),
            )
            self.conn.execute(
                "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?, ?, ?, ?)",
                ("system", "seed", "created demo skills, queues, agents 1001/1002, IVR", now),
            )
            self.conn.commit()

    def audit(self, actor: str, action: str, detail: str) -> None:
        self._write(
            "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?, ?, ?, ?)",
            (actor, action, detail, utc_now()),
        )

    def list_skills(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._query("SELECT * FROM skills ORDER BY id")]

    def add_skill(self, name: str, description: str) -> dict[str, Any]:
        self._write("INSERT INTO skills (name, description) VALUES (?, ?)", (name, description))
        row = self._query("SELECT * FROM skills WHERE name = ?", (name,))[0]
        self.audit("admin", "skill.create", name)
        return dict(row)

    def list_queues(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._query("SELECT * FROM queues ORDER BY id")]

    def add_queue(self, name: str, skill_id: int | None, timeout_sec: int) -> dict[str, Any]:
        self._write(
            "INSERT INTO queues (name, skill_id, strategy, timeout_sec) VALUES (?, ?, 'hunt', ?)",
            (name, skill_id, timeout_sec),
        )
        row = self._query("SELECT * FROM queues WHERE name = ?", (name,))[0]
        self.audit("admin", "queue.create", name)
        return dict(row)

    def list_agents(self) -> list[dict[str, Any]]:
        rows = self._query(
            """SELECT a.extension, a.display_name, a.skill_id, a.status, a.registered, a.created_at, a.updated_at,
                      s.name AS skill_name
               FROM agents a LEFT JOIN skills s ON s.id = a.skill_id
               ORDER BY a.extension"""
        )
        return [dict(row) for row in rows]

    def get_agent(self, extension: str) -> dict[str, Any] | None:
        rows = self._query("SELECT * FROM agents WHERE extension = ?", (extension,))
        return dict(rows[0]) if rows else None

    def agents_with_secrets(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._query("SELECT * FROM agents ORDER BY extension")]

    def create_agent(self, extension: str, display_name: str, password: str, skill_id: int | None) -> None:
        now = utc_now()
        self._write(
            """INSERT INTO agents (extension, display_name, password, skill_id, status, registered, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'offline', 0, ?, ?)""",
            (extension, display_name, password, skill_id, now, now),
        )
        self.audit("admin", "agent.create", extension)

    def update_agent(
        self,
        extension: str,
        display_name: str | None,
        password: str | None,
        skill_id: int | None,
        skill_set: bool,
        status: str | None,
    ) -> None:
        current = self.get_agent(extension)
        if current is None:
            raise KeyError(extension)
        self._write(
            """UPDATE agents
               SET display_name = ?, password = ?, skill_id = ?, status = ?, updated_at = ?
               WHERE extension = ?""",
            (
                display_name or current["display_name"],
                password or current["password"],
                skill_id if skill_set else current["skill_id"],
                status or current["status"],
                utc_now(),
                extension,
            ),
        )
        self.audit("admin", "agent.update", extension)

    def delete_agent(self, extension: str) -> None:
        self._write("DELETE FROM agents WHERE extension = ?", (extension,))
        self.audit("admin", "agent.delete", extension)

    def apply_presence(self, registered: set[str], busy: dict[str, int]) -> None:
        now = utc_now()
        with self._lock:
            rows = list(self.conn.execute("SELECT extension, status FROM agents"))
            for row in rows:
                ext = row["extension"]
                sticky_break = row["status"] == "break" and busy.get(ext, 0) == 0
                if sticky_break:
                    status = "break"
                elif busy.get(ext, 0) > 0:
                    status = "busy"
                elif ext in registered:
                    status = "idle"
                else:
                    status = "offline"
                self.conn.execute(
                    "UPDATE agents SET status = ?, registered = ?, updated_at = ? WHERE extension = ?",
                    (status, 1 if ext in registered else 0, now, ext),
                )
            self.conn.commit()

    def get_ivr(self) -> dict[str, Any] | None:
        rows = self._query("SELECT * FROM ivr_menus ORDER BY id LIMIT 1")
        if not rows:
            return None
        item = dict(rows[0])
        item["options"] = json.loads(item.pop("options_json"))
        return item

    def save_ivr(
        self,
        name: str,
        extension: str,
        welcome_text: str,
        invalid_text: str,
        unavailable_text: str,
        options: list[dict[str, Any]],
    ) -> None:
        payload = json.dumps(options, ensure_ascii=False)
        with self._lock:
            existing = self.conn.execute("SELECT id FROM ivr_menus ORDER BY id LIMIT 1").fetchone()
            if existing:
                self.conn.execute(
                    """UPDATE ivr_menus
                       SET name = ?, extension = ?, welcome_text = ?, invalid_text = ?, unavailable_text = ?, options_json = ?
                       WHERE id = ?""",
                    (name, extension, welcome_text, invalid_text, unavailable_text, payload, existing["id"]),
                )
            else:
                self.conn.execute(
                    """INSERT INTO ivr_menus (name, extension, welcome_text, invalid_text, unavailable_text, options_json)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (name, extension, welcome_text, invalid_text, unavailable_text, payload),
                )
            self.conn.commit()
        self.audit("admin", "ivr.update", f"{extension} {payload}")

    def agents_for_skill(self, skill_id: int) -> list[str]:
        rows = self._query(
            "SELECT extension FROM agents WHERE skill_id = ? ORDER BY extension",
            (skill_id,),
        )
        return [row["extension"] for row in rows]

    def insert_cdr(self, cdr: dict[str, Any]) -> None:
        self._write(
            """INSERT OR REPLACE INTO cdrs
               (call_uuid, caller, callee, direction, started_at, answered_at, ended_at,
                duration_sec, billsec, hangup_cause, ivr_digit, sip_disposition, raw_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                cdr["call_uuid"],
                cdr.get("caller"),
                cdr.get("callee"),
                cdr.get("direction"),
                cdr.get("started_at"),
                cdr.get("answered_at"),
                cdr.get("ended_at"),
                cdr.get("duration_sec"),
                cdr.get("billsec"),
                cdr.get("hangup_cause"),
                cdr.get("ivr_digit"),
                cdr.get("sip_disposition"),
                cdr.get("raw_json"),
            ),
        )

    def list_cdrs(self, limit: int) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM cdrs ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(row) for row in rows]

    def get_cdr(self, call_uuid: str) -> dict[str, Any] | None:
        rows = self._query("SELECT * FROM cdrs WHERE call_uuid = ?", (call_uuid,))
        return dict(rows[0]) if rows else None

    def insert_call_event(self, call_uuid: str, event_type: str, payload: dict[str, Any]) -> None:
        self._write(
            "INSERT INTO call_events (call_uuid, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
            (call_uuid, event_type, json.dumps(payload, ensure_ascii=False), utc_now()),
        )

    def list_call_events(self, call_uuid: str) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM call_events WHERE call_uuid = ? ORDER BY id",
            (call_uuid,),
        )
        items = []
        for row in rows:
            item = dict(row)
            item["payload"] = json.loads(item.pop("payload_json"))
            items.append(item)
        return items

    def enqueue_webhook(self, event_id: str, event_type: str, payload: dict[str, Any], max_attempts: int) -> None:
        now = utc_now()
        self._write(
            """INSERT OR IGNORE INTO webhook_outbox
               (event_id, event_type, payload_json, attempts, max_attempts, next_attempt_at, status, created_at, updated_at)
               VALUES (?, ?, ?, 0, ?, ?, 'pending', ?, ?)""",
            (event_id, event_type, json.dumps(payload, ensure_ascii=False), max_attempts, 0, now, now),
        )

    def due_webhooks(self, now_ts: float) -> list[dict[str, Any]]:
        rows = self._query(
            """SELECT * FROM webhook_outbox
               WHERE status = 'pending' AND next_attempt_at <= ?
               ORDER BY id LIMIT 20""",
            (now_ts,),
        )
        return [dict(row) for row in rows]

    def mark_webhook(
        self,
        event_id: str,
        *,
        attempts: int,
        status: str,
        next_attempt_at: float,
        code: int | None,
        error: str,
    ) -> None:
        self._write(
            """UPDATE webhook_outbox
               SET attempts = ?, status = ?, next_attempt_at = ?, last_status_code = ?, last_error = ?, updated_at = ?
               WHERE event_id = ?""",
            (attempts, status, next_attempt_at, code, error[:400], utc_now(), event_id),
        )

    def list_webhooks(self, limit: int) -> list[dict[str, Any]]:
        rows = self._query("SELECT * FROM webhook_outbox ORDER BY id DESC LIMIT ?", (limit,))
        items = []
        for row in rows:
            item = dict(row)
            item["payload"] = json.loads(item.pop("payload_json"))
            items.append(item)
        return items

    def list_audit(self, limit: int) -> list[dict[str, Any]]:
        return [dict(row) for row in self._query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))]

    def counts(self) -> dict[str, int]:
        with self._lock:
            def n(sql: str) -> int:
                return int(self.conn.execute(sql).fetchone()[0])

            return {
                "agents": n("SELECT COUNT(*) FROM agents"),
                "registered": n("SELECT COUNT(*) FROM agents WHERE registered = 1"),
                "busy": n("SELECT COUNT(*) FROM agents WHERE status = 'busy'"),
                "cdrs": n("SELECT COUNT(*) FROM cdrs"),
                "webhooks_pending": n("SELECT COUNT(*) FROM webhook_outbox WHERE status = 'pending'"),
                "webhooks_failed": n("SELECT COUNT(*) FROM webhook_outbox WHERE status = 'failed'"),
            }


def open_db() -> Database:
    path = settings.database_path
    parent = path.rsplit("/", 1)[0] if "/" in path else ""
    if parent:
        import os

        os.makedirs(parent, exist_ok=True)
    return Database(path)

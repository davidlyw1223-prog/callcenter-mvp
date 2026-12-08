"""Translate FreeSWITCH events into CDRs and keep directory/dialplan files in sync."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any

from .config import settings
from .db import Database
from .esl import EslClient
from .util import epoch_to_iso, utc_now
from .webhooks import WebhookDispatcher
from .xmlsync import media_or_tone, render_bundle, render_user, synthesize, write_text

log = logging.getLogger("telephony")

REG_USER = re.compile(r"User:\s+(\d+)@")
TONE_WELCOME = "tone_stream://%(400,200,660,880)"
TONE_INVALID = "tone_stream://%(200,100,440)"
TONE_BUSY = "tone_stream://%(250,100,480,620)"


class Telephony:
    def __init__(self, db: Database, esl: EslClient, hooks: WebhookDispatcher) -> None:
        self.db = db
        self.esl = esl
        self.hooks = hooks
        self.synced = False
        self._lock = threading.Lock()
        self._calls: dict[str, dict[str, Any]] = {}
        self._busy: dict[str, int] = {}
        self._answered: set[tuple[str, str]] = set()
        self._registered: set[str] = set()

    def start_poller(self) -> None:
        threading.Thread(target=self._poll_registrations, name="sofia-reg", daemon=True).start()

    def sync_config(self) -> str:
        agents = self.db.agents_with_secrets()
        directory = Path(settings.directory_dir)
        directory.mkdir(parents=True, exist_ok=True)
        keep: set[str] = set()
        for agent in agents:
            filename = f"{agent['extension']}.xml"
            write_text(directory / filename, render_user(agent))
            keep.add(filename)
        for path in directory.glob("*.xml"):
            if path.name not in keep:
                path.unlink()

        ivr = self.db.get_ivr()
        if ivr is None:
            raise RuntimeError("IVR menu is missing")
        sounds = Path(settings.sounds_dir)
        welcome = sounds / "welcome.wav"
        invalid = sounds / "invalid.wav"
        unavailable = sounds / "unavailable.wav"
        synthesize(ivr["welcome_text"], welcome)
        synthesize(ivr["invalid_text"], invalid)
        synthesize(ivr["unavailable_text"], unavailable)
        prefix = settings.ivr_sound_prefix.rstrip("/")
        welcome_ref = media_or_tone(welcome, TONE_WELCOME).replace(str(sounds), prefix) if welcome.exists() else TONE_WELCOME
        invalid_ref = f"{prefix}/invalid.wav" if invalid.exists() else TONE_INVALID
        unavailable_ref = f"{prefix}/unavailable.wav" if unavailable.exists() else TONE_BUSY
        if welcome.exists():
            welcome_ref = f"{prefix}/welcome.wav"

        queues = {str(item["id"]): item for item in self.db.list_queues()}
        by_option: dict[str, list[str]] = {}
        for option in ivr["options"]:
            if option["action"] == "queue":
                queue = queues.get(str(option["target"]))
                skill_id = int(queue["skill_id"]) if queue and queue.get("skill_id") is not None else -1
                by_option[option["digit"]] = self.db.agents_for_skill(skill_id) if skill_id > 0 else []
            else:
                by_option[option["digit"]] = [str(option["target"])]
        dialplan = render_bundle(
            ivr=ivr,
            extensions_by_option=by_option,
            welcome_file=welcome_ref,
            invalid_file=invalid_ref,
            unavailable_file=unavailable_ref,
        )
        write_text(Path(settings.dialplan_dir) / "50_cc_ivr.xml", dialplan)
        if not self.esl.connected:
            self.synced = False
            return "esl-down"
        result = self.esl.api("reloadxml")
        log.info("reloadxml: %s", result)
        if result.startswith("-ERR"):
            self.synced = False
            raise RuntimeError(result)
        self.synced = True
        return result

    def wait_and_sync(self) -> None:
        for _ in range(45):
            if self.esl.connected:
                try:
                    self.sync_config()
                    return
                except Exception:
                    log.exception("initial reloadxml failed")
            time.sleep(1)
        log.error("gave up waiting for FreeSWITCH to load the demo dialplan")

    def on_event(self, event: dict[str, str]) -> None:
        name = event.get("Event-Name", "")
        if name == "DTMF":
            call_uuid = event.get("Channel-Call-UUID") or event.get("Unique-ID") or ""
            digit = event.get("DTMF-Digit") or ""
            if call_uuid and digit:
                with self._lock:
                    state = self._calls.setdefault(call_uuid, {"uuid": call_uuid})
                    state["dtmf"] = state.get("dtmf", "") + digit
            return
        if name not in {
            "CHANNEL_CREATE",
            "CHANNEL_CALLSTATE",
            "CHANNEL_PROGRESS",
            "CHANNEL_PROGRESS_MEDIA",
            "CHANNEL_ANSWER",
            "CHANNEL_HANGUP_COMPLETE",
        }:
            return

        unique_id = event.get("Unique-ID") or ""
        call_uuid = event.get("Channel-Call-UUID") or unique_id
        # Originated B-legs (the WebRTC contact, often an mDNS user) are not CDRs.
        if event.get("variable_originating_leg_uuid"):
            if name == "CHANNEL_HANGUP_COMPLETE":
                with self._lock:
                    self._note_hangup_locked(unique_id)
            return
        is_aleg = unique_id == call_uuid
        with self._lock:
            state = self._calls.setdefault(call_uuid, {"uuid": call_uuid})
            if name == "CHANNEL_CREATE" and is_aleg:
                state.setdefault("caller", event.get("Caller-Caller-ID-Number") or "")
                state.setdefault("callee", event.get("Caller-Destination-Number") or "")
                state.setdefault("direction", event.get("Call-Direction") or "")
                state.setdefault("started_at", epoch_to_iso(event.get("Caller-Channel-Created-Time")) or utc_now())
            callee = event.get("Caller-Destination-Number") or ""
            if callee and not callee.startswith("ivr-opt-") and is_aleg:
                state["callee"] = callee
            if event.get("variable_ivr_digit"):
                state["ivr_digit"] = event["variable_ivr_digit"]

            if name in {"CHANNEL_PROGRESS", "CHANNEL_PROGRESS_MEDIA"} and is_aleg:
                self._emit_locked(state, "call.ringing")
            if name == "CHANNEL_CALLSTATE" and event.get("Channel-Call-State") == "RINGING":
                self._emit_locked(state, "call.ringing")
            if name == "CHANNEL_ANSWER":
                self._note_answer_locked(event)
                if is_aleg:
                    state["answered_at"] = epoch_to_iso(event.get("Caller-Channel-Answered-Time")) or utc_now()
                    self._emit_locked(state, "call.answer")
            if name == "CHANNEL_HANGUP_COMPLETE":
                self._note_hangup_locked(unique_id)
                if is_aleg and not state.get("hangup_sent"):
                    self._finish_locked(state, event)

    def originate_demo(self, destination: str, dtmf: str, hold_sec: float) -> dict[str, str]:
        raw = self.esl.api(
            "originate {origination_caller_id_number=1001,origination_caller_id_name=Demo,originate_timeout=25}"
            f"loopback/{destination}/default &park"
        )
        if not raw.startswith("+OK"):
            raise RuntimeError(raw)
        parts = raw.split()
        call_uuid = parts[1] if len(parts) > 1 else ""
        other = ""
        if dtmf and call_uuid:
            time.sleep(1.0)
            other = self.esl.api(f"uuid_getvar {call_uuid} other_loopback_leg_uuid")
            self.esl.api(f"uuid_send_dtmf {call_uuid} {dtmf}")
            if other and other not in {"_undef_", call_uuid} and not other.startswith("-ERR"):
                self.esl.api(f"uuid_send_dtmf {other} {dtmf}")
            time.sleep(hold_sec)
        killed = self.esl.api(f"uuid_kill {call_uuid}") if call_uuid else ""
        return {"uuid": call_uuid, "other_leg": other, "originate": raw, "kill": killed}

    def _emit_locked(self, state: dict[str, Any], event_type: str) -> None:
        flag = {
            "call.ringing": "ringing_sent",
            "call.answer": "answer_sent",
            "call.hangup": "hangup_sent",
        }[event_type]
        if state.get(flag):
            return
        state[flag] = True
        call = self._call_payload(state)
        if event_type == "call.hangup":
            call["hangup_cause"] = state.get("hangup_cause")
            call["duration_sec"] = state.get("duration_sec")
            call["billsec"] = state.get("billsec")
            call["sip_disposition"] = state.get("sip_disposition")
        self.hooks.emit(event_type, call)

    def _finish_locked(self, state: dict[str, Any], event: dict[str, str]) -> None:
        state["hangup_cause"] = event.get("Hangup-Cause") or ""
        state["duration_sec"] = _int(event.get("variable_duration"))
        state["billsec"] = _int(event.get("variable_billsec"))
        state["sip_disposition"] = event.get("variable_sip_hangup_disposition") or ""
        state["ended_at"] = epoch_to_iso(event.get("Caller-Channel-Hangup-Time")) or utc_now()
        if not state.get("answered_at"):
            answered = epoch_to_iso(event.get("Caller-Channel-Answered-Time"))
            if answered:
                state["answered_at"] = answered
        if event.get("variable_ivr_digit"):
            state["ivr_digit"] = event["variable_ivr_digit"]
        self._emit_locked(state, "call.hangup")
        cdr = {
            "call_uuid": state["uuid"],
            "caller": state.get("caller"),
            "callee": state.get("callee"),
            "direction": state.get("direction"),
            "started_at": state.get("started_at"),
            "answered_at": state.get("answered_at"),
            "ended_at": state.get("ended_at"),
            "duration_sec": state.get("duration_sec"),
            "billsec": state.get("billsec"),
            "hangup_cause": state.get("hangup_cause"),
            "ivr_digit": state.get("ivr_digit") or state.get("dtmf") or "",
            "sip_disposition": state.get("sip_disposition"),
            "raw_json": json.dumps(
                {
                    "caller": state.get("caller"),
                    "callee": state.get("callee"),
                    "hangup_cause": state.get("hangup_cause"),
                    "ivr_digit": state.get("ivr_digit") or state.get("dtmf") or "",
                    "sip_disposition": state.get("sip_disposition"),
                },
                ensure_ascii=False,
            ),
        }
        self.db.insert_cdr(cdr)
        log.info(
            "cdr %s %s -> %s %s",
            state.get("uuid"),
            state.get("caller"),
            state.get("callee"),
            state.get("hangup_cause"),
        )

    def _call_payload(self, state: dict[str, Any]) -> dict[str, Any]:
        return {
            "uuid": state.get("uuid"),
            "caller": state.get("caller"),
            "callee": state.get("callee"),
            "direction": state.get("direction"),
            "ivr_digit": state.get("ivr_digit") or state.get("dtmf") or "",
        }

    def _note_answer_locked(self, event: dict[str, str]) -> None:
        leg = event.get("Unique-ID") or ""
        for ext in _agent_numbers(event):
            key = (leg, ext)
            if key in self._answered:
                continue
            self._answered.add(key)
            self._busy[ext] = self._busy.get(ext, 0) + 1
        self._push_presence_locked()

    def _note_hangup_locked(self, unique_id: str) -> None:
        if not unique_id:
            return
        for leg, ext in list(self._answered):
            if leg == unique_id:
                self._answered.discard((leg, ext))
                self._busy[ext] = max(0, self._busy.get(ext, 0) - 1)
        self._push_presence_locked()

    def _push_presence_locked(self) -> None:
        busy = {ext: count for ext, count in self._busy.items() if count > 0}
        self.db.apply_presence(set(self._registered), busy)

    def _poll_registrations(self) -> None:
        while True:
            time.sleep(3)
            if not self.esl.connected:
                continue
            try:
                text = self.esl.api("sofia status profile internal reg")
            except Exception as exc:  # noqa: BLE001
                log.debug("registration poll skipped: %s", exc)
                continue
            found = set(REG_USER.findall(text))
            with self._lock:
                self._registered = found
                self._push_presence_locked()


def _int(raw: str | None) -> int:
    try:
        return int(raw or 0)
    except ValueError:
        return 0


def _agent_numbers(event: dict[str, str]) -> list[str]:
    values = [
        event.get("Caller-Caller-ID-Number") or "",
        event.get("Caller-Destination-Number") or "",
        event.get("Caller-Callee-ID-Number") or "",
    ]
    found: list[str] = []
    for value in values:
        if re.fullmatch(r"10\d\d", value) and value not in found:
            found.append(value)
    return found

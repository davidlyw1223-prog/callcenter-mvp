"""Minimal inbound FreeSWITCH ESL client.

The inbound protocol is a stream of header blocks, optionally followed by a
body of Content-Length bytes. Events and command replies share that stream,
so one thread reads and command senders wait on a queue.
"""

from __future__ import annotations

import logging
import queue
import socket
import threading
import time
import urllib.parse
from collections.abc import Callable

log = logging.getLogger("esl")

EventHandler = Callable[[dict[str, str]], None]


def parse_headers(blob: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for line in blob.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        parsed[key.strip()] = urllib.parse.unquote(value.strip())
    return parsed


class EslClient:
    def __init__(self, host: str, port: int, password: str, on_event: EventHandler) -> None:
        self.host = host
        self.port = port
        self.password = password
        self.on_event = on_event
        self.connected = False
        self._stop = threading.Event()
        self._send_lock = threading.Lock()
        self._reply_q: queue.Queue[tuple[dict[str, str], bytes]] = queue.Queue()
        self._sock: socket.socket | None = None
        self._file = None

    def start(self) -> None:
        threading.Thread(target=self._run, name="esl", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._connect_once()
            except Exception as exc:  # noqa: BLE001 — reconnect loop
                self.connected = False
                log.warning("ESL disconnected: %s", exc)
                time.sleep(2)

    def _connect_once(self) -> None:
        sock = socket.create_connection((self.host, self.port), timeout=5)
        sock.settimeout(None)
        self._sock = sock
        self._file = sock.makefile("rb")
        headers, _ = self._read_frame()
        if "auth/request" not in headers.get("Content-Type", ""):
            raise RuntimeError(f"unexpected ESL greeting: {headers}")
        self._write(f"auth {self.password}\n\n")
        headers, _ = self._read_frame()
        reply = headers.get("Reply-Text", "")
        if not reply.startswith("+OK"):
            raise RuntimeError(f"ESL auth failed: {reply}")
        self.connected = True
        log.info("ESL authenticated to %s:%s", self.host, self.port)
        reader = threading.Thread(target=self._read_loop, name="esl-read", daemon=True)
        reader.start()
        self.command(
            "event plain CHANNEL_CREATE CHANNEL_CALLSTATE CHANNEL_PROGRESS "
            "CHANNEL_PROGRESS_MEDIA CHANNEL_ANSWER CHANNEL_HANGUP_COMPLETE DTMF CUSTOM"
        )
        reader.join()
        self.connected = False

    def _read_loop(self) -> None:
        try:
            while not self._stop.is_set():
                headers, body = self._read_frame()
                ctype = headers.get("Content-Type", "")
                if ctype.startswith("text/event-plain") or ctype.startswith("text/event-json"):
                    event = parse_headers(body.decode("utf-8", "replace"))
                    try:
                        self.on_event(event)
                    except Exception:
                        log.exception("event handler failed")
                else:
                    self._reply_q.put((headers, body))
        except Exception as exc:  # noqa: BLE001
            log.info("ESL reader stopped: %s", exc)
            self.connected = False
            try:
                if self._sock is not None:
                    self._sock.close()
            except OSError:
                pass

    def _write(self, payload: str) -> None:
        if self._sock is None:
            raise RuntimeError("ESL socket is closed")
        self._sock.sendall(payload.encode())

    def _read_frame(self) -> tuple[dict[str, str], bytes]:
        assert self._file is not None
        headers: dict[str, str] = {}
        while True:
            line = self._file.readline()
            if line in (b"", b"\n", b"\r\n"):
                break
            text = line.decode("utf-8", "replace").strip()
            if ":" in text:
                key, value = text.split(":", 1)
                headers[key.strip()] = value.strip()
        length = int(headers.get("Content-Length", "0") or "0")
        body = self._file.read(length) if length else b""
        return headers, body

    def command(self, cmd: str, timeout: float = 45) -> tuple[dict[str, str], bytes]:
        if not self.connected and not cmd.startswith("event "):
            # `event` is sent immediately after the reader starts, when connected
            # is already true. Other callers must wait until the link is up.
            raise RuntimeError("ESL is not connected")
        with self._send_lock:
            while True:
                try:
                    self._reply_q.get_nowait()
                except queue.Empty:
                    break
            self._write(cmd.strip() + "\n\n")
            try:
                return self._reply_q.get(timeout=timeout)
            except queue.Empty as exc:
                raise TimeoutError(cmd) from exc

    def api(self, cmd: str, timeout: float = 45) -> str:
        _headers, body = self.command("api " + cmd, timeout=timeout)
        return body.decode("utf-8", "replace").strip()

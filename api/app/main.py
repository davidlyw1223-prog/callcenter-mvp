"""Admin API, softphone assets, and FreeSWITCH sync."""

from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import settings
from .db import Database, open_db
from .esl import EslClient
from .phase2.catalog import catalog
from .telephony import Telephony
from .util import mask_number
from .webhooks import WebhookDispatcher

log = logging.getLogger("api")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

STATIC = Path(__file__).resolve().parent.parent / "static"
EXT_RE = re.compile(r"^10\d\d$")
IVR_EXT_RE = re.compile(r"^\d{3,5}$")
DTMF_RE = re.compile(r"^[0-9*#]{1,8}$")

db: Database = open_db()
hooks = WebhookDispatcher(db)
esl = EslClient(settings.esl_host, settings.esl_port, settings.esl_password, on_event=lambda event: telephony.on_event(event))
telephony = Telephony(db, esl, hooks)
# esl is constructed with a lambda that closes over telephony before assignment.
# Rebind the handler now that telephony exists.
esl.on_event = telephony.on_event

app = FastAPI(title="Call Center MVP", version="0.1.0")
app.mount("/assets", StaticFiles(directory=STATIC), name="assets")


class AgentIn(BaseModel):
    extension: str
    display_name: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=4, max_length=64)
    skill_id: int | None = None


class AgentPatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=40)
    password: str | None = Field(default=None, min_length=4, max_length=64)
    skill_id: int | None = None
    status: Literal["idle", "break", "offline"] | None = None


class SkillIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    description: str = ""


class QueueIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    skill_id: int | None = None
    timeout_sec: int = Field(default=25, ge=5, le=120)


class IvrOption(BaseModel):
    digit: str = Field(pattern=r"^[0-9]$")
    label: str = Field(min_length=1, max_length=40)
    action: Literal["queue", "extension"]
    target: str


class IvrIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    extension: str
    welcome_text: str = Field(min_length=1, max_length=200)
    invalid_text: str = Field(min_length=1, max_length=200)
    unavailable_text: str = Field(min_length=1, max_length=200)
    options: list[IvrOption] = Field(min_length=1, max_length=10)


class OriginateIn(BaseModel):
    destination: str
    dtmf: str = ""
    hold_sec: float = Field(default=2, ge=0, le=15)


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    expected = settings.admin_token
    if not expected:
        return
    if x_admin_token != expected:
        raise HTTPException(status_code=401, detail="管理口令不正确")


def _sync_result() -> str:
    try:
        return telephony.sync_config()
    except Exception as exc:  # noqa: BLE001
        log.exception("sync failed")
        return f"error: {exc}"


def _public_cdr(row: dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["caller"] = mask_number(item.get("caller"))
    item["callee"] = mask_number(item.get("callee"))
    raw = item.pop("raw_json", None)
    if raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {}
        parsed["caller"] = mask_number(parsed.get("caller"))
        parsed["callee"] = mask_number(parsed.get("callee"))
        item["raw"] = parsed
    return item


@app.on_event("startup")
def startup() -> None:
    db.seed()
    esl.start()
    hooks.start()
    telephony.start_poller()
    threading.Thread(target=telephony.wait_and_sync, name="fs-sync", daemon=True).start()


@app.get("/")
def admin_page() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/softphone")
def softphone_page() -> FileResponse:
    return FileResponse(STATIC / "softphone.html")


@app.get("/api/health")
def health() -> dict[str, Any]:
    up = esl.connected
    ready = up and telephony.synced
    return {
        "status": "ok" if ready else "degraded",
        "freeswitch": "up" if up else "down",
        "synced": telephony.synced,
        "db": "ok",
        "version": "0.1.0",
        "webhook_url": settings.webhook_url,
    }


@app.get("/api/public-config")
def public_config() -> dict[str, Any]:
    """Demo softphone bootstrap. Bind the API to localhost; this includes SIP passwords."""
    agents = []
    skills = {item["id"]: item["name"] for item in db.list_skills()}
    for agent in db.agents_with_secrets():
        agents.append(
            {
                "extension": agent["extension"],
                "display_name": agent["display_name"],
                "password": agent["password"],
                "skill": skills.get(agent["skill_id"], ""),
            }
        )
    ivr = db.get_ivr()
    return {
        "wss_url": settings.public_wss_url,
        "ws_url": settings.public_ws_url,
        "domain": settings.sip_domain,
        "ivr_extension": ivr["extension"] if ivr else settings.ivr_extension,
        "echo_extension": "9196",
        "agents": agents,
    }


@app.get("/api/dev/server.crt")
def server_cert() -> FileResponse:
    path = Path(settings.certs_dir) / "server.crt"
    if not path.exists():
        raise HTTPException(status_code=404, detail="证书还没有生成")
    return FileResponse(path, media_type="application/x-pem-file", filename="server.crt")


@app.get("/api/status", dependencies=[Depends(require_admin)])
def status() -> dict[str, Any]:
    body = db.counts()
    body["freeswitch"] = "up" if esl.connected else "down"
    body["synced"] = telephony.synced
    return body


@app.get("/api/agents", dependencies=[Depends(require_admin)])
def list_agents() -> dict[str, Any]:
    return {"agents": db.list_agents()}


@app.post("/api/agents", dependencies=[Depends(require_admin)])
def create_agent(body: AgentIn) -> dict[str, Any]:
    if not EXT_RE.fullmatch(body.extension):
        raise HTTPException(status_code=400, detail="分机必须是 1000–1099")
    if db.get_agent(body.extension):
        raise HTTPException(status_code=409, detail="分机已存在")
    _check_skill(body.skill_id)
    db.create_agent(body.extension, body.display_name.strip(), body.password, body.skill_id)
    return {"ok": True, "reload": _sync_result()}


@app.patch("/api/agents/{extension}", dependencies=[Depends(require_admin)])
def update_agent(extension: str, body: AgentPatch) -> dict[str, Any]:
    if db.get_agent(extension) is None:
        raise HTTPException(status_code=404, detail="分机不存在")
    if "skill_id" in body.model_fields_set:
        _check_skill(body.skill_id)
    db.update_agent(
        extension,
        body.display_name.strip() if body.display_name else None,
        body.password,
        body.skill_id,
        "skill_id" in body.model_fields_set,
        body.status,
    )
    return {"ok": True, "reload": _sync_result()}


@app.delete("/api/agents/{extension}", dependencies=[Depends(require_admin)])
def delete_agent(extension: str) -> dict[str, Any]:
    if db.get_agent(extension) is None:
        raise HTTPException(status_code=404, detail="分机不存在")
    db.delete_agent(extension)
    return {"ok": True, "reload": _sync_result()}


@app.get("/api/skills", dependencies=[Depends(require_admin)])
def list_skills() -> dict[str, Any]:
    return {"skills": db.list_skills()}


@app.post("/api/skills", dependencies=[Depends(require_admin)])
def create_skill(body: SkillIn) -> dict[str, Any]:
    try:
        skill = db.add_skill(body.name.strip(), body.description.strip())
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=409, detail="技能组名称重复") from exc
    return skill


@app.get("/api/queues", dependencies=[Depends(require_admin)])
def list_queues() -> dict[str, Any]:
    return {"queues": db.list_queues()}


@app.post("/api/queues", dependencies=[Depends(require_admin)])
def create_queue(body: QueueIn) -> dict[str, Any]:
    _check_skill(body.skill_id)
    try:
        queue = db.add_queue(body.name.strip(), body.skill_id, body.timeout_sec)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=409, detail="队列名称重复") from exc
    return {"queue": queue, "reload": _sync_result()}


@app.get("/api/ivr", dependencies=[Depends(require_admin)])
def get_ivr() -> dict[str, Any]:
    ivr = db.get_ivr()
    if ivr is None:
        raise HTTPException(status_code=404, detail="没有 IVR")
    return ivr


@app.put("/api/ivr", dependencies=[Depends(require_admin)])
def put_ivr(body: IvrIn) -> dict[str, Any]:
    if not IVR_EXT_RE.fullmatch(body.extension):
        raise HTTPException(status_code=400, detail="IVR 分机需要 3 到 5 位数字")
    if EXT_RE.fullmatch(body.extension) or body.extension == "9196":
        raise HTTPException(status_code=400, detail="IVR 分机不能占用坐席号段或 9196")
    digits = [item.digit for item in body.options]
    if len(digits) != len(set(digits)):
        raise HTTPException(status_code=400, detail="按键重复")
    queues = {str(item["id"]): item for item in db.list_queues()}
    options = []
    for item in body.options:
        if item.action == "queue" and item.target not in queues:
            raise HTTPException(status_code=400, detail=f"队列不存在: {item.target}")
        if item.action == "extension" and not IVR_EXT_RE.fullmatch(item.target):
            raise HTTPException(status_code=400, detail="转接目标必须是数字分机")
        options.append(item.model_dump())
    db.save_ivr(
        body.name.strip(),
        body.extension,
        body.welcome_text.strip(),
        body.invalid_text.strip(),
        body.unavailable_text.strip(),
        options,
    )
    return {"ok": True, "reload": _sync_result()}


@app.get("/api/cdrs", dependencies=[Depends(require_admin)])
def list_cdrs(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, Any]:
    return {"cdrs": [_public_cdr(row) for row in db.list_cdrs(limit)]}


@app.get("/api/cdrs/{call_uuid}", dependencies=[Depends(require_admin)])
def get_cdr(call_uuid: str) -> dict[str, Any]:
    row = db.get_cdr(call_uuid)
    if row is None:
        raise HTTPException(status_code=404, detail="没有这通通话")
    return {"cdr": _public_cdr(row), "events": db.list_call_events(call_uuid)}


@app.get("/api/webhooks", dependencies=[Depends(require_admin)])
def list_webhooks(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, Any]:
    return {"deliveries": db.list_webhooks(limit), "url": settings.webhook_url}


@app.post("/api/webhooks/test", dependencies=[Depends(require_admin)])
def test_webhook() -> dict[str, Any]:
    event_id = hooks.emit(
        "call.test",
        {"uuid": "test", "caller": "1001", "callee": "9100", "direction": "test", "ivr_digit": ""},
    )
    return {"ok": True, "event_id": event_id}


@app.get("/api/audit", dependencies=[Depends(require_admin)])
def list_audit(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, Any]:
    return {"audit": db.list_audit(limit)}


@app.get("/api/phase2", dependencies=[Depends(require_admin)])
def phase2() -> dict[str, Any]:
    return {"items": catalog()}


@app.post("/api/demo/originate", dependencies=[Depends(require_admin)])
def originate(body: OriginateIn) -> dict[str, Any]:
    if not IVR_EXT_RE.fullmatch(body.destination):
        raise HTTPException(status_code=400, detail="destination 只能是 3–5 位分机，避免误拨外线")
    if body.dtmf and not DTMF_RE.fullmatch(body.dtmf):
        raise HTTPException(status_code=400, detail="dtmf 只接受 0-9 * #")
    if not esl.connected:
        raise HTTPException(status_code=503, detail="FreeSWITCH ESL 未连接")
    try:
        result = telephony.originate_demo(body.destination, body.dtmf, body.hold_sec)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"ok": True, **result}


def _check_skill(skill_id: int | None) -> None:
    if skill_id is None:
        return
    known = {item["id"] for item in db.list_skills()}
    if skill_id not in known:
        raise HTTPException(status_code=400, detail="技能组不存在")

"""Environment-driven settings. Defaults match docker-compose.yml."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value


@dataclass(frozen=True)
class Settings:
    esl_host: str = _env("FS_ESL_HOST", "127.0.0.1")
    esl_port: int = int(_env("FS_ESL_PORT", "8021"))
    esl_password: str = _env("FS_ESL_PASSWORD", "demoEsLpass")
    webhook_url: str = _env("WEBHOOK_URL", "http://127.0.0.1:8090/events")
    webhook_max_attempts: int = int(_env("WEBHOOK_MAX_ATTEMPTS", "4"))
    admin_token: str = _env("ADMIN_TOKEN", "demo-admin-token")
    database_path: str = _env("DATABASE_PATH", "/data/callcenter.db")
    directory_dir: str = _env("FS_DIRECTORY_DIR", "/fs/directory")
    dialplan_dir: str = _env("FS_DIALPLAN_DIR", "/fs/dialplan")
    sounds_dir: str = _env("FS_SOUNDS_DIR", "/fs/sounds")
    certs_dir: str = _env("CERTS_DIR", "/certs")
    public_wss_url: str = _env("PUBLIC_WSS_URL", "wss://127.0.0.1:7443")
    public_ws_url: str = _env("PUBLIC_WS_URL", "ws://127.0.0.1:5066")
    sip_domain: str = _env("SIP_DOMAIN", "localhost")
    seed_password_1001: str = _env("SEED_PASSWORD_1001", "agent1001")
    seed_password_1002: str = _env("SEED_PASSWORD_1002", "agent1002")
    ivr_extension: str = _env("IVR_EXTENSION", "9100")
    ivr_sound_prefix: str = _env("IVR_SOUND_PREFIX", "/var/lib/cc/ivr")


settings = Settings()

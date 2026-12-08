"""Typed stubs for capabilities that need carrier, customer, or SLA contracts.

Import these when a later phase grows the demo. Calling them raises
Phase2Unavailable. They do not open trunks, decrypt numbers, or send SMS.
"""

from __future__ import annotations

from dataclasses import dataclass


class Phase2Unavailable(NotImplementedError):
    def __init__(self, module: str, reason: str) -> None:
        self.module = module
        self.reason = reason
        super().__init__(f"{module}: {reason}")


@dataclass(frozen=True)
class OutboundRequest:
    caller: str
    callee: str
    line_id: str | None = None
    cli: str | None = None


class PstnTrunk:
    """固话 / 400 / 95 trunk. Requires a real gateway on the external SIP profile."""

    def originate(self, request: OutboundRequest) -> str:
        raise Phase2Unavailable(
            "PstnTrunk",
            "MVP 没有运营商中继。外呼 7 位以上号码会在拨号计划里以 NO_ROUTE_DESTINATION 挂断。",
        )


class HelioTransfer:
    """400 通话在本系统与合力之间互转。需要双方 SIP 或号码桥接约定。"""

    def transfer(self, call_uuid: str, target: str) -> None:
        raise Phase2Unavailable(
            "HelioTransfer",
            "双供应商 400 互转未实现。本地盲转只覆盖已注册分机。",
        )


class FlashSmsClient:
    """得物闪信。需要甲方接口文档，不在本地演示范围。"""

    def send(self, mobile_cipher: str, template_id: str) -> str:
        raise Phase2Unavailable("FlashSmsClient", "未对接得物闪信供应商。")


class NumberDecryptor:
    """加密号码先解密再外呼。需要甲方解密接口，MVP 不保存明文手机号流程。"""

    def decrypt(self, ciphertext: str) -> str:
        raise Phase2Unavailable("NumberDecryptor", "未对接加密号码解密接口。")


class VoiceStreamFork:
    """把通话音频转发到算法平台的 WebSocket。"""

    def start(self, call_uuid: str, ws_url: str) -> None:
        raise Phase2Unavailable("VoiceStreamFork", "未实现语音流 WebSocket 推送。")


class OutboundPolicy:
    """时段、重拨、盲区、按线路标识选中继。"""

    def allow(self, request: OutboundRequest, business: str) -> bool:
        raise Phase2Unavailable("OutboundPolicy", "外呼策略引擎未实现。")


class PredictiveDialer:
    """批量智能外呼任务。"""

    def submit(self, campaign_id: str, numbers: list[str]) -> str:
        raise Phase2Unavailable("PredictiveDialer", "智能外呼任务未实现。")


class AlertSink:
    """飞书或钉钉预警。渠道在需求单和部署表里不一致，Phase 2 再定。"""

    def notify(self, channel: str, text: str) -> None:
        raise Phase2Unavailable("AlertSink", "未对接飞书或钉钉机器人。")


class RecordingArchive:
    """录音 6 个月在线、超期转存 1 年。"""

    def lookup(self, call_uuid: str) -> str:
        raise Phase2Unavailable("RecordingArchive", "MVP 不录音。")


class LicensePool:
    """并发与账号 1:2，以及迁出空闲登录。计费口径待商务确认。"""

    def checkout(self, extension: str) -> bool:
        raise Phase2Unavailable("LicensePool", "没有并发许可证池。")


class HaController:
    """异地多活、RTO/RPO、月度 99.99%。单进程演示不能证明这些指标。"""

    def status(self) -> dict[str, str]:
        raise Phase2Unavailable("HaController", "单节点 Docker 演示，没有多活和灾备切换。")

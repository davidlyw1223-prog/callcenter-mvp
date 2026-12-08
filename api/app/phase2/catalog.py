"""Roadmap entries shown in the admin UI. Wording matches README section 8."""

from __future__ import annotations

ITEMS: list[dict[str, str]] = [
    {
        "id": "softphone",
        "mvp_status": "partial",
        "theme": "软电话条",
        "requirement": "接听、挂断、保持、静音、转接、转调查；双系统 400 互转",
        "mvp": "浏览器电话条支持注册、呼叫、接听、挂断、保持、静音，以及本机盲转。转调查和合力互转不做。",
        "module": "static/softphone.js",
    },
    {
        "id": "ivr",
        "mvp_status": "partial",
        "theme": "内呼 IVR",
        "requirement": "IVR 轨迹可配置；调用得物接口分支；白名单和比例灰度",
        "mvp": "分机 9100 按 1/2 转到技能组，欢迎语可在管理台修改并重写拨号计划。没有外部接口分支、白名单或灰度。",
        "module": "app.xmlsync",
    },
    {
        "id": "agents",
        "mvp_status": "partial",
        "theme": "客服账号与技能组",
        "requirement": "账号增删改、状态、技能组、业务隔离、并发:账号 1:2、迁出无效登录",
        "mvp": "可以新增坐席、技能组和顺振队列。状态来自注册和通话。没有许可证比例和 30 分钟自动迁出。",
        "module": "app.main",
    },
    {
        "id": "events",
        "mvp_status": "partial",
        "theme": "结果回传",
        "requirement": "响铃、应答、挂断、话单、SIP 结果码、排队、IVR 轨迹、语音流、回调重试",
        "mvp": "ESL 发出 call.ringing / call.answer / call.hangup，话单落 SQLite，回调失败按 2s/5s/15s 重试。没有结果码字典、排队推送和语音流。",
        "module": "app.webhooks",
    },
    {
        "id": "reports",
        "mvp_status": "out",
        "theme": "实时监控及报表",
        "requirement": "接通率、20 秒服务水平、报表导出、录音 6 个月 + 转存 1 年、飞书预警",
        "mvp": "只有健康检查、坐席状态和最近话单。",
        "module": "app.phase2.interfaces.RecordingArchive",
    },
    {
        "id": "pstn",
        "mvp_status": "out",
        "theme": "线路、号码资源、呼叫控制",
        "requirement": "固话/400/95、号码池、单号码并发、时段重拨、盲区、线路标识、闪信",
        "mvp": "external SIP profile 已停用。拨 7 位以上号码播放忙音后以 NO_ROUTE_DESTINATION 挂断。",
        "module": "app.phase2.interfaces.PstnTrunk",
    },
    {
        "id": "helio",
        "mvp_status": "out",
        "theme": "双供应商互转",
        "requirement": "与合力长期共存，400 通话互相转接",
        "mvp": "没有第二套电话系统，也没有 400 中继。",
        "module": "app.phase2.interfaces.HelioTransfer",
    },
    {
        "id": "privacy",
        "mvp_status": "partial",
        "theme": "数据安全",
        "requirement": "ISO27001、等保三级、加密号码解密、后台脱敏、合规问卷",
        "mvp": "管理接口对 7 位以上号码做简单脱敏。没有解密外呼，也没有资质材料。",
        "module": "app.phase2.interfaces.NumberDecryptor",
    },
    {
        "id": "ha",
        "mvp_status": "out",
        "theme": "SLA 与部署",
        "requirement": "阿里云、K8s、异地多活、月度 99.99%、RTO≤10 分钟、RPO≤5 分钟、第三方 SLA 报告",
        "mvp": "一台 Linux 上的 Docker Compose，host 网络，单进程。不能用来证明可用性或并发 ≥1000。",
        "module": "app.phase2.interfaces.HaController",
    },
    {
        "id": "detect",
        "mvp_status": "out",
        "theme": "号码检测与线路检测",
        "requirement": "空号关机回传、外呼线路异常预警",
        "mvp": "没有线路可检测。",
        "module": "app.phase2.interfaces.AlertSink",
    },
]


def catalog() -> list[dict[str, str]]:
    return list(ITEMS)

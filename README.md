# 自建呼叫中心演示（Call Center MVP）

一台 Linux 上用 `docker compose up --build` 拉起的本地演示：FreeSWITCH 提供 SIP / WebRTC，浏览器软电话可以注册、通话，管理台可以维护坐席和 IVR，后端把挂断写成话单并回调。

这不是得物需求单里的生产 CCaaS。没有 400/95 中继，没有合力互转，也没有 99.99% 或多活。拨打真实手机号会失败，这是故意的。

## 5 分钟演示

在 Linux 上，浏览器和 Docker 在同一台机器：

```bash
docker compose up --build -d
./scripts/demo-check.sh
```

`demo-check.sh` 会等 FreeSWITCH 就绪，创建再删除一个坐席，然后用 ESL 把一通呼叫打进 IVR `9100`、发送按键 `1`，并确认话单和 `call.hangup` 回调都到了。

手动路径：

1. 打开 <https://127.0.0.1:7443> ，接受自签证书。页面本身会失败（FreeSWITCH 不提供网页），证书例外留下即可。
2. 打开 <http://127.0.0.1:8080/softphone> 。左右两侧分别是分机 `1001` / `agent1001`（销售）和 `1002` / `agent1002`（售后）。选 **WSS**，点注册。
3. `1001` 拨 `9196` 听回声，再挂断。或拨 `1002`，在右侧点接听，试保持、静音、挂断。
4. `1001` 拨 `9100`，听到欢迎语后按 `1`（销售）或 `2`（售后）。
5. 打开 <http://127.0.0.1:8080> （口令 `demo-admin-token`）看话单。打开 <http://127.0.0.1:8090> 看回调里的 `call.hangup`。
6. 管理台的 Phase 2 页对应下面的缺口，不要把它讲成已经交付。

管理台默认口令、ESL 口令和坐席密码都在 `.env.example`。不复制 `.env` 也能启动，Compose 使用同一组默认值。

## 架构

```mermaid
flowchart LR
  subgraph browser [Browser on this machine]
    SP[Softphone]
    AD[Admin]
  end
  API["API 127.0.0.1:8080"]
  FS["FreeSWITCH WSS 7443 / SIP 5060"]
  DB[(SQLite)]
  SINK["Webhook sink 8090"]
  SP -->|"SIP over WSS"| FS
  AD -->|HTTP| API
  SP -->|HTTP| API
  FS -->|"ESL 127.0.0.1:8021"| API
  API --> DB
  API -->|"directory + dialplan XML"| FS
  API -->|"call.ringing / answer / hangup"| SINK
```

`cert-init` 先写自签证书，FreeSWITCH 再启动。API 连上 ESL 后把坐席和 IVR 写成 XML，执行 `reloadxml`。

## 技术选择

| 选择 | 原因 |
|---|---|
| FreeSWITCH 1.10 + ESL | 开源，vanilla 配置里已经有 WSS `:7443` 和分机 `1000–1019`。演示在这份配置上打补丁，而不是另写一套拨号计划内核。 |
| 宿主网络，绑定 `127.0.0.1` | 浏览器 ICE 要能把 RTP 送到交换机。Docker 转发大段 UDP 经常把媒体弄断。宿主网络下 `127.0.0.1` 就是本机。ESL 只听回环地址。 |
| Python 3.12 + FastAPI + SQLite | 一个进程同时提供管理台、软电话静态页、REST、ESL 和回调。没有额外数据库。SQLite 只适合这台演示机。 |
| 原生 HTML + JsSIP 3.10.1 | 不需要前端构建。JsSIP 是 MIT。文件在 `api/static/vendor/jssip.min.js`。 |
| 回调接收容器 | 本地替身，代替章鱼工作台或工单系统，方便看见挂断事件。 |

上游 FreeSWITCH 镜像是 busybox，没有 openssl。证书由 API 镜像里的 `python -m app.gencert` 生成，SAN 只有 `DNS:localhost` 和 `IP:127.0.0.1`。

## 启动

需要 Docker Compose v2 和 Linux 宿主网络。Mac / Windows 的 Docker Desktop 里，宿主网络属于 Linux 虚拟机，电脑上的浏览器访问不了虚拟机里的 `127.0.0.1`。请在 Linux 上演示，或把浏览器开在那台 Linux 里。

```bash
docker compose up --build -d
docker compose ps
curl -s http://127.0.0.1:8080/api/health
```

健康检查返回 `"freeswitch": "up"` 且 `"synced": true` 后，IVR 才可用。第一次启动要编译语音提示，可能要一分钟。

覆盖默认值：

```bash
cp .env.example .env
# 改完再
docker compose up -d
```

常用地址：

| 地址 | 作用 |
|---|---|
| http://127.0.0.1:8080 | 管理台 |
| http://127.0.0.1:8080/softphone | 双软电话 |
| http://127.0.0.1:8080/api/health | 健康检查，无需口令 |
| http://127.0.0.1:8080/api/dev/server.crt | 下载自签证书 |
| https://127.0.0.1:7443 | WSS。先在这里信任证书 |
| ws://127.0.0.1:5066 | 明文 SIP over WS，仅本机，软电话里可切换 |
| http://127.0.0.1:8090 | 回调接收页 |
| 127.0.0.1:8021 | ESL，仅回环，口令 `demoEsLpass` |
| 127.0.0.1:5060 | SIP UDP/TCP，仅回环 |

`external` SIP profile 被改名为 `external.xml.noload`，不会监听公网，也没有网关。Phase 2 中继样例在 `freeswitch/phase2/external-gateway.xml.sample`，不会被加载。

## 证书

证书是演示用自签证书，私钥在 Docker volume `fs-tls` 里，不进 git。

Chrome / Edge：打开 `https://127.0.0.1:7443` → 高级 → 继续访问。然后再回软电话点注册。

如果注册成功但没有声音，Chrome 会把本机 ICE 地址隐藏成 `.local`。FreeSWITCH 解不了这个名字。在该浏览器配置里关闭 “Anonymize local IPs exposed by WebRTC”，或启动时加：

```bash
google-chrome --disable-features=WebRtcHideLocalIpsWithMdns \
  --ignore-certificate-errors \
  --use-fake-ui-for-media-stream \
  --use-fake-device-for-media-stream
```

后两个参数只在自动测试、没有麦克风时使用。

换一台机器访问时，把 `SIP_BIND_IP`、`EXTERNAL_RTP_IP`、`EXTERNAL_SIP_IP` 设成那台机器的可达地址，并重新生成证书（`FORCE_CERT=1` 后删掉 volume `fs-tls` 再 up）。默认绑定回环地址，是为了不把这套弱口令 SIP 暴露到网卡上。

## 软电话

- 注册、呼叫、接听、挂断、保持、静音、通话中 DTMF。
- **转接** 调用 JsSIP `session.refer()`，只对已注册的本机分机做盲转。代码里标了 TODO：出席转接、转调查，以及和合力的 400 互转都未做。
- 保持依赖 FreeSWITCH 对 SIP re-INVITE 的处理，等待音是 `tone_stream`，不是音乐文件。
- 同一页两个电话条用的是两个 JsSIP UA。戴耳机，避免回声。

## IVR 和拨号计划

管理台保存 IVR 后，API 会：

1. 用 espeak-ng（`cmn`）生成 8 kHz wav，放到 FreeSWITCH 的 `/var/lib/cc/ivr/`。
2. 重写 `dialplan/default/50_cc_ivr.xml`。
3. 为每个坐席重写 `directory/default/<ext>.xml`。
4. ESL `reloadxml`。

默认入口是 **9100**（不用 9000，vanilla 把 9000 占成了 Snom 演示）。按 `1` 顺振销售技能组，按 `2` 顺振售后技能组。坐席不在线时播放“无人接听”并挂断，不进语音信箱。

`1000–1019` 走 vanilla 的 Local Extension，但去掉了语音信箱回落（镜像里没有英文提示音，未接听会直接结束）。`1020–1099` 走生成的拨号计划，只做桥接。

7 到 15 位号码命中 `cc-no-pstn`，播放忙音后以 `NO_ROUTE_DESTINATION` 挂断。这表示没有中继，不是线路故障。

TTS 不可用时，拨号计划退回 `tone_stream`，按键逻辑仍在。

## 话单和回调

ESL 订阅通道事件。一通呼叫（A-leg，`Unique-ID == Channel-Call-UUID`）：

| FreeSWITCH | 回调 `event` |
|---|---|
| `CHANNEL_PROGRESS` / `PROGRESS_MEDIA`，或 `Channel-Call-State: RINGING` | `call.ringing` |
| `CHANNEL_ANSWER` | `call.answer` |
| `CHANNEL_HANGUP_COMPLETE` | `call.hangup`，并写 CDR |

IVR 会立刻应答，振铃事件可能很短，甚至没有。挂断事件一定有。

回调体示例：

```json
{
  "event_id": "uuid",
  "event": "call.hangup",
  "occurred_at": "2026-12-08T00:00:00Z",
  "call": {
    "uuid": "channel-uuid",
    "caller": "1001",
    "callee": "9100",
    "direction": "inbound",
    "ivr_digit": "1",
    "hangup_cause": "NORMAL_CLEARING",
    "duration_sec": 3,
    "billsec": 2,
    "sip_disposition": ""
  }
}
```

请求头：`X-CallCenter-Event`、`X-CallCenter-Event-Id`、`X-CallCenter-Signature: unsigned`。HMAC 签名留在 Phase 2。

失败（超时、连接拒绝、非 2xx）后按 2 秒、5 秒、15 秒重试，最多 4 次（含第一次）。投递记录在 `GET /api/webhooks`。

管理接口对 7 位以上号码做简单掩码。四分机原样显示。这不是等保方案。

## API 摘要

除了 `/api/health`、`/api/public-config`、`/api/dev/server.crt`，都要带 `X-Admin-Token`。

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/api/health` | FreeSWITCH 与拨号计划是否就绪 |
| GET | `/api/status` | 坐席、话单、回调计数 |
| GET/POST | `/api/agents` | 列表 / 新建 |
| PATCH/DELETE | `/api/agents/{ext}` | 修改 / 删除 |
| GET/POST | `/api/skills` | 技能组 |
| GET/POST | `/api/queues` | 队列 |
| GET/PUT | `/api/ivr` | 读 / 保存 IVR |
| GET | `/api/cdrs` | 最近话单 |
| GET | `/api/webhooks` | 回调投递 |
| POST | `/api/webhooks/test` | 发一条 `call.test` |
| GET | `/api/audit` | 坐席和 IVR 变更 |
| GET | `/api/phase2` | 未做范围 |
| POST | `/api/demo/originate` | `{"destination":"9100","dtmf":"1","hold_sec":2}`，只允许 3–5 位，防止误拨外线 |

`/api/public-config` 带坐席 SIP 密码，给本机软电话自动填表。不要把 8080 暴露到局域网。默认进程只听 `127.0.0.1`。

## 和需求单的对应关系

需求来自附件里的「需求单明细 / sla要求 / 部署方式」，以及已写的投标提纲。下表是演示边界，不是投标承诺。

| 主题 | 演示里有什么 | 明确不做 |
|---|---|---|
| 软电话条 | 注册、呼叫、接听、挂断、保持、静音、本机盲转 | 转调查；与合力的 400 互转 |
| 内呼 IVR | 可编辑的 1/2 分支，欢迎语会重写拨号计划 | 调用得物接口判断分支；白名单；比例灰度 |
| 账号和技能组 | 坐席增删改、技能组、顺振队列、注册/通话状态 | 账号 1:2 许可证；30 分钟迁出无效登录；得物/95 分业务隔离 |
| 结果回传 | 振铃、应答、挂断、话单、简单重试 | SIP 结果码字典、单独的线路结果回调、排队数据、IVR 轨迹接口、语音流 WebSocket |
| 监控报表 | 健康检查、坐席状态、最近话单、变更记录 | 接通率、20 秒服务水平、报表导出、录音 6 个月 + 转存、飞书/钉钉 |
| 线路和号码 | 7 位以上号码返回 `NO_ROUTE_DESTINATION` | 固话、400、95、号码池、单号码并发、时段重拨、盲区、线路标识、闪信 |
| 安全 | 长号码在管理接口掩码；ESL 只听本机 | ISO27001、等保、加密号码解密、合规问卷 |
| SLA / 部署 | 单机 Compose | 阿里云、K8s、异地多活、月度 99.99%、RTO/RPO、第三方盖章报告、并发 ≥1000 的证明 |
| 检测 | 无 | 空号关机、线路健康检查、PoC 1000 分钟 |

对应的 Python 类型在 `api/app/phase2/interfaces.py`。调用会抛 `Phase2Unavailable`，不会发出中继呼叫。

## 排障

```bash
docker compose logs -f freeswitch
docker compose logs -f api
docker compose exec freeswitch fs_cli -p "$FS_ESL_PASSWORD" -x "sofia status"
docker compose exec freeswitch fs_cli -p "$FS_ESL_PASSWORD" -x "show registrations"
```

`docker compose exec` 在 `network_mode: host` 下仍然可用。

- 软电话一直“连接中”：证书没信任，或浏览器打开的不是 `127.0.0.1`。
- 注册失败 403 / 401：分机或密码和管理台不一致。改完密码要重新注册。
- 有信令没声音：mDNS 隐藏本机地址，或 `EXTERNAL_RTP_IP` 不是浏览器能送到的地址。
- `/api/health` 一直 `synced: false`：看 API 日志里的 `reloadxml`。常见原因是 ESL 口令和 FreeSWITCH 不一致。
- 想清空演示数据：`docker compose down -v`。这会删掉话单、证书和生成的拨号计划。

## 开发

拨号计划渲染不依赖 FreeSWITCH：

```bash
python3 api/tests/test_xmlsync.py
```

集成检查：

```bash
./scripts/demo-check.sh
```

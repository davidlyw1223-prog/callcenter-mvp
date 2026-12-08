const MEDIA = {
  mediaConstraints: { audio: true, video: false },
  pcConfig: { iceServers: [] },
  rtcOfferConstraints: { offerToReceiveAudio: true, offerToReceiveVideo: false },
};

async function main() {
  const cfg = await fetch("/api/public-config").then((response) => response.json());
  const byExt = Object.fromEntries(cfg.agents.map((agent) => [agent.extension, agent]));
  mountPhone(document.querySelector("#phone-a"), cfg, byExt["1001"] || cfg.agents[0]);
  mountPhone(document.querySelector("#phone-b"), cfg, byExt["1002"] || cfg.agents[1] || cfg.agents[0]);
}

function mountPhone(root, cfg, preset) {
  const state = {
    ua: null,
    session: null,
    muted: false,
    held: false,
    timer: null,
    started: 0,
  };
  root.innerHTML = `
    <h2>${preset ? preset.display_name : "坐席"} <span class="pill" data-pill>未注册</span></h2>
    <div class="grid">
      <div class="row">
        <label>分机<input data-ext value="${preset ? preset.extension : ""}"></label>
        <label>密码<input data-pass type="password" value="${preset ? preset.password : ""}"></label>
      </div>
      <label>信令
        <select data-transport>
          <option value="${cfg.wss_url}">WSS ${cfg.wss_url}</option>
          <option value="${cfg.ws_url}">WS ${cfg.ws_url}（仅本机，免证书）</option>
        </select>
      </label>
      <div class="call-actions">
        <button data-reg>注册</button>
        <button data-unreg class="ghost" disabled>注销</button>
      </div>
      <label>拨打<input data-dest placeholder="${cfg.ivr_extension} IVR / ${cfg.echo_extension} 回声"></label>
      <div class="call-actions">
        <button data-call>呼叫</button>
        <button data-answer class="warn" disabled>接听</button>
        <button data-hang class="danger" disabled>挂断</button>
        <button data-hold class="ghost" disabled>保持</button>
        <button data-mute class="ghost" disabled>静音</button>
        <button data-xfer class="ghost" disabled>转接</button>
      </div>
      <div class="keys" data-keys></div>
      <div class="log" data-log></div>
      <p class="muted" data-clock></p>
    </div>`;

  const q = (sel) => root.querySelector(sel);
  const logEl = q("[data-log]");
  function log(line) {
    logEl.textContent = `${new Date().toLocaleTimeString()} ${line}\n${logEl.textContent}`.slice(0, 700);
  }
  function setPill(text, kind) {
    const pill = q("[data-pill]");
    pill.textContent = text;
    pill.className = "pill " + (kind || "");
  }
  function setLive(on) {
    q("[data-hang]").disabled = !on;
    q("[data-hold]").disabled = !on;
    q("[data-mute]").disabled = !on;
    q("[data-xfer]").disabled = !on;
    q("[data-keys]").querySelectorAll("button").forEach((button) => {
      button.disabled = !on;
    });
  }

  "123456789*0#".split("").forEach((digit) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = digit;
    button.disabled = true;
    button.addEventListener("click", () => {
      if (state.session) {
        try {
          state.session.sendDTMF(digit);
          log("DTMF " + digit);
        } catch (error) {
          log("DTMF 失败 " + error.message);
        }
        return;
      }
      q("[data-dest]").value += digit;
    });
    q("[data-keys]").append(button);
  });

  function bindSession(session) {
    state.session = session;
    session.on("progress", () => setPill("振铃", "break"));
    session.on("accepted", () => {
      setPill("通话中", "busy");
      setLive(true);
      q("[data-answer]").disabled = true;
      state.started = Date.now();
      clearInterval(state.timer);
      state.timer = setInterval(() => {
        const sec = Math.floor((Date.now() - state.started) / 1000);
        q("[data-clock]").textContent = `通话 ${sec}s`;
      }, 500);
    });
    const done = (event) => {
      log("结束 " + ((event && (event.cause || event.originator)) || ""));
      state.session = null;
      state.muted = false;
      state.held = false;
      setLive(false);
      q("[data-answer]").disabled = true;
      q("[data-hold]").textContent = "保持";
      q("[data-mute]").textContent = "静音";
      clearInterval(state.timer);
      setPill(state.ua && state.ua.isRegistered() ? "已注册" : "未注册", state.ua && state.ua.isRegistered() ? "idle" : "");
    };
    session.on("ended", done);
    session.on("failed", done);
  }

  q("[data-reg]").addEventListener("click", () => {
    if (state.ua) {
      state.ua.stop();
      state.ua = null;
    }
    const ext = q("[data-ext]").value.trim();
    const password = q("[data-pass]").value;
    const url = q("[data-transport]").value;
    const socket = new JsSIP.WebSocketInterface(url);
    const ua = new JsSIP.UA({
      sockets: [socket],
      uri: `sip:${ext}@${cfg.domain}`,
      password,
      authorization_user: ext,
      register: true,
      register_expires: 120,
      session_timers: false,
      user_agent: "CallCenterDemo/0.1",
    });
    state.ua = ua;
    ua.on("connecting", () => setPill("连接中", "break"));
    ua.on("connected", () => log("WSS/WS 已连接"));
    ua.on("disconnected", () => log("信令断开"));
    ua.on("registered", () => {
      setPill("已注册", "idle");
      q("[data-unreg]").disabled = false;
      log("注册成功 " + ext);
    });
    ua.on("unregistered", () => setPill("未注册", ""));
    ua.on("registrationFailed", (event) => {
      setPill("注册失败", "down");
      log("注册失败 " + (event.cause || ""));
    });
    ua.on("newRTCSession", (data) => {
      if (state.session && state.session !== data.session) {
        log("已有通话，忽略新会话");
        return;
      }
      bindSession(data.session);
      if (data.originator === "remote") {
        const from = data.session.remote_identity ? data.session.remote_identity.uri.user : "";
        setPill("来电 " + from, "break");
        q("[data-answer]").disabled = false;
        q("[data-hang]").disabled = false;
        log("来电 " + from);
      }
    });
    ua.start();
  });

  q("[data-unreg]").addEventListener("click", () => {
    if (state.ua) state.ua.unregister();
  });

  q("[data-call]").addEventListener("click", () => {
    if (!state.ua || !state.ua.isRegistered()) {
      log("先注册");
      return;
    }
    const dest = q("[data-dest]").value.trim();
    if (!dest) return;
    const session = state.ua.call(`sip:${dest}@${cfg.domain}`, MEDIA);
    bindSession(session);
    setPill("呼叫 " + dest, "break");
    log("呼叫 " + dest);
  });

  q("[data-answer]").addEventListener("click", () => {
    if (!state.session) return;
    state.session.answer(MEDIA);
    q("[data-answer]").disabled = true;
    log("已接听");
  });

  q("[data-hang]").addEventListener("click", () => {
    if (state.session) state.session.terminate();
  });

  q("[data-hold]").addEventListener("click", () => {
    if (!state.session) return;
    try {
      if (state.held) {
        state.session.unhold();
        state.held = false;
        q("[data-hold]").textContent = "保持";
        log("取消保持");
      } else {
        state.session.hold();
        state.held = true;
        q("[data-hold]").textContent = "恢复";
        log("已保持");
      }
    } catch (error) {
      log("保持失败 " + error.message);
    }
  });

  q("[data-mute]").addEventListener("click", () => {
    const pc = state.session && state.session.connection;
    if (!pc) return;
    state.muted = !state.muted;
    pc.getSenders().forEach((sender) => {
      if (sender.track && sender.track.kind === "audio") sender.track.enabled = !state.muted;
    });
    q("[data-mute]").textContent = state.muted ? "取消静音" : "静音";
    log(state.muted ? "已静音" : "取消静音");
  });

  // Local blind transfer only. Cross-vendor 400 transfer is Phase 2 (HelioTransfer).
  q("[data-xfer]").addEventListener("click", () => {
    if (!state.session) return;
    const target = window.prompt("盲转到本机分机（双供应商 400 互转不在 MVP）", "1002");
    if (!target) return;
    try {
      state.session.refer(`sip:${target.trim()}@${cfg.domain}`);
      log("已发送 REFER " + target);
    } catch (error) {
      log("转接失败 " + error.message);
    }
  });
}

main().catch((error) => {
  document.body.insertAdjacentHTML("beforeend", `<p class="error">${error.message}</p>`);
});

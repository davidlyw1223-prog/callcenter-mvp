const main = document.querySelector("#main");
const tokenInput = document.querySelector("#token");
const saved = sessionStorage.getItem("cc-admin-token");
if (saved) tokenInput.value = saved;
tokenInput.addEventListener("change", () => {
  sessionStorage.setItem("cc-admin-token", tokenInput.value.trim());
  render();
});

let page = "overview";
document.querySelectorAll("nav button").forEach((button) => {
  button.addEventListener("click", () => {
    page = button.dataset.page;
    document.querySelectorAll("nav button").forEach((item) => item.classList.toggle("active", item === button));
    render();
  });
});

async function api(path, options = {}) {
  const headers = Object.assign(
    { "Content-Type": "application/json", "X-Admin-Token": tokenInput.value.trim() },
    options.headers || {}
  );
  const response = await fetch(path, Object.assign({}, options, { headers }));
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(body.detail || response.statusText);
    error.body = body;
    throw error;
  }
  return body;
}

function el(html) {
  const wrap = document.createElement("div");
  wrap.innerHTML = html.trim();
  return wrap.firstElementChild;
}

function statusPill(status) {
  const label = { idle: "空闲", busy: "通话中", break: "小休", offline: "离线", ok: "正常", down: "中断" }[status] || status;
  return `<span class="pill ${status}">${label}</span>`;
}

async function render() {
  main.innerHTML = "<p class='muted'>加载中…</p>";
  try {
    if (page === "overview") await renderOverview();
    else if (page === "agents") await renderAgents();
    else if (page === "routing") await renderRouting();
    else if (page === "ivr") await renderIvr();
    else if (page === "cdrs") await renderCdrs();
    else if (page === "hooks") await renderHooks();
    else await renderRoadmap();
  } catch (error) {
    main.innerHTML = `<p class="error">${error.message}</p>`;
  }
}

async function renderOverview() {
  const [health, status, cdrs] = await Promise.all([
    fetch("/api/health").then((r) => r.json()),
    api("/api/status"),
    api("/api/cdrs?limit=5"),
  ]);
  const fs = health.freeswitch === "up" ? "ok" : "down";
  main.innerHTML = "";
  main.append(
    el(`<section class="grid">
      <div class="cards">
        <div class="card">FreeSWITCH ${statusPill(fs)}<b>${health.freeswitch}</b></div>
        <div class="card">拨号计划 ${statusPill(health.synced ? "ok" : "down")}<b>${health.synced ? "已加载" : "等待"}</b></div>
        <div class="card">注册坐席<b>${status.registered}/${status.agents}</b></div>
        <div class="card">话单 / 失败回调<b>${status.cdrs} / ${status.webhooks_failed}</b></div>
      </div>
      <div class="panel">
        <h2>最近通话</h2>
        ${cdrTable(cdrs.cdrs)}
        <p class="muted">回调地址 ${health.webhook_url}。7 位以上号码在这里会脱敏。</p>
      </div>
    </section>`)
  );
}

function cdrTable(rows) {
  const body = rows.length
    ? rows.map((row) => `<tr>
        <td>${row.ended_at || row.started_at || ""}</td>
        <td>${row.caller || ""} → ${row.callee || ""}</td>
        <td>${row.billsec ?? ""}s</td>
        <td>${row.hangup_cause || ""}</td>
        <td>${row.ivr_digit || ""}</td>
      </tr>`).join("")
    : "<tr><td colspan='5'>还没有话单</td></tr>";
  return `<table><tr><th>时间</th><th>主叫 → 被叫</th><th>计费</th><th>原因</th><th>IVR</th></tr>${body}</table>`;
}

async function renderAgents() {
  const [agents, skills] = await Promise.all([api("/api/agents"), api("/api/skills")]);
  const skillOptions = skills.skills.map((skill) => `<option value="${skill.id}">${skill.name}</option>`).join("");
  main.innerHTML = "";
  const panel = el(`<section class="grid two">
    <div class="panel">
      <h2>坐席</h2>
      <table id="agent-table"></table>
    </div>
    <form class="panel" id="agent-form">
      <h2>新建坐席</h2>
      <label>分机 1000–1099<input name="extension" required pattern="10\\d\\d"></label>
      <label>姓名<input name="display_name" required></label>
      <label>SIP 密码<input name="password" required minlength="4"></label>
      <label>技能组<select name="skill_id"><option value="">无</option>${skillOptions}</select></label>
      <button type="submit">创建并写入 FreeSWITCH</button>
      <p class="muted" id="agent-msg"></p>
    </form>
  </section>`);
  main.append(panel);
  const table = panel.querySelector("#agent-table");
  table.innerHTML = `<tr><th>分机</th><th>姓名</th><th>技能</th><th>状态</th><th></th></tr>` +
    agents.agents.map((agent) => `<tr>
      <td>${agent.extension}</td>
      <td>${agent.display_name}</td>
      <td>${agent.skill_name || ""}</td>
      <td>${statusPill(agent.status)}</td>
      <td><button class="ghost" data-del="${agent.extension}">删除</button></td>
    </tr>`).join("");
  table.querySelectorAll("[data-del]").forEach((button) => {
    button.addEventListener("click", async () => {
      await api(`/api/agents/${button.dataset.del}`, { method: "DELETE" });
      render();
    });
  });
  panel.querySelector("#agent-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const payload = {
      extension: form.extension.value.trim(),
      display_name: form.display_name.value.trim(),
      password: form.password.value,
      skill_id: form.skill_id.value ? Number(form.skill_id.value) : null,
    };
    try {
      const result = await api("/api/agents", { method: "POST", body: JSON.stringify(payload) });
      panel.querySelector("#agent-msg").textContent = "已保存，reload " + result.reload;
      render();
    } catch (error) {
      panel.querySelector("#agent-msg").textContent = error.message;
    }
  });
}

async function renderRouting() {
  const [skills, queues] = await Promise.all([api("/api/skills"), api("/api/queues")]);
  const skillOptions = skills.skills.map((skill) => `<option value="${skill.id}">${skill.name}</option>`).join("");
  main.innerHTML = "";
  const panel = el(`<section class="grid two">
    <div class="panel">
      <h2>技能组</h2>
      <ul>${skills.skills.map((skill) => `<li>${skill.name} <span class="muted">${skill.description}</span></li>`).join("")}</ul>
      <form id="skill-form" class="row">
        <label>名称<input name="name" required></label>
        <label>说明<input name="description"></label>
        <button type="submit">添加</button>
      </form>
      <h2>队列（顺振）</h2>
      <ul>${queues.queues.map((queue) => `<li>${queue.name} · 技能 ${queue.skill_id} · ${queue.timeout_sec}s</li>`).join("")}</ul>
    </div>
    <form class="panel" id="queue-form">
      <h2>新建队列</h2>
      <p class="muted">同一技能下已注册的坐席按分机顺序顺振。这不是完整 ACD。</p>
      <label>名称<input name="name" required></label>
      <label>技能组<select name="skill_id">${skillOptions}</select></label>
      <label>超时秒<input name="timeout_sec" type="number" value="25" min="5" max="120"></label>
      <button type="submit">创建</button>
      <p id="queue-msg" class="muted"></p>
    </form>
  </section>`);
  main.append(panel);
  panel.querySelector("#skill-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    await api("/api/skills", {
      method: "POST",
      body: JSON.stringify({ name: form.name.value, description: form.description.value }),
    });
    render();
  });
  panel.querySelector("#queue-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const result = await api("/api/queues", {
      method: "POST",
      body: JSON.stringify({
        name: form.name.value,
        skill_id: Number(form.skill_id.value),
        timeout_sec: Number(form.timeout_sec.value),
      }),
    });
    panel.querySelector("#queue-msg").textContent = result.reload;
    render();
  });
}

async function renderIvr() {
  const [ivr, queues] = await Promise.all([api("/api/ivr"), api("/api/queues")]);
  const options = queues.queues.map((queue) => `<option value="queue:${queue.id}">队列 ${queue.name}</option>`).join("");
  main.innerHTML = "";
  const panel = el(`<form class="panel grid" id="ivr-form">
    <h2>IVR ${ivr.extension}</h2>
    <p class="muted">保存后会重新生成拨号计划和欢迎语音，并执行 reloadxml。得物接口分支、白名单和灰度不在这个演示里。</p>
    <label>名称<input name="name" value="${escapeAttr(ivr.name)}"></label>
    <label>入口分机<input name="extension" value="${escapeAttr(ivr.extension)}"></label>
    <label>欢迎语<textarea name="welcome_text" rows="3">${escapeText(ivr.welcome_text)}</textarea></label>
    <label>无效按键<textarea name="invalid_text" rows="2">${escapeText(ivr.invalid_text)}</textarea></label>
    <label>无人接听<textarea name="unavailable_text" rows="2">${escapeText(ivr.unavailable_text)}</textarea></label>
    <div id="options"></div>
    <div class="row">
      <button type="button" id="add-opt" class="ghost">加一个按键</button>
      <button type="submit">保存 IVR</button>
    </div>
    <p id="ivr-msg" class="muted"></p>
  </form>`);
  main.append(panel);
  const box = panel.querySelector("#options");
  function addOption(option) {
    const row = el(`<div class="row opt">
      <label>键<input name="digit" value="${option ? option.digit : ""}" maxlength="1"></label>
      <label>标签<input name="label" value="${option ? escapeAttr(option.label) : ""}"></label>
      <label>动作<select name="target">${options}<option value="extension:9196">分机 9196 回声</option></select></label>
    </div>`);
    if (option) {
      const select = row.querySelector("select");
      const value = option.action === "queue" ? `queue:${option.target}` : `extension:${option.target}`;
      if (![...select.options].some((item) => item.value === value)) {
        select.insertAdjacentHTML("beforeend", `<option value="${value}">${value}</option>`);
      }
      select.value = value;
    }
    box.append(row);
  }
  ivr.options.forEach(addOption);
  panel.querySelector("#add-opt").addEventListener("click", () => addOption(null));
  panel.querySelector("#ivr-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const optionsPayload = [...box.querySelectorAll(".opt")].map((row) => {
      const [action, target] = row.querySelector("select").value.split(":");
      return { digit: row.querySelector("[name=digit]").value.trim(), label: row.querySelector("[name=label]").value.trim(), action, target };
    });
    try {
      const result = await api("/api/ivr", {
        method: "PUT",
        body: JSON.stringify({
          name: form.name.value,
          extension: form.extension.value.trim(),
          welcome_text: form.welcome_text.value,
          invalid_text: form.invalid_text.value,
          unavailable_text: form.unavailable_text.value,
          options: optionsPayload,
        }),
      });
      panel.querySelector("#ivr-msg").textContent = "reload " + result.reload;
    } catch (error) {
      panel.querySelector("#ivr-msg").textContent = error.message;
    }
  });
}

async function renderCdrs() {
  const data = await api("/api/cdrs?limit=40");
  main.innerHTML = "";
  main.append(el(`<div class="panel"><h2>最近话单</h2>${cdrTable(data.cdrs)}</div>`));
}

async function renderHooks() {
  const data = await api("/api/webhooks?limit=40");
  const rows = data.deliveries.map((item) => `<tr>
    <td>${item.created_at}</td>
    <td>${item.event_type}</td>
    <td>${item.status}</td>
    <td>${item.attempts}</td>
    <td>${item.last_status_code || ""} ${item.last_error || ""}</td>
  </tr>`).join("");
  main.innerHTML = "";
  const panel = el(`<div class="panel">
    <h2>回调投递</h2>
    <p class="muted">目标 ${data.url}。失败后等待 2 秒、5 秒、15 秒再试，最多 4 次。签名头目前是 unsigned。</p>
    <button id="hook-test" class="ghost">发送测试事件</button>
    <table><tr><th>时间</th><th>事件</th><th>状态</th><th>次数</th><th>结果</th></tr>${rows || ""}</table>
  </div>`);
  main.append(panel);
  panel.querySelector("#hook-test").addEventListener("click", async () => {
    await api("/api/webhooks/test", { method: "POST", body: "{}" });
    setTimeout(render, 800);
  });
}

async function renderRoadmap() {
  const data = await api("/api/phase2");
  const cards = data.items.map((item) => `<article class="panel">
    <h2>${item.theme} <span class="pill ${item.mvp_status === "out" ? "down" : "break"}">${item.mvp_status}</span></h2>
    <p>${item.requirement}</p>
    <p class="muted">${item.mvp}</p>
    <p class="muted">${item.module}</p>
  </article>`).join("");
  main.innerHTML = `<div class="grid">${cards}</div>`;
}

function escapeAttr(value) {
  return String(value ?? "").replace(/[&"]/g, (ch) => (ch === "&" ? "&amp;" : "&quot;"));
}
function escapeText(value) {
  return String(value ?? "").replace(/[&<>]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[ch]));
}

render();
setInterval(() => {
  if (page === "overview") render();
}, 4000);

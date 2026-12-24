"use strict";
const $ = selector => document.querySelector(selector);
const byId = id => document.getElementById(id);
const channels = {local: "仅本机", chatgpt: "ChatGPT", deepseek: "DeepSeek", api: "自填 API"};
const types = {public: "公开资讯", research: "脱敏研究", project: "脱敏项目"};
const accountStates = {
  missing: "未检测到", signed_out: "未登录", unknown: "待核实",
  available: "额度可用", metered: "按量计费", exhausted: "额度已用尽", other_auth: "其他登录方式",
};
const states = {
  local: "仅本机", waiting: "待确认", queued: "已排队", running: "生成中", done: "已生成", fallback: "本机回退",
};
const dateFormat = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
  timeZone: "Asia/Shanghai",
});
const formatTime = stamp => dateFormat.format(new Date(stamp));
const empty = $("#result").cloneNode(true);
const inputList = [...document.querySelectorAll("#categories input")];
let settings, current, pollTimer, noticeTimer, session = 0, selection = 0;
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function group(name, ...children) {
  const node = element("div", null, name);
  node.append(...children);
  return node;
}
function badge(text, kind = "") {
  return element("span", text, "pill " + kind);
}
function notify(text, isError = false) {
  const notice = $("#inspector").open ? $("#sheet-notice") : $("#notice");
  $("#notice").hidden = $("#sheet-notice").hidden = true;
  notice.textContent = text;
  notice.className = isError ? "danger" : "";
  notice.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { notice.hidden = true; }, isError ? 6000 : 3400);
}
async function run(button, task) {
  if (button?.disabled) return;
  if (button) button.disabled = true;
  try {
    await task();
  } catch (error) {
    if (error.name !== "AbortError") notify(error.message || "操作失败，请重试。", true);
  } finally {
    if (button?.isConnected) button.disabled = false;
  }
}
async function api(path, method = "GET", data = {}) {
  const generation = session;
  const options = {method, cache: "no-store", redirect: "error", credentials: "same-origin"};
  if (method !== "GET") {
    options.headers = {"Content-Type": "application/json", "X-Shizhi-Action": "1"};
    options.body = JSON.stringify(data);
  }
  let response, result;
  try {
    response = await fetch("/api/v1/" + path, options);
    result = await response.json();
  } catch {
    throw new Error("连接本机服务失败，请确认启动窗口仍在运行。");
  }
  if (generation !== session) throw new DOMException("", "AbortError");
  if (response.status === 401 && path !== "session") showLogin();
  if (!response.ok) throw new Error(result.error?.message || "本机服务未能完成操作。");
  return result;
}
function ask(title, description, acceptText) {
  const dialog = $("#confirm-dialog");
  dialog.returnValue = "cancel";
  $("#confirm-title").textContent = title;
  $("#confirm-body").textContent = description;
  $("#accept").textContent = acceptText;
  return new Promise(resolve => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "accept"), {once: true});
    dialog.showModal();
  });
}
function switchTab(name) {
  for (const tab of ["accounts", "api"]) {
    byId(tab + "-tab").setAttribute("aria-selected", String(tab === name));
    byId(tab + "-tab").tabIndex = tab === name ? 0 : -1;
    byId(tab + "-panel").hidden = tab !== name;
  }
}
for (const name of ["accounts", "api"]) {
  const tab = byId(name + "-tab");
  tab.addEventListener("click", () => switchTab(name));
  tab.addEventListener("keydown", event => {
    if (["ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      const next = event.key === "Home" ? "accounts" : event.key === "End" ? "api" :
        name === "accounts" ? "api" : "accounts";
      switchTab(next);
      byId(next + "-tab").focus();
    }
  });
}
function showLogin() {
  session++;
  Workspace.clear();
  $("#work").hidden = $("#logout").hidden = true;
  $("#login").hidden = false;
  $("#login-form").reset();
  $("#api-form").reset();
  $("#login-error").textContent = "";
  $("#invite").focus();
  if ($("#confirm-dialog").open) $("#confirm-dialog").close("cancel");
  settings = null;
  $("#history").replaceChildren();
  resetSelection();
  drawAccounts();
}
async function openWorkspace() {
  const config = await api("settings");
  drawSettings(config);
  switchTab("accounts");
  drawAccounts();
  $("#login").hidden = true;
  $("#logout").hidden = false;
  $("#channel").value = "local";
  inputList.forEach(input => {input.checked = false;});
  await historyList();
  await Workspace.open();
}
$("#login-form").addEventListener("submit", event => {
  event.preventDefault();
  run($("#login-form button"), async () => {
    const code = $("#invite").value.trim();
    $("#invite").value = "";
    try {
      await api("session", "POST", {invite_code: code});
      await openWorkspace();
    } catch (error) {
      $("#login-error").textContent = error.message;
      $("#invite").focus();
    }
  });
});
$("#logout").onclick = () => run($("#logout"), async () => {
  await api("session", "DELETE");
  showLogin();
});
function drawAccounts(snapshot = null) {
  const list = $("#accounts");
  list.replaceChildren();
  for (const key of ["chatgpt", "deepseek"]) {
    const gpt = key === "chatgpt";
    const account = snapshot?.[key];
    const info = [gpt ? "Codex" : "DeepSeek Harness"];
    if (account?.authenticated === true) info.push("已登录");
    if (account?.plan && account.plan !== "prepaid") info.push(account.plan);
    if (account?.plan === "prepaid") info.push("预付余额");
    const identity = group("identity", element("span", gpt ? "G" : "D", "mark " + key),
      group("provider", element("strong", channels[key], "name"), element("small", info.join(" · "))));
    const kind = account?.state === "available" ? "ready" :
      ["metered", "exhausted", "unknown"].includes(account?.state) ? "warning" : "";
    const row = group("company", identity, badge(account ? accountStates[account.state] : "未检查", kind));
    const body = group("account-body");
    if (account) {
      for (const window of account.windows) {
        const {minutes, resets_at, used_percent} = window;
        const period = minutes % 1440 === 0 ? minutes / 1440 + " 天" :
          minutes % 60 === 0 ? minutes / 60 + " 小时" : minutes + " 分钟";
        const left = Math.round((100 - used_percent) * 100) / 100;
        const bar = element("progress");
        bar.value = left;
        bar.max = 100;
        bar.setAttribute("aria-label", period + "剩余额度");
        body.append(group("line", element("span", period + "额度"),
          element("strong", "剩余 " + left + "%")), bar);
        if (resets_at) body.append(element("p", formatTime(resets_at * 1000) + " 重置 · 上海时间"));
      }
      if (account.wallets.length) {
        const toggle = element("button", "显示余额", "text");
        const amount = element("strong", "••••");
        const money = account.wallets.map(w =>
          (w.kind === "recharge" ? "充值 " : "赠送 ") + (w.currency === "CNY" ? "¥" : "$") + w.balance);
        toggle.setAttribute("aria-pressed", "false");
        toggle.onclick = () => {
          const visible = toggle.getAttribute("aria-pressed") !== "true";
          amount.textContent = visible ? money.join(" · ") : "••••";
          toggle.textContent = visible ? "隐藏余额" : "显示余额";
          toggle.setAttribute("aria-pressed", String(visible));
        };
        body.append(group("line", amount, toggle));
      }
      if (account.state !== "available") body.append(element("p", account.detail));
      if (account.version) row.title = info[0] + " " + account.version;
    } else {
      body.append(element("p", gpt ? "优先核对已登录账号的订阅额度。" : "核对登录和余额，使用前需确认费用。"));
    }
    list.append(group("account", row, body));
  }
  $("#check-note").textContent = snapshot ?
    formatTime(Math.max(...Object.values(snapshot).map(v => Date.parse(v.checked_at)))) +
      " 已核对 · 未读取对话，未发起推理。" : "只核对登录与额度，不读取对话，不发起推理。";
}
$("#check").onclick = () => run($("#check"), async () => {
  switchTab("accounts");
  $("#check span").textContent = "检查中…";
  try {
    drawAccounts(await api("providers/check", "POST"));
  } finally {
    $("#check span").textContent = "检查本机";
  }
});
function drawSettings(value) {
  settings = value;
  $("#base-url").value = value.base_url;
  $("#model").value = value.model;
  $("#api-key").value = "";
  $("#api-key").placeholder = value.has_key ? "已保存，留空沿用同一地址的密钥" : "仅保存在本机";
  $("#api-key").required = !value.has_key;
  $("#enabled").checked = value.enabled;
  $("#api-badge").textContent = value.enabled ? "已启用" : value.has_key ? "已停用" : "未配置";
  $("#api-badge").className = "pill" + (value.enabled ? " ready" : "");
  $("#erase").disabled = !value.has_key && !value.base_url && !value.model;
  $("#test-api").disabled = !value.enabled;
  $("#budget").textContent = value.metered_allowed ?
    "按量入口已解锁。每次发送都需要你确认费用。" : "按量调用已关闭，不会自动切换服务。";
}
$("#api-form").oninput = () => {$("#test-api").disabled = true;};
$("#api-form").onsubmit = event => {
  event.preventDefault();
  run($("#api-form button[type=submit]"), async () => {
    const data = {revision: settings.revision, base_url: $("#base-url").value.trim(),
      model: $("#model").value.trim(), enabled: $("#enabled").checked};
    if ($("#api-key").value) data.api_key = $("#api-key").value;
    $("#api-key").value = "";
    drawSettings(await api("settings/api", "PUT", data));
    resetSelection();
    notify("设置已保存在本机，未发起请求。");
    await historyList();
  });
};
$("#erase").onclick = () => run(null, async () => {
  const revision = settings.revision;
  if (!await ask("清除自填 API", "移除本机保存的地址、模型和密钥。已有记录保留，旧的发送预览将失效。", "清除配置")) return;
  drawSettings(await api("settings/api", "DELETE", {revision, confirm: true}));
  resetSelection();
  notify("已清除 API 配置。");
  await historyList();
});
function resetSelection() {
  selection++;
  clearTimeout(pollTimer);
  current = null;
  $("#result").replaceChildren(...empty.cloneNode(true).childNodes);
  $("#job-state").className = "pill ready";
  $("#job-state").textContent = "未发送";
  document.querySelectorAll(".record").forEach(row => row.removeAttribute("aria-current"));
}
inputList.forEach(input => { input.onchange = resetSelection; });
$("#channel").onchange = resetSelection;
function stateBadge(job) {
  const expired = job.error?.code === "stale_preview";
  if (!expired && job.state === "waiting" && !job.can_confirm) return badge("仅预览", "warning");
  return badge(expired ? "已失效" : states[job.state],
    expired || job.state === "fallback" ? "warning" : ["done", "local"].includes(job.state) ? "ready" : "");
}
function point(item) {
  return group("point", group("references", ...item.refs.map(ref => element("span", ref, "reference"))),
    element("span", item.text));
}
function jobLabel(job) {
  if (job.purpose === "connection") return "连接测试";
  return job.categories.map(key => types[key]).join("、") || "未选择材料";
}
function showJob(job) {
  clearTimeout(pollTimer);
  current = job;
  const content = $("#result");
  const state = stateBadge(job);
  state.id = "job-state";
  $("#job-state").replaceWith(state);
  const local = job.state === "local";
  const title = local ? "仅本机摘录" : job.target;
  const target = group("target", element("strong", title),
    element("span", (local || !job.model ? "" : job.model + " · ") + jobLabel(job)));
  content.replaceChildren(target);
  if (job.error) content.append(element("p", job.error.message, "alert"));
  if (job.summary) {
    content.append(element("h3", "模型摘要", "block-title"), ...job.summary.items.map(point));
    if (job.usage.structure === "omissions") {
      content.append(element("p", "数量或引用覆盖与输入有出入，请对照材料核实。", "alert"));
    }
    const u = job.usage;
    content.append(group("metrics", element("span", "耗时 " + (u.elapsed_ms / 1000).toFixed(1) + " 秒"),
      element("span", "输入 " + (u.input_tokens ?? "未知") + " tokens"),
      element("span", "输出 " + (u.output_tokens ?? "未知") + " tokens")));
    const details = element("details");
    details.append(element("summary", "对照已发送的材料"), ...job.local.map(point));
    content.append(details);
  } else if (job.local.length) {
    content.append(element("h3", (job.can_confirm ? "准备发送" : "本机摘录") +
      " · " + job.local.length + " 条", "block-title"), ...job.local.map(point));
  } else {
    content.append(element("p", "没有勾选可用材料。已保留在本机，不会发起请求。", "hint"));
  }
  if (job.skipped.length) {
    const details = element("details");
    details.append(element("summary", "已跳过 " + job.skipped.length + " 条，不会发送"),
      ...job.skipped.map(reason => element("p", reason)));
    content.append(details);
  }
  if (job.state === "waiting" && !job.error) {
    if (job.can_confirm) {
      const button = element("button", "核对并发送", "primary full");
      button.id = "confirm-job";
      button.onclick = () => run(button, () => confirmJob(job));
      content.append(button);
    } else {
      content.append(element("p", "本机禁止按量付费。可以检查预览，无法发送。", "alert"));
    }
  }
  if (["queued", "running"].includes(job.state)) {
    content.append(element("p", "本机正在等待结果。重新打开页面不会重复发送。", "hint"));
    const version = selection;
    pollTimer = setTimeout(() => run(null, async () => {
      const next = await api("jobs/" + job.id);
      if (version !== selection) return;
      showJob(next);
      if (!["queued", "running"].includes(next.state)) await historyList();
    }), 1200);
  }
}
async function confirmJob(job) {
  const metered = ["deepseek", "api"].includes(job.provider);
  const description = job.target + "\n" + job.model + " · " + jobLabel(job) + " · " + job.materials.length +
    " 条虚构材料\n\n" + (metered ? "会使用按量余额或产生 API 费用，按服务商资费结算。" :
      "会使用 ChatGPT 的现有额度。不会切换到其他服务。");
  if (!await ask("确认本次发送", description, metered ? "同意费用并发送" : "仅发送这一次")) return;
  if (current !== job) return;
  const version = ++selection;
  const next = await api("jobs/" + job.id + "/confirm", "POST",
    {revision: job.revision, confirm: true, accept_metered: metered});
  if (selection === version) showJob(next);
  await historyList();
}
async function createPreview(connection) {
  const version = ++selection;
  clearTimeout(pollTimer);
  const data = connection ? {purpose: "connection", provider: "api"} : {
    provider: $("#channel").value, categories: inputList.filter(i => i.checked).map(i => i.value)};
  const job = await api("jobs", "POST", data);
  if (selection === version) showJob(job);
  await historyList();
}
$("#preview").onclick = () => run($("#preview"), () => createPreview(false));
$("#test-api").onclick = () => run(null, () => createPreview(true));
async function historyList() {
  const {jobs} = await api("jobs");
  const history = $("#history");
  history.replaceChildren();
  if (!jobs.length) history.append(element("p", "暂时没有记录，生成预览后会保存在这里。"));
  for (const job of jobs) {
    const button = element("button", null, "record");
    const title = element("span", jobLabel(job));
    title.append(element("small", formatTime(job.created_at) + " · " + channels[job.provider]));
    button.append(title, stateBadge(job));
    button.setAttribute("aria-current", String(job.id === current?.id));
    button.onclick = () => run(button, async () => {
      const version = ++selection;
      const record = await api("jobs/" + job.id);
      if (version !== selection) return;
      showJob(record);
      document.querySelectorAll(".record").forEach(row => row.setAttribute("aria-current", String(row === button)));
      $(".preview").scrollIntoView({block: "nearest"});
    });
    history.append(button);
  }
}
$("#history-refresh").onclick = () => run($("#history-refresh"), async () => {
  const job = current;
  if (job && job === current) {
    const data = await api("jobs/" + job.id);
    if (current === job) showJob(data);
  }
  await historyList();
});
(async () => {
  try {
    await api("session");
    await openWorkspace();
  } catch (error) {
    showLogin();
    if (error.message !== "请先使用本机邀请码登录。") $("#login-error").textContent = error.message;
  }
})();

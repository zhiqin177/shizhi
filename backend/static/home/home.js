import { readPlan, initialPlan, openFrequency, describePlan, confirmedPlan } from "./frequency.js";
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => Array.from(root.querySelectorAll(s));
const esc = (s = "") =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const icon = (name, cls = "") =>
  `<svg class="icon ${cls}" aria-hidden="true" focusable="false"><use href="#${name}"/></svg>`;
const images = {
  benchmark: "bench",
  practice: "method",
  announcement: "press",
  feedback: "field",
  lead: "lead",
};
const kinds = {
  benchmark: "独立评测",
  announcement: "官方发布",
  practice: "产品方法",
  feedback: "个人反馈",
  lead: "待核线索",
};
const pages = {
  home: ["SunHorizon", "今日"],
  issues: ["Newspaper", "每日简报"],
  projects: ["Stack", "项目跟进"],
  library: ["Books", "知识库"],
  insights: ["Binoculars", "AI 观察"],
  methods: ["Compass", "方法库"],
  saved: ["BookmarkSimple", "收藏夹"],
};
const when = (stamp, options) =>
  new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", ...options }).format(stamp);
const clock = (t) => when(t, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const shortDate = (t) => isoDate(t).split("-").slice(1).map(Number).join(" 月 ") + " 日";
const isoDate = (t) =>
  new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(t);
const dateWord = (t) => when(t, { weekday: "long" });
const panel = $("#panel"),
  app = $("#app");
let home,
  topic = "all",
  expanded = new Set(),
  lastTrigger = null,
  popTimer,
  modalStack = [],
  navVersion = 0;
const newsBy = (id) => home.daily.find((r) => r.evidence.id === id);
const feedbackLabels = { prefer: "感兴趣", reduce: "少看这类" };
const empty = (h, t) => `<div class="empty">${icon("Leaf")}<h3>${esc(h)}</h3><p>${esc(t)}</p></div>`;
function toast(s) {
  const el = $("#toast");
  el.textContent = s;
  el.classList.add("visible");
  clearTimeout(popTimer);
  popTimer = setTimeout(() => el.classList.remove("visible"), 3000);
}
async function api(path, method = "GET", data) {
  const response = await fetch("/api/v1/" + path, {
    method,
    credentials: "same-origin",
    cache: "no-store",
    signal: AbortSignal.timeout(10000),
    headers: method === "GET" ? {} : { "X-Shizhi-Action": "1", "Content-Type": "application/json" },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const value = await response.json();
  if (!response.ok) throw Error(value.error?.message || "操作没有完成，请刷新重试。");
  return value;
}
function navigationItems() {
  return Object.entries(pages)
    .map(
      ([id, [i, t]], index) =>
        `${index === 3 ? '<div class="nav-rule"></div>' : ""}<button data-action="nav" data-id="${id}" ${id === "home" ? 'aria-current="page"' : ""}>${icon(i)}${t}</button>`,
    )
    .join("");
}
function shell() {
  $("#sidebar").innerHTML =
    `<button class="brand" data-action="nav" data-id="home" aria-label="拾知首页"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#72a595" d="M6 2h14v18l-2-1.4V4H6Z"/><path fill="#15554f" d="M3 5h13v17l-6.5-4L3 22Z"/></svg>拾知</button>
 <nav>${navigationItems()}</nav>
 <div class="side-bottom">
 <button class="process-entry" data-action="process">${icon("Sparkle")}整理过程</button>
 <button class="settings-entry" data-action="settings"><span class="avatar"></span><span>个人设置</span>${icon("GearSix")}</button></div>`;
  $("#mast").innerHTML =
    `<div class="today-title"><button data-action="menu" class="mobile-menu round" aria-label="打开导航">${icon("List")}</button><h1>今日</h1><span class="rule"></span><span>${shortDate(home.as_of)}<span class="weekday">${dateWord(home.as_of)}</span></span></div>
 <div class="toolbar">${home.demonstration ? '<span class="demo-flag">体验版 · 虚构资料</span>' : ""}
 <button class="search" data-action="search" aria-label="搜索拾知 ⌘ K" aria-keyshortcuts="Meta+K Control+K">${icon("MagnifyingGlass")}<span>搜索拾知</span><kbd aria-hidden="true">⌘ K</kbd></button></div>`;
}
function focusView() {
  const points = home.focus
    .map((id, i) => {
      const story = newsBy(id),
        finding = home.findings.find((f) => f.id === id);
      const title = story?.takeaway || finding?.note?.headline || finding?.title;
      if (!title) return "";
      return `<li><button data-action="focus" data-id="${id}"><b>0${i + 1}</b><span>${esc(title)}</span>${icon("ArrowUpRight")}</button></li>`;
    })
    .join("");
  return `<section class="focus" aria-labelledby="focusTitle"><div class="focus-top"><h2 id="focusTitle">今日重点</h2>
 <button data-action="process" class="agent-link">${icon("SparkleFill")}${home.prepared ? "Agent 已整理 " + home.prepared + " 条" : "本机摘录"}${icon("CaretRight")}</button></div>
 ${points ? `<ol>${points}</ol>` : "<p>暂时没有足够依据提炼重点。<br>有待核对的资讯仍保留在日报里。</p>"}</section>`;
}
const topicbar = () =>
  `<div class="tabs" role="group" aria-label="资讯分类">${Object.entries({ all: "全部", ...kinds })
    .map(([key, label]) => {
      const count =
        key === "all" ? home.daily.length : home.daily.filter((s) => s.evidence.kind === key).length;
      return count || key === "all"
        ? `<button aria-pressed="${key === topic}" data-action="topic" data-id="${key}">${label}${key === "all" ? `<span>${count}</span>` : ""}</button>`
        : "";
    })
    .join("")}</div>`;
function article(s) {
  const e = s.evidence,
    id = e.id,
    opened = expanded.has(id),
    saved = !!e.saved_version;
  return `<article id="news-${id}" class="story ${opened ? "opened" : ""}" data-kind="${e.kind}">
 <div class="story-top">
 <button class="thumb" aria-label="查看${esc(s.headline)}" data-action="expand" data-id="${id}" tabindex="-1"><img src="/home-assets/${images[e.kind]}.svg" alt=""></button>
 <div class="copy">
 <div class="byline"><span class="tag ${e.kind}">${kinds[e.kind]}</span>${e.topic ? `<span>${esc(e.topic.replace("-", " "))}</span>` : ""}${s.assessment.preference !== "neutral" ? `<span>${feedbackLabels[s.assessment.preference]}</span>` : ""}</div>
 <h3><button class="title-link" data-action="expand" data-id="${id}" aria-expanded="${opened}" aria-controls="more-${id}">${esc(s.headline)}</button></h3>
 <p>${esc(s.summary)}</p>
 <div class="read-actions"><button class="expand" data-action="expand" data-id="${id}" aria-expanded="${opened}" aria-controls="more-${id}">${opened ? "收起解读" : "展开解读"} ${icon(opened ? "CaretUp" : "CaretDown")}</button>
 <button class="why-mini" data-action="reason" data-id="${id}">${s.assessment.exclusion ? "为何未推荐" : "推荐依据"}</button></div></div>
 <button data-action="save" class="round save ${saved ? "marked" : ""}" data-id="${id}" aria-pressed="${saved}" title="${saved ? "已收藏" : "收藏"}" aria-label="${saved ? "管理收藏" : "收藏"}，${esc(s.headline)}">${icon(saved ? "BookmarkSimpleFill" : "BookmarkSimple")}</button>
 </div><div id="more-${id}" ${opened ? "" : "hidden"}>${opened ? details(s) : ""}</div></article>`;
}
function related(s) {
  const e = s.evidence;
  if (!e.topic || e.kind === "lead") return "";
  const other = home.daily.filter(
    (r) => r.evidence.id !== e.id && r.evidence.topic === e.topic && r.evidence.kind !== "lead",
  );
  if (!other.length) return "";
  return `<section class="similar"><h4>同一版本的其他资料</h4>${other.map((row) => `<button class="related" data-action="focus" data-id="${row.evidence.id}"><span class="tag ${row.evidence.kind}">${kinds[row.evidence.kind]}</span><span>${esc(row.headline)}</span>${icon("ArrowRight")}</button>`).join("")}</section>`;
}
function details(s) {
  const e = s.evidence;
  const facts = {
    scope: "适用范围",
    task: "测试任务",
    conditions: "测试条件",
    comparison: "对照",
    result: "结果",
    limitation: "局限",
  };
  const fields = Object.entries(e.facts)
    .filter(([, v]) => v)
    .map(([k, v]) => `<div><dt>${facts[k]}</dt><dd>${esc(v)}</dd></div>`)
    .join("");
  const quote = s.note?.quote,
    loc = quote ? e.excerpt.indexOf(quote) : -1;
  const text =
    loc < 0
      ? esc(e.excerpt)
      : esc(e.excerpt.slice(0, loc)) +
        `<mark>${esc(quote)}</mark>` +
        esc(e.excerpt.slice(loc + quote.length));
  return `<div class="insight">
 <div class="insight-title">${icon("Sparkle")}${s.note ? "Agent 解读 · " + esc(s.model) : "阅读提示 · 本机整理"}</div>
 ${e.kind === "lead" ? '<div class="warning">此条仍是日报线索，来源或版本待核对。</div>' : ""}
 <div class="points"><section><h4>为什么重要</h4><p>${esc(s.why)}</p></section><section><h4>下一步核对</h4><p>${esc(s.check)}</p></section></div>
 ${fields ? `<dl class="facts">${fields}</dl>` : ""}
 <div class="original"><h4>${icon("Quotes")}Grok Bot 原文摘录</h4><blockquote>${loc < 0 && quote ? "<mark>" + esc(quote) + "</mark><br>" : ""}${text}</blockquote>
 <div class="source-foot"><span>${e.stated_date ? shortDate(e.published_at) + "发布" : "原文未注明发布日期"} · ${clock(e.received_at)} 收录</span>
 <button data-action="original" data-id="${e.id}">查看出处 ${icon("ArrowUpRight")}</button></div></div>
 ${related(s)}<div class="inline-controls">${reaction(s)}<button data-action="save" data-id="${e.id}">${icon("LinkSimple")}${e.project_id ? "查看关联项目" : "收藏到项目"}</button></div></div>`;
}
function reaction(s) {
  return Object.keys(feedbackLabels)
    .map(
      (key) =>
        `<button class="react ${s.assessment.preference === key ? "active" : ""}" data-action="preference" data-id="${s.evidence.id}" data-choice="${key}">${icon(key === "prefer" ? "ThumbsUp" : "ThumbsDown")}${feedbackLabels[key]}</button>`,
    )
    .join("");
}
function feed() {
  const isOlder = home.daily_at && isoDate(home.daily_at) !== home.selected_day;
  const stories = home.daily.filter((s) => topic === "all" || s.evidence.kind === topic);
  return `<div class="heading"><h2 id="dailyTitle">AI 资讯日报</h2><span class="delivery">Grok Bot ${home.daily_at ? " · " + (isOlder ? shortDate(home.daily_at) + " " : "") + clock(home.daily[0]?.evidence.received_at || home.daily_at) + " 送达" : ""}</span>
 <button class="all-link" data-action="nav" data-id="insights">AI 观察 ${icon("ArrowRight")}</button></div>
 ${isOlder ? '<div class="warning">今天的日报还没送达，以下为最近一期。</div>' : ""}
 ${topicbar()}
 <div id="stories">${stories.map(article).join("") || empty("暂时没有这类资讯", "换个分类，或在个人设置中查看数据来源。")}</div>`;
}
function researchView() {
  return `<section class="research" aria-label="今日研究成果"><div class="heading"><h2>今日研究成果</h2><button class="all-link" data-action="nav" data-id="library">知识库 ${icon("ArrowRight")}</button></div>
 ${home.findings.map((row) => `<article class="finding" id="find-${row.id}"><button data-action="entry" data-id="${row.id}"><span class="finding-icon">${icon("FileText")}</span><div><h3>${esc(row.note?.headline || row.title)}</h3><p>${esc(row.note?.summary || row.answer)}</p><small>${clock(row.published_at)} · ${esc(row.tags.slice(0, 3).join(" / "))}</small></div>${icon("CaretRight")}</button></article>`).join("") || empty("今天暂时没有新的研究结论", "只有问题的记录仍可在知识库搜索。")}</section>`;
}
const dueLabel = (due) =>
  due === home.selected_day
    ? "今天"
    : due === isoDate(home.as_of + 86400000)
      ? "明天"
      : due
        ? due.slice(5).replace("-", "/")
        : "未定";
function agenda() {
  if (!home.agenda.length) return "";
  return `<section class="side-section agenda"><div class="side-heading">${icon("CalendarBlank")}<h2>今日安排</h2><button class="round" data-action="nav" data-id="projects" aria-label="全部跟进项目">${icon("ArrowUpRight")}</button></div>
 <div class="schedule">${home.agenda
   .slice(0, 3)
   .map(
     (p) =>
       `<button data-action="project" data-id="${p.id}"><div class="plan-name"><strong>${esc(p.name)}</strong><span class="${p.due && p.due <= home.selected_day ? "urgent" : ""}">${esc(dueLabel(p.due))}</span></div><p>${esc(p.next_step || p.risk || p.stage)}</p></button>`,
   )
   .join("")}</div></section>`;
}
function recommended() {
  const items = home.recommended.map(newsBy).filter(Boolean);
  return `<section class="side-section worth">
 <div class="side-heading">${icon("BookOpen")}<h2>值得一读</h2><button class="round" data-action="rules" aria-label="推荐规则">${icon("Info")}</button></div>
 ${
   items
     .map(
       (
         s,
       ) => `<div class="pick"><button class="pick-title" data-action="focus" data-id="${s.evidence.id}">${esc(s.evidence.title)}</button>
 <button class="reason-link" data-action="reason" data-id="${s.evidence.id}" title="查看推荐理由，${esc(s.evidence.title)}"><span>${esc(s.assessment.reason)}</span>${icon("CaretRight")}</button></div>`,
     )
     .join("") || '<p class="muted">没有达到推荐条件的内容。待核线索仍可在日报阅读。</p>'
 }
 </section>`;
}
function cover(item) {
  const noon = item.kind === "noon";
  return `<button class="issue ${noon ? "noon" : "evening"}" data-action="issue" data-id="${item.cutoff}"><span>${noon ? "午报" : "晚报"}</span><small>${isoDate(item.cutoff).slice(5).replace("-", ".")}</small></button>`;
}
function historyView() {
  if (!home.history.length) return "";
  return `<section class="side-section past"><div class="side-heading">${icon("ClockCounterClockwise")}<h2>往期简报</h2><button class="round" data-action="nav" data-id="issues" aria-label="所有简报">${icon("ArrowUpRight")}</button></div><div class="covers">${home.history.slice(0, 2).map(cover).join("")}</div></section>`;
}
function paint() {
  app.innerHTML = `<div class="primary">${focusView()}<section id="daily" aria-labelledby="dailyTitle" tabindex="-1">${feed()}</section>${researchView()}</div>
 <aside class="rail" aria-label="今日阅读辅助">${agenda()}${recommended()}${historyView()}</aside>`;
  app.setAttribute("aria-busy", "false");
}
async function reload() {
  home = await api("home");
  if (topic !== "all" && !home.daily.some((s) => s.evidence.kind === topic)) topic = "all";
  shell();
  paint();
}
async function load() {
  try {
    await reload();
  } catch {
    app.setAttribute("aria-busy", "false");
    app.innerHTML = `<div class="start fail">暂时无法读取本机资料。<button class="solid" data-action="retry">重新加载</button></div>`;
  }
}
function openStory(id) {
  closePanel();
  const story = newsBy(id);
  if (!story) {
    const el = $("#find-" + id);
    if (el) {
      el.scrollIntoView({ block: "center" });
      $("button", el).focus({ preventScroll: true });
    }
    return;
  }
  if (topic !== "all" && story.evidence.kind !== topic) topic = "all";
  expanded.add(id);
  $("#daily").innerHTML = feed();
  const el = $("#news-" + id);
  el.scrollIntoView({ block: "start" });
  $(".title-link", el).focus({ preventScroll: true });
}
function toggleStory(id, target) {
  const el = $("#news-" + id);
  if (expanded.has(id)) expanded.delete(id);
  else expanded.add(id);
  const top = el.getBoundingClientRect().top;
  const name = target.classList.contains("title-link") ? ".title-link" : ".expand";
  el.outerHTML = article(newsBy(id));
  const next = $("#news-" + id);
  $(name, next).focus({ preventScroll: true });
  if (!expanded.has(id)) return;
  if (top > window.innerHeight * 0.3 || top < 0) next.scrollIntoView({ block: "start" });
}

function show(title, body, opts = {}) {
  if (!panel.open) {
    lastTrigger = document.activeElement;
    modalStack = [];
  } else if (!opts.replace) {
    modalStack.push({
      children: [...panel.childNodes],
      top: $(".modal-body", panel)?.scrollTop || 0,
      className: panel.className,
    });
  }
  panel.className = opts.className || "";
  panel.innerHTML = `<header class="modal-top">${modalStack.length ? `<button class="round" data-action="back" aria-label="返回">${icon("ArrowLeft")}</button>` : ""}<h2 id="dialogTitle">${esc(title)}</h2><button class="round" data-action="close" aria-label="关闭">${icon("X")}</button></header><div class="modal-body">${body}</div>`;
  if (!panel.open) panel.showModal();
  const input = $("[autofocus]", panel);
  if (input) input.focus();
  else $(".modal-top button", panel).focus({ preventScroll: true });
}
function closePanel() {
  navVersion++;
  lookupVersion++;
  if (panel.open) panel.close();
}
panel.addEventListener("close", () => {
  modalStack = [];
  panel.innerHTML = "";
  if (lastTrigger?.isConnected && document.activeElement === document.body)
    lastTrigger.focus({ preventScroll: true });
});
panel.addEventListener("click", (event) => {
  if (event.target !== panel) return;
  const r = panel.getBoundingClientRect();
  if (
    event.clientX < r.left ||
    event.clientX > r.right ||
    event.clientY < r.top ||
    event.clientY > r.bottom
  )
    closePanel();
});
function back() {
  const old = modalStack.pop();
  if (!old) {
    closePanel();
    return;
  }
  navVersion++;
  panel.replaceChildren(...old.children);
  panel.className = old.className;
  $(".modal-body", panel).scrollTop = old.top;
  $(".modal-top button", panel).focus({ preventScroll: true });
}
const bar = (html) => `<footer class="buttons">${html}</footer>`;
const btn = (text, action, id = "", type = "plain") =>
  `<button class="${type}" data-action="${action}" data-id="${esc(id)}">${esc(text)}</button>`;
const pairLine = (title, text) =>
  `<div class="pair-line"><span>${esc(title)}</span><strong>${esc(text)}</strong></div>`;
const jump = (type, id, i, title, desc) =>
  `<button class="line" data-action="${type}" data-id="${esc(id)}">${icon(i)}<span><strong>${esc(title)}</strong>${desc ? `<small>${esc(desc)}</small>` : ""}</span>${icon("CaretRight")}</button>`;
const summaryCard = (heading, description) =>
  `<div class="summary-card"><h3>${esc(heading)}</h3><p>${esc(description)}</p></div>`;
function reasons(s) {
  const a = s.assessment;
  show(
    a.exclusion ? "为什么没进推荐" : "为什么值得读",
    `<h3 class="dialog-head">${esc(s.headline)}</h3>
 <p class="explain">${esc(a.exclusion || a.reason)}</p>
 <div class="score"><strong>${a.score}<small> / 100</small></strong><span>${home.active_projects ? "按 5 项计算" : "未跟进项目，按其余 4 项折算"}</span></div>
 <div class="factors">${a.factors.map((f) => `<div class="factor"><div><span>${esc(f.name)}</span><meter min="0" max="${f.possible}" value="${f.points}"></meter><b>${f.points} / ${f.possible}</b></div><p>${esc(f.basis)}</p></div>`).join("")}</div>
 <button class="text" data-action="rules">查看完整推荐规则 ${icon("CaretRight")}</button>
 <div class="inline-controls">${reaction(s)}${btn("回到正文", "focus", s.evidence.id, "solid")}</div>`,
  );
}
function rules() {
  const factors = home.daily[0]?.assessment.factors || [];
  show(
    "推荐规则",
    `${summaryCard("先查出处，再按相关性排序", "每次从整期日报挑选最多 3 条。个人反馈、待核线索、缺少原文链接和条件不全的评测只在正文中保留。")}
 <h3 class="subhead">本次试读采用的权重</h3>
 ${factors.map((f) => pairLine(f.name, f.possible + " 分")).join("")}
 <p class="muted">${home.active_projects ? "项目只看你主动跟进、明确关联的内容及任务里相同的主题。" : "目前没有跟进的项目，按其余四项的得分比例折算为百分制。"}推荐线为 ${home.threshold} 分。分数反映阅读优先级，原文真实性仍需核对。</p>
 <p class="muted">确认“感兴趣”会让匹配项优先，“少看这类”会将匹配项移出推荐。原资讯始终保留，点击和停留时间不用于建立偏好。</p>
 ${bar(btn("查看阅读偏好", "preferences") + btn("知道了", "back", "", "solid"))}`,
  );
}
function original(s) {
  const e = s.evidence;
  show(
    "查看出处",
    `<div class="eyebrow">Grok Bot 日报 · ${kinds[e.kind]}</div>
 <h3 class="dialog-head">${esc(e.title)}</h3>
 <blockquote class="quote">${esc(e.excerpt)}</blockquote>
 ${s.note ? `<h3 class="subhead">整理 Agent 引用的原句</h3><p>${esc(s.note.quote)}</p>` : ""}
 ${pairLine("收录时间", shortDate(e.received_at) + " " + clock(e.received_at))}${pairLine("发布日期", e.stated_date ? shortDate(e.published_at) : "原文未注明")}
 ${e.url ? `<div class="source-url">${icon("LinkSimple")}<code>${esc(e.url)}</code></div>` : '<p class="warning">没有可用的原文链接。</p>'}
 ${home.demonstration ? '<p class="muted">这里使用虚构资料，示例链接不访问外网。</p>' : ""}
 ${bar((e.origin_ids.length ? btn("本期日报原件", "entry", e.origin_ids[0]) : "") + btn("回到正文", "focus", e.id, "solid"))}`,
  );
}
function saveView(s) {
  const e = s.evidence;
  show(
    e.saved_version ? "管理收藏" : "收藏这条资讯",
    `<h3 class="dialog-head">${esc(s.headline)}</h3>
 <p>收藏后可在收藏夹中回看正文和出处。也可以关联到正在跟进的项目。</p>
 <label class="field">关联项目<select id="saveProject"><option value="">只收藏，不关联</option>
 ${home.agenda.map((p) => `<option value="${p.id}" ${p.id === e.project_id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>
 ${bar((e.saved_version ? btn("移出收藏", "forget", e.id, "danger") : btn("取消", "back")) + btn(e.saved_version ? "保存关联" : "确认收藏", "commit-save", e.id, "solid"))}`,
  );
}
async function savedAction(id, remove) {
  const e = newsBy(id).evidence;
  const data = { version: e.saved_version, confirm: true };
  if (!remove) {
    data.article_version = e.version;
    data.project_id = $("#saveProject").value || null;
  }
  await api("bookmarks/" + id, remove ? "DELETE" : "PUT", data);
  closePanel();
  await reload();
  toast(remove ? "已移出收藏夹" : "已保存到收藏夹");
}
function preferenceView(s, choice) {
  const a = s.assessment,
    p = home.preferences;
  const word = a.keyword;
  const clear = (choice === "prefer" ? p.prefer : p.reduce).includes(word);
  const label = clear ? "取消这条偏好" : feedbackLabels[choice];
  show(
    "确认阅读偏好",
    `${summaryCard(label + " · " + word, clear ? "这个关键词将恢复默认排序。" : choice === "prefer" ? "同主题且符合推荐条件的资讯会优先出现。" : "相关内容会移出推荐，日报原文与知识库仍然保留。")}
 <p>${p.state === "paused" ? "保存将恢复已暂停的阅读偏好。" : ""}仅在本机保存这条明确选择，不改变资料来源或项目状态。</p>
 ${bar(btn("取消", "back") + btn("确认保存", "commit-" + choice, s.evidence.id, "solid"))}`,
  );
}
async function changePreference(s, choice) {
  const p = home.preferences,
    w = s.assessment.keyword;
  const next = {
    confirm: true,
    version: p.version,
    days: p.days,
    prefer: p.prefer.filter((v) => v !== w),
    reduce: p.reduce.filter((v) => v !== w),
  };
  if (!p[choice].includes(w)) next[choice].push(w);
  if (next[choice].length > 6) throw Error("每组最多保留 6 条，请先在阅读偏好中移除一条。");
  if (next.prefer.length + next.reduce.length || next.days !== null)
    await api("preferences", "PUT", next);
  else await api("preferences", "DELETE", { confirm: true, version: p.version });
  closePanel();
  await reload();
  toast("偏好已保存，首页已重新排序");
}
function preferencesView() {
  const p = home.preferences;
  const preferenceList = (key) =>
    p[key].length
      ? `<div class="chips">${p[key].map((t) => `<span>${esc(t)}</span>`).join("")}</div>`
      : '<p class="muted">还没有选择主题</p>';
  show(
    "阅读偏好",
    `<p>只使用你明确确认的主题。${p.state === "paused" ? "当前已暂停。" : ""}</p>
 <h3 class="subhead">感兴趣</h3>${preferenceList("prefer")}
 <h3 class="subhead">少看这类</h3>${preferenceList("reduce")}
 ${p.state !== "empty" ? bar(btn("清空偏好", "clear-prefs", "", "danger") + btn(p.state === "paused" ? "恢复偏好" : "暂停偏好", "pause-prefs", "", "solid")) : bar(btn("回到首页", "close", "", "solid"))}`,
  );
}
async function preferenceAction(clear) {
  const p = home.preferences;
  if (clear) await api("preferences", "DELETE", { version: p.version, confirm: true });
  else
    await api("preferences/pause", "POST", {
      version: p.version,
      confirm: true,
      paused: p.state !== "paused",
    });
  closePanel();
  await reload();
  toast(clear ? "已清空偏好" : p.state === "paused" ? "阅读偏好已恢复" : "阅读偏好已暂停");
}
function processView() {
  const prepared = home.daily.filter((s) => s.note);
  const model = prepared[0]?.model;
  show(
    "整理过程",
    `<div class="summary-card status-card"><div class="insight-title">${icon("SparkleFill")}信息整理 Agent</div>
 <h3>${prepared.length ? "已整理 " + prepared.length + " 条日报摘录" : "正在使用本机摘录"}</h3>
 <p>${prepared.length ? "ChatGPT 订阅 · " + esc(model) + " · 已保存到本机" : "本次未调用模型"}。刷新或展开不会再次请求模型。</p></div>
 <div class="pipeline"><div><b>1</b><span><strong>采集与分拣</strong><p>${home.daily.length} 条日报资讯，${home.findings.length} 条研究成果。${home.query_only} 条只保留问题供检索，合并 ${home.duplicates} 条重复内容。</p></span></div>
 <div><b>2</b><span><strong>按出处整理</strong><p>${home.demonstration ? "本次使用虚构材料和本机摘录，不会向模型发送内容。" : "只把预览中确认的摘录交给订阅模型。"}每条结果都要能找回原句。</p></span></div>
 <div><b>3</b><span><strong>在本机排序</strong><p>共 ${home.recommended.length} 条进入推荐。个人反馈和待核线索仍可在正文阅读。</p></span></div></div>
 ${jump("trial", "", "Funnel", "试一段对话", "在本机测试哪些内容会被收录")}
 ${jump("rules", "", "SlidersHorizontal", "推荐依据", "查看各项权重和阅读偏好")}
 ${prepared.length ? '<h3 class="subhead">逐条核对原文与解读</h3>' : ""}
 ${prepared.map((s) => jump("compare", s.evidence.id, "Quotes", s.headline, kinds[s.evidence.kind])).join("")}`,
  );
}
function compare(s) {
  show(
    "原文与解读",
    `<h3 class="dialog-head">${esc(s.headline)}</h3><p>${esc(s.summary)}</p>${details(s)}`,
  );
}
/** @type {Array<[string, string, string[]]>} */
const examples = [
  ["测试命令", "测试命令：npm run build", []],
  ["过程消息", "为什么语音识别在地铁里会出错？", ["我已找到两份环境测试记录，正在核实采样条件。"]],
  [
    "正式回答",
    "为什么语音识别在地铁里会出错？",
    [
      "我已找到两份环境测试记录，正在核实采样条件。",
      "列车噪声会掩盖部分音素，导致模型更难区分人名和相近的词。",
    ],
  ],
  [
    "多条回答",
    "为什么语音识别在地铁里会出错？",
    ["背景噪声会遮蔽部分音素。", "可能与训练数据中的场景分布有关。"],
  ],
];
function trialView() {
  show(
    "试一段对话",
    `<p class="muted">只用本机的采集规则试分拣，内容不会写入资料库或发送给模型。</p>
 <div class="chips examples">${examples.map(([t], i) => btn(t, "example", String(i))).join("")}</div>
 <label class="field">用户消息<textarea id="question" maxlength="500" rows="2"></textarea></label>
 <label class="field">助手回复（每行一条，最多 4 条）<textarea id="answer" maxlength="800" rows="4"></textarea></label>
 <div id="verdict" role="status"></div>${bar(btn("试分拣", "check", "", "solid"))}`,
  );
  return example(2);
}
async function example(i) {
  const [, q, a] = examples[i];
  $("#question").value = q;
  $("#answer").value = a.join("\n");
  $$(".examples button").forEach((b, k) => b.setAttribute("aria-pressed", i === k));
  await runTrial();
}
let trialToken = 0;
async function runTrial() {
  const n = ++trialToken;
  const question = $("#question").value.trim(),
    answers = $("#answer")
      .value.split("\n")
      .map((s) => s.trim())
      .filter(Boolean);
  if (!question || answers.length > 4) throw Error("请填写一条用户消息，回复最多 4 条。");
  const verdict = await api("home/check", "POST", { question, answers });
  if (n !== trialToken || !$("#verdict")) return;
  $("#verdict").innerHTML =
    summaryCard(
      { filtered: "不收录", searchable: "只在知识库检索", paired: "研究成果候选" }[verdict.state],
      verdict.reason,
    ) + (verdict.answer ? `<blockquote class="quote">${esc(verdict.answer)}</blockquote>` : "");
}

const locations = {
  system: ["系统应用程序", "所有用户共用的应用程序目录"],
  personal: ["我的应用程序", "当前用户的应用程序目录"],
  commands: ["常用命令行工具", "只查已知工具的常用安装位置"],
};
const catalog = [
  {
    key: "orca",
    name: "Orca",
    place: "system",
    desc: "研究问题和对应回答",
  },
  {
    key: "grok",
    name: "Grok Bot",
    place: "personal",
    desc: "只读取每日资讯",
  },
  {
    key: "codex",
    name: "Codex",
    place: "commands",
    desc: "用户选定的研究记录",
  },
  { key: "chat", name: "ChatGPT", place: "system", desc: "指定的对话导出文件" },
];

const guideKey = "shizhi-home-preview-v1";
const initialGuide = () => ({ step: 0, scope: Object.keys(locations), grants: {}, allow: false });
function getGuide() {
  try {
    const value = JSON.parse(localStorage.getItem(guideKey));
    if (!value || !Array.isArray(value.scope) || !value.grants) return initialGuide();
    const grants = {};
    for (const app of catalog) {
      const plan = readPlan(value.grants[app.key], app.key);
      if (plan) grants[app.key] = plan;
    }
    return {
      scope: Object.keys(locations).filter((k) => value.scope.includes(k)),
      grants,
      allow: value.allow === true,
      step: 0,
    };
  } catch {
    return initialGuide();
  }
}
let guide = getGuide(),
  draft = {};
function remember(value) {
  try {
    localStorage.setItem(guideKey, JSON.stringify({ ...value, step: 0 }));
  } catch {
    throw Error("浏览器无法保存设置，请允许本机存储后再试。");
  }
}
function planIcon(plan) {
  return { interval: "Clock", fixed: "CalendarDots", manual: "ArrowClockwise", unset: "PencilSimple" }[
    plan.mode
  ];
}
function planButton(app, plan, enabled) {
  const label = describePlan(plan),
    compact = describePlan(plan, true);
  const display =
    plan.mode === "fixed" && plan.times.length === 2
      ? esc(compact.split(" ")[0]) +
        ' <small class="clock-pair">' +
        esc(plan.times.join(" · ")) +
        "</small>"
      : esc(compact);
  return `<button class="open-plan" data-action="edit-grant" data-id="${app.key}" id="freq-${app.key}"
      aria-label="${app.name} 收集频率，${esc(compact)}" title="${esc(label)}" ${enabled ? "" : "disabled"}>
      ${icon(planIcon(plan))}<span>${display}</span>${icon("CaretRight")}</button>`;
}
function grantRow(app) {
  const chosen = !!guide.grants[app.key];
  const plan = draft[app.key] || initialPlan(app.key);
  return `<div class="app-grant"><label class="choice">
      <input type="checkbox" name="grant" value="${app.key}" ${chosen ? "checked" : ""}>
      <span><b>${app.name}${!guide.scope.includes(app.place) ? " · 已有授权" : ""}</b><small>${app.desc}</small></span></label>
      ${planButton(app, plan, chosen)}</div>`;
}
function editFrequency(key = "", context = "sample") {
  const sample = context === "sample",
    wizard = context === "wizard";
  const source = catalog.find((c) => c.key === key);
  const saved = getGuide();
  if (!sample && (!source || !(wizard ? guide : saved).grants[key])) return;
  const original = sample
    ? { mode: "fixed", days: [1, 3, 5], times: ["08:30", "18:00"] }
    : (wizard ? guide : saved).grants[key];
  openFrequency({
    title: sample ? "试设收集频率" : source.name + " · 收集频率",
    original,
    context,
    ui: { show, back, icon, esc, api, panel, clock, when, isoDate, handleError },
    onApply(plan) {
      if (sample) {
        back();
        return;
      }
      if (wizard) {
        draft[key] = plan;
        guide.grants[key] = plan;
        back();
        $("#freq-" + key).outerHTML = planButton(source, plan, true);
        $("#freq-" + key).focus({ preventScroll: true });
      } else {
        const current = getGuide();
        if (JSON.stringify(current.grants[key]) !== JSON.stringify(original)) {
          throw Error("这个来源已在其他页面调整，请重新打开数据来源。");
        }
        current.grants[key] = confirmedPlan(plan);
        remember(current);
        back();
        sources(true);
        $('[data-action="edit-saved"][data-id="' + key + '"]', panel)?.focus({ preventScroll: true });
      }
    },
  });
}
panel.addEventListener("cancel", (event) => {
  if ($("#frequency-editor", panel) && modalStack.length) {
    event.preventDefault();
    back();
  }
});
function settings() {
  const saved = getGuide();
  show(
    "个人设置",
    `<div class="profile"><span class="avatar"></span><div><h3>我的拾知</h3><p>本机体验库 · 使用虚构资料</p></div></div>
 ${jump("sources", "", "Database", "数据来源", Object.keys(saved.grants).length ? Object.keys(saved.grants).length + " 个模拟来源 · 设置收集频率" : saved.allow ? "已模拟授权发现" : "设置收集频率与读取范围")}
 ${jump("preferences", "", "SlidersHorizontal", "阅读偏好", { active: "已启用", paused: "已暂停", empty: "未设置" }[home.preferences.state])}
 ${jump("process", "", "Sparkle", "信息整理 Agent", "查看本机摘录与整理过程")}
 ${jump("trial", "", "Funnel", "试一段对话", "查看采集规则如何分拣")}
 <p class="muted small">这里的授权仅用于演示。体验版不会扫描电脑，也不会改变正式应用的授权或个人资料。</p>`,
  );
}
function sources(replace = false) {
  const v = getGuide(),
    granted = catalog.filter((c) => v.grants[c.key]);
  show(
    "数据来源",
    `${summaryCard(granted.length ? "按来源调整收集频率" : "决定收集什么，何时收集", granted.length ? "点来源就能修改收集时间。改频率不会更改其他来源或模型权限。" : "先选择查找范围，再分别授权发现应用和读取内容。每个来源都可以单独安排时间。")}
 ${granted.length ? "" : `<button class="plan-link" data-action="plan-sample">${icon("Clock")}试设收集频率 ${icon("CaretRight")}</button>`}
 <h3 class="subhead">已选择的模拟来源</h3>
 ${granted.length ? granted.map((c) => jump("edit-saved", c.key, planIcon(v.grants[c.key]), c.name, describePlan(v.grants[c.key]))).join("") : '<p class="muted">尚未允许读取任何应用。</p>'}
 <h3 class="subhead">发现应用</h3>
 ${pairLine("启动时检查", v.allow ? "模拟开启" : "关闭")}
 ${v.allow ? `<p class="muted">${v.scope.map((k) => locations[k][0]).join("、")}</p>` : ""}
 <p class="muted small">关闭发现不会撤回已有的读取授权。可在调整授权时取消选择。这里只是演示，不会扫描电脑。</p>
 ${bar((v.allow ? btn("关闭模拟发现", "stop-guide") : "") + btn(v.allow || granted.length ? "调整授权" : "体验首次授权", "start-guide", "", "solid"))}`,
    { replace },
  );
}
function startGuide() {
  guide = getGuide();
  draft = { ...guide.grants };
  guide.step = 1;
  guideStep(false);
}
function guideStep(replace = true) {
  const step = guide.step;
  const scope = guide.scope;
  const choices = catalog.filter((c) => scope.includes(c.place) || guide.grants[c.key]);
  const progress = `<div class="steps">${["了解风险", "选择范围", "授权发现", "选择来源"].map((t, i) => `<div class="${step === i + 1 ? "current" : step > i + 1 ? "passed" : ""}"><i>${step > i + 1 ? icon("Check") : i + 1}</i><span>${t}</span></div>`).join("")}</div>`;
  const content = {
    1: `<div class="privacy-lead">${icon("ShieldCheck")}<h3>由你决定拾知能看到什么</h3></div>
 <p>发现应用只检查选定位置的应用名称、标识和图标。应用清单可能暴露你的使用习惯，只保存在本机。</p>
 <p>发现应用后，仍需逐项选择要读取的内容。研究对话可能包含个人信息。交给订阅模型整理时，还需单独核对摘录并确认发送。</p>`,
    2: `<h3>允许在哪些位置查找？</h3><p class="muted">可以取消任意一项。不会扫描整个磁盘。</p>
 ${Object.entries(locations)
   .map(
     ([k, [name, desc]]) =>
       `<label class="choice"><input type="checkbox" name="scope" value="${k}" ${scope.includes(k) ? "checked" : ""}><span><b>${name}</b><small>${desc}</small></span></label>`,
   )
   .join("")}`,
    3: `<h3>确认发现范围</h3><p>你选择了 ${scope.length} 个位置。开启后会模拟一次查找，并记住启动时的选择。随时可以在数据来源中关闭。</p>
 <div class="summary-card">${scope.map((k) => `<p>${icon("CheckCircle")} ${locations[k][0]}</p>`).join("")}</div>
 <p class="muted">此步骤不读取聊天记录、资料文件或账号凭据，也不授权外发。</p>`,
    4: `<h3>选择允许读取的内容</h3><p class="muted">勾选来源后，点右侧设置收集频率。每个来源单独生效。</p>
 ${choices.map(grantRow).join("")}
 <p class="muted small">按上海时间计算。调整收集频率不会自动把内容发送给模型。</p>`,
  }[step];
  show(
    "首次授权演示",
    `${progress}<div class="guide-content">${content}</div>
 <div class="demo-note">${icon("Info")}仅模拟操作，不会真正扫描或读取资料</div>
 ${bar(btn("跳过", "skip-guide", "", "quiet") + (step > 1 ? btn("上一步", "prev-guide") : "") + btn(["", "我已了解", "下一步", "授权模拟发现", "确认模拟授权"][step], "advance-guide", "", "solid"))}`,
    { replace, className: "wizard" },
  );
}
function guideNext() {
  if (guide.step === 2) {
    const chosen = $$('input[name="scope"]:checked', panel).map((f) => f.value);
    if (!chosen.length) throw Error("请选择一个范围，或直接跳过。");
    const saved = getGuide();
    for (const app of catalog) {
      if (!chosen.includes(app.place) && !saved.grants[app.key]) delete guide.grants[app.key];
    }
    guide.scope = chosen;
  }
  if (guide.step === 3) {
    guide.allow = true;
    remember({ ...getGuide(), scope: guide.scope, allow: true });
  }
  if (guide.step === 4) {
    const grants = Object.fromEntries(
      Object.entries(guide.grants).map(([key, plan]) => [key, confirmedPlan(plan)]),
    );
    remember({ ...guide, grants });
    closePanel();
    toast("模拟授权已保存，可在个人设置中调整");
    return;
  }
  guide.step++;
  guideStep();
}
function entryRows(items) {
  return items
    .map((r) =>
      jump(
        "entry",
        r.id,
        "FileText",
        r.title,
        r.missing && !r.excerpt ? "仅有问题 · 暂无可靠回答" : r.excerpt || "查看资料",
      ),
    )
    .join("");
}
function asLibraryEntry(row) {
  show(
    "知识库原文",
    `<div class="eyebrow">${shortDate(row.published_at)} · ${row.category === "question" ? "研究问答" : "原始资料"}</div><h3 class="dialog-head">${esc(row.title)}</h3>
 ${row.body ? `<p class="verbatim">${esc(row.body)}</p>` : '<p class="warning">仅保留问题，暂无可确认的回答。不会据此生成结论。</p>'}
 <h3 class="subhead">资料来源</h3>${row.sources.map((o) => pairLine(o.locator, shortDate(o.observed_at))).join("")}
 ${bar(btn("返回", "back") + btn(row.favorite ? "取消收藏" : "收藏到知识库", "star-entry", row.id, "solid"))}`,
  );
}
async function libraryView(search = false) {
  const n = ++navVersion;
  const list = await api("library");
  if (n !== navVersion) return;
  show(
    search ? "搜索拾知" : "知识库",
    `<label class="query">${icon("MagnifyingGlass")}<input id="q" autofocus maxlength="140" type="search" placeholder="搜索资讯、研究问题或回答" aria-label="搜索关键词"></label>
 <div id="matches">${
   search
     ? '<h3 class="subhead">近期资讯</h3>' +
       home.daily
         .slice(0, 3)
         .map((s) => jump("focus", s.evidence.id, "Article", s.headline, kinds[s.evidence.kind]))
         .join("")
     : ""
 }
 <h3 class="subhead">知识库 · ${list.total} 条</h3>${entryRows(list.items) || empty("没有资料", "授权来源后，可以在这里搜索研究。")}</div>`,
  );
}
let typeTimer,
  lookupVersion = 0;
async function lookup(value, version) {
  const response = await api("library?q=" + encodeURIComponent(value));
  if (version !== lookupVersion || !$("#matches")) return;
  const hits = home.daily.filter((s) =>
    [s.headline, s.summary, s.evidence.title, s.evidence.excerpt]
      .join(" ")
      .toLowerCase()
      .includes(value.toLowerCase()),
  );
  $("#matches").innerHTML =
    (hits.length
      ? '<h3 class="subhead">日报资讯</h3>' +
        hits
          .map((s) => jump("focus", s.evidence.id, "Article", s.headline, kinds[s.evidence.kind]))
          .join("")
      : "") +
      (response.total
        ? `<h3 class="subhead">知识库 · ${response.total} 条</h3>` + entryRows(response.items)
        : "") || empty("没有匹配结果", "换一个关键词试试。");
}
function issueView(item) {
  const i = item.issue;
  const rows = item.news.filter((n) => n.state === "available"),
    finds = item.items.filter((r) => r.state === "available" && !r.missing);
  show(
    shortDate(i.cutoff) + (i.kind === "noon" ? " · 拾知午报" : " · 拾知晚报"),
    `<div class="archive-label">${icon("Clock")} ${clock(i.cutoff)} 截止 · 保留当时的内容</div>
 ${rows.length ? '<h3 class="subhead">AI 资讯</h3>' : ""}${rows.map((n) => `<div class="excerpt"><strong>${esc(n.title)}</strong><p>${esc(n.excerpt)}</p></div>`).join("")}
 ${finds.length ? '<h3 class="subhead">研究摘录</h3>' : ""}${finds.map((n) => `<div class="excerpt"><strong>${esc(n.title)}</strong><p>${esc(n.excerpt)}</p></div>`).join("")}
 ${item.actions.length ? '<h3 class="subhead">当时的项目安排</h3>' : ""}${item.actions.map((p) => pairLine(p.name, p.next_step)).join("")}
 ${!rows.length && !finds.length && !item.actions.length ? empty("这期没有新增资料", "尚未收录有出处的内容。") : ""}`,
  );
}
async function navigate(id) {
  switch (id) {
    case "home":
      closePanel();
      topic = "all";
      expanded.clear();
      paint();
      window.scrollTo({ top: 0 });
      break;
    case "issues":
      show(
        "每日简报",
        home.history
          .map(
            (t) =>
              `<button class="cover-row" data-action="issue" data-id="${t.cutoff}"><span class="issue ${t.kind === "noon" ? "noon" : "evening"}"><span>${t.kind === "noon" ? "午报" : "晚报"}</span><small>${isoDate(t.cutoff).slice(5).replace("-", ".")}</small></span><strong>${shortDate(t.cutoff)} · ${dateWord(t.cutoff)}</strong><span>${clock(t.cutoff)}</span>${icon("CaretRight")}</button>`,
          )
          .join("") || empty("还没有简报", "每天中午和傍晚整理两期。"),
      );
      break;
    case "projects": {
      const response = await api("projects");
      show(
        "项目跟进",
        response.projects
          .filter((p) => p.state === "active")
          .map((p) => jump("project", p.id, "Stack", p.name, p.stage + " · " + p.next_step))
          .join("") || empty("没有跟进中的项目", "只有明确选择跟进的项目才会出现在首页。"),
      );
      break;
    }
    case "library":
      return libraryView();
    case "insights":
      show(
        "AI 观察",
        Object.entries(kinds)
          .map(([key, t]) => {
            const rows = home.daily.filter((s) => s.evidence.kind === key);
            return rows.length
              ? `<h3 class="subhead">${t}</h3>${rows.map((s) => jump("focus", s.evidence.id, "Article", s.headline, s.summary)).join("")}`
              : "";
          })
          .join("") || empty("还没有资讯", "请在数据来源中查看设置。"),
      );
      break;
    case "methods": {
      const result = await api("methods");
      show(
        "方法库",
        result.items.map((m) => jump("method", m.key, "Compass", m.title, m.applies)).join(""),
      );
      break;
    }
    case "saved": {
      const [bookmarks, entries] = await Promise.all([api("bookmarks"), api("library?favorite=true")]);
      const body =
        bookmarks.items
          .map((m) =>
            jump(
              newsBy(m.target) ? "focus" : "saved-item",
              m.target,
              "BookmarkSimpleFill",
              m.title,
              m.project_name || m.source,
            ),
          )
          .join("") + entryRows(entries.items);
      show("收藏夹", body || empty("还没有收藏", "在日报右上角点书签，或从知识库原文中收藏资料。"));
      break;
    }
  }
}

async function act(target) {
  const { action, id, choice } = target.dataset;
  switch (action) {
    case "retry":
      return load();
    case "nav":
      return navigate(id);
    case "menu":
      show(
        "拾知",
        `<nav class="mobile-nav">${navigationItems()}<button data-action="process">${icon("Sparkle")}整理过程</button><button data-action="settings">${icon("GearSix")}个人设置</button></nav>`,
      );
      break;
    case "back":
      back();
      break;
    case "close":
      closePanel();
      break;
    case "search":
      return libraryView(true);
    case "topic":
      topic = id;
      $("#daily").innerHTML = feed();
      $(".tabs [aria-pressed=true]").focus({ preventScroll: true });
      $(".tabs [aria-pressed=true]").scrollIntoView({ inline: "nearest", block: "nearest" });
      break;
    case "expand":
      toggleStory(id, target);
      break;
    case "focus":
      openStory(id);
      break;
    case "reason":
      reasons(newsBy(id));
      break;
    case "original":
      original(newsBy(id));
      break;
    case "rules":
      rules();
      break;
    case "save":
      saveView(newsBy(id));
      break;
    case "commit-save":
      return savedAction(id, false);
    case "forget":
      return savedAction(id, true);
    case "preference":
      preferenceView(newsBy(id), choice);
      break;
    case "commit-prefer":
      return changePreference(newsBy(id), "prefer");
    case "commit-reduce":
      return changePreference(newsBy(id), "reduce");
    case "preferences":
      preferencesView();
      break;
    case "pause-prefs":
      return preferenceAction(false);
    case "clear-prefs":
      show(
        "清空偏好",
        `<p>将移除已保存的阅读主题和临期偏好，并恢复默认排序。收藏和原资料会保留。</p>${bar(btn("取消", "back") + btn("确认清空", "confirm-clear", "", "danger"))}`,
      );
      break;
    case "confirm-clear":
      return preferenceAction(true);
    case "process":
      processView();
      break;
    case "compare":
      compare(newsBy(id));
      break;
    case "trial":
      return trialView();
    case "check":
      return runTrial();
    case "example":
      return example(Number(id));
    case "settings":
      settings();
      break;
    case "sources":
      sources();
      break;
    case "plan-sample":
      return editFrequency();
    case "edit-grant":
      return editFrequency(id, "wizard");
    case "edit-saved":
      return editFrequency(id, "saved");
    case "start-guide":
      startGuide();
      break;
    case "stop-guide":
      remember({ ...getGuide(), allow: false });
      sources(true);
      break;
    case "prev-guide":
      guide.step--;
      guideStep();
      break;
    case "advance-guide":
      guideNext();
      break;
    case "skip-guide":
      closePanel();
      toast("已跳过，可在个人设置中继续");
      break;
    case "entry":
      asLibraryEntry(await api("library/" + id));
      break;
    case "star-entry": {
      const r = await api("library/" + id);
      show(
        r.favorite ? "移出收藏夹" : "收藏到知识库",
        `<p>${esc(r.title)}</p>${bar(btn("取消", "back") + btn(r.favorite ? "确认移出" : "确认收藏", "star-confirm", id, "solid"))}`,
      );
      $("#panel [data-action=star-confirm]").dataset.version = String(r.version);
      $("#panel [data-action=star-confirm]").dataset.favorite = r.favorite ? "no" : "yes";
      break;
    }
    case "star-confirm": {
      await api("library/" + id, "PATCH", {
        version: Number(target.dataset.version),
        confirm: true,
        favorite: target.dataset.favorite === "yes",
      });
      closePanel();
      await reload();
      toast("已更新收藏夹");
      break;
    }
    case "saved-item": {
      const m = (await api("bookmarks")).items.find((m) => m.target === id);
      if (m) show(m.title, `<p>${esc(m.excerpt)}</p>${pairLine("来源", m.source)}`);
      break;
    }
    case "project": {
      const p = await api("projects/" + id);
      show(
        p.name,
        `${summaryCard("下一步", p.next_step || "还未设置")}${pairLine("阶段", p.stage || "未设置")}${pairLine("截止日期", p.due || "未设置")}
   ${p.risk ? pairLine("需要留意", p.risk) : ""}<h3 class="subhead">已关联的资讯</h3>
   ${
     home.daily
       .filter((s) => s.evidence.project_id === id)
       .map((s) => jump("focus", s.evidence.id, "Article", s.headline, s.summary))
       .join("") || '<p class="muted">在日报里点收藏，可以将资讯关联到这个项目。</p>'
   }`,
      );
      break;
    }
    case "method": {
      const m = (await api("methods")).items.find((m) => m.key === id);
      if (!m) throw Error("这条方法暂时不可用。");
      show(
        m.title,
        `<p>${esc(m.applies)}</p><h3 class="subhead">步骤</h3><ol class="steps-list">${m.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>
   ${summaryCard("示例", m.example)}<h3 class="subhead">模板</h3><p class="verbatim">${esc(m.template)}</p><p class="muted">${esc(m.limit)}</p>`,
      );
      break;
    }
    case "issue":
      issueView(await api("briefs?cutoff=" + id));
      break;
  }
}
function handleError(e) {
  const text =
    e instanceof TypeError || e?.name === "TimeoutError"
      ? "暂时连不上本机预览，请重新打开体验入口。"
      : e.message;
  if (panel.open) {
    $(".form-error", panel)?.remove();
    const err = document.createElement("div");
    err.className = "form-error";
    err.setAttribute("role", "alert");
    err.textContent = text;
    $(".modal-body", panel).prepend(err);
    $(".modal-body", panel).scrollTop = 0;
  } else toast(text);
}
document.addEventListener("click", async (event) => {
  if (!(event.target instanceof Element)) return;
  const target = event.target.closest("button[data-action]");
  if (!(target instanceof HTMLButtonElement)) return;
  if (!target || target.dataset.busy) return;
  target.dataset.busy = "true";
  try {
    await act(target);
  } catch (e) {
    handleError(e);
  } finally {
    delete target.dataset.busy;
  }
});
document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    if ($("#q")) $("#q").focus();
    else libraryView(true).catch(handleError);
  }
});
panel.addEventListener("change", (event) => {
  if (event.target.name === "grant") {
    const key = event.target.value;
    if (event.target.checked) {
      draft[key] ??= initialPlan(key);
      guide.grants[key] = draft[key];
    } else {
      delete guide.grants[key];
    }
    $("#freq-" + key).disabled = !event.target.checked;
  }
});
panel.addEventListener("input", (event) => {
  if (event.target.id === "q") {
    const value = event.target.value.trim(),
      version = ++lookupVersion;
    clearTimeout(typeTimer);
    typeTimer = setTimeout(() => lookup(value, version).catch(handleError), 160);
  }
  if (["question", "answer"].includes(event.target.id)) {
    trialToken++;
    $("#verdict").textContent = "";
    $$(".examples button").forEach((el) => el.setAttribute("aria-pressed", "false"));
  }
});
function openSettingsLink() {
  if (!home || panel.open) return;
  if (window.location.hash === "#schedule") editFrequency();
  if (window.location.hash === "#sources") sources();
}
window.addEventListener("hashchange", openSettingsLink);
load().then(openSettingsLink);

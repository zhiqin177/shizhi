// A plan is only a time rule. No source name, path or credentials go to the preview API.
const allDays = [1, 2, 3, 4, 5, 6, 7];
const patterns = [
  { name: "每天", days: allDays },
  { name: "工作日", days: [1, 2, 3, 4, 5] },
  { name: "周末", days: [6, 7] },
];
const weekday = ["", "一", "二", "三", "四", "五", "六", "日"];
const modes = [
  ["manual", "手动收集", "ArrowClockwise"],
  ["interval", "按间隔", "Clock"],
  ["fixed", "定时收集", "CalendarDots"],
];
const hourOptions = [1, 2, 4, 6, 12, 24];
const isTime = (v) => typeof v === "string" && /^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(v);
const validHours = (n) => Number.isInteger(n) && n >= 1 && n <= 9999;
const same = (a, b) => a.length === b.length && a.every((d, i) => d === b[i]);
const sorted = (values) => [...values].sort();
export const initialPlan = (key) =>
  key === "grok" ? { mode: "fixed", days: [...allDays], times: ["09:00"] } : { mode: "manual" };

// Read older demo selections without interpreting the old vague label as a new grant.
export function readPlan(value, key) {
  if (value === "每天 09:00" && key === "grok") return initialPlan(key);
  if (value === "定时检查" && (key === "orca" || key === "codex")) return { mode: "unset" };
  if (value === "手动同步" || value === "手动导入" || value?.mode === "manual") return { mode: "manual" };
  if (value?.mode === "unset") return { mode: "unset" };
  if (value?.mode === "interval" && validHours(value.hours)) {
    const anchor =
      Number.isSafeInteger(value.anchor) && value.anchor > 0 && value.anchor <= Date.now()
        ? value.anchor
        : undefined;
    return { mode: "interval", hours: value.hours, anchor };
  }
  if (
    value?.mode === "fixed" &&
    Array.isArray(value.days) &&
    value.days.length &&
    value.days.every((d) => allDays.includes(d)) &&
    new Set(value.days).size === value.days.length &&
    Array.isArray(value.times) &&
    value.times.length &&
    value.times.length <= 1440 &&
    value.times.every(isTime) &&
    new Set(value.times).size === value.times.length
  ) {
    return { mode: "fixed", days: sorted(value.days), times: sorted(value.times) };
  }
  return null;
}

function dayText(days) {
  return (
    patterns.find((p) => same(p.days, days))?.name || "每周" + days.map((day) => weekday[day]).join("、")
  );
}

export function describePlan(plan, compact = false) {
  if (plan.mode === "unset") return "待设置频率";
  if (plan.mode === "manual") return "手动收集";
  if (plan.mode === "interval") return plan.hours === 1 ? "每小时" : `每 ${plan.hours} 小时`;
  const dates = dayText(plan.days);
  if (compact && plan.times.length === 2) return dates + " " + plan.times.join(" · ");
  if (compact && plan.times.length > 2) return `${dates} · ${plan.times.length} 个时间`;
  return `${dates} ${plan.times.join("、")}`;
}

// Never persist a draft while the user is still reviewing the source selection.
export function confirmedPlan(plan) {
  if (plan.mode === "unset") throw Error("请为原有的“定时检查”选定具体频率，或选择手动收集。");
  return plan.mode === "interval" ? { ...plan, anchor: plan.anchor ?? Date.now() } : plan;
}

export function openFrequency({ title, original, context, onApply, ui }) {
  const { show, back, icon, esc, api, panel, clock, when, isoDate } = ui;
  const sample = context === "sample";
  let mode = original.mode === "unset" ? "interval" : original.mode;
  let hours = String(original.hours ?? 3);
  let days = [...(original.days ?? allDays)];
  let times = [...(original.times ?? ["09:00"])];
  let sequence = 0,
    valid = null,
    timer;
  const controls = modes
    .map(
      ([id, text, svg]) =>
        `<button type="button" data-mode="${id}" aria-pressed="${mode === id}">${icon(svg)}${text}</button>`,
    )
    .join("");
  show(
    title,
    `<section id="frequency-editor"><div class="plan-scroll" tabindex="0" role="region" aria-label="收集计划设置">
    <div class="plan-modes" role="group" aria-label="收集方式">${controls}</div>
    <div id="plan-fields"></div>
    <div id="plan-forecast" aria-live="polite" aria-atomic="true"></div></div>
    <div class="plan-foot"><p class="plan-note">${icon("Info")}${sample ? "仅预览，不保存或启动收集。" : context === "wizard" ? "确认模拟授权后保存，仅用于本机演示。" : "本机模拟设置，不会改变实际收集计划。"}</p>
    <div class="plan-buttons">${sample ? "" : '<button class="plain" data-op="cancel">取消</button>'}
    <button class="solid" data-op="apply" disabled>${sample ? "完成预览" : context === "wizard" ? "应用频率" : "保存频率"}</button></div></div>
  </section>`,
    { className: "frequency-panel" },
  );

  const editor = panel.querySelector("#frequency-editor");
  const $ = (s) => editor.querySelector(s);
  const $$ = (s) => Array.from(editor.querySelectorAll(s));
  const fields = $("#plan-fields"),
    forecast = $("#plan-forecast"),
    apply = $('[data-op="apply"]');
  function draw() {
    $$("[data-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === mode)));
    if (mode === "manual") {
      fields.innerHTML = `<div class="manual-plan">${icon("ArrowClockwise")}<div><h3>需要时再收集</h3><p>只有你主动同步时才会检查该来源。随时可以改成按间隔或定时收集。</p></div></div>`;
    } else if (mode === "interval") {
      fields.innerHTML = `<h3><label for="every-hours">收集间隔</label></h3>
      <div class="interval-line"><span>每隔</span>
        <div class="number-field">
        <button data-op="decrease" aria-label="减少一小时">−</button>
        <input id="every-hours" type="text" inputmode="numeric" autocomplete="off" pattern="[0-9]+" value="${esc(hours)}" aria-describedby="interval-unit">
        <button data-op="increase" aria-label="增加一小时">${icon("Plus")}</button></div>
        <span id="interval-unit">小时收集一次</span></div>
      <div class="interval-options" role="group" aria-label="常用间隔">${hourOptions.map((n) => `<button data-hours="${n}">${n} 小时</button>`).join("")}</div>
      <p class="rule-hint" id="interval-hint"></p>`;
      syncHours();
    } else {
      fields.innerHTML = `<div class="plan-legend"><h3 id="repeat-title">重复日期</h3>
      <div class="date-presets" role="group" aria-label="快速选择日期">${patterns.map((p, i) => `<button data-pattern="${i}">${p.name}</button>`).join("")}</div></div>
      <div class="weekdays" role="group" aria-labelledby="repeat-title">${allDays.map((d) => `<button data-day="${d}">周${weekday[d]}</button>`).join("")}</div>
      <div class="plan-legend time-heading"><h3 id="times-title">收集时间</h3>
        <button class="add-time" data-op="add">${icon("Plus")}添加时间</button></div>
      <div class="time-list" role="group" aria-labelledby="times-title"></div>
      <p class="rule-hint">所选日期按以上时间收集。当天错过多个时刻只补一次。</p>`;
      syncDays();
      drawTimes();
    }
    preview();
  }
  function drawTimes() {
    $(".time-list").innerHTML = times
      .map(
        (time, i) => `<div class="time-slot">
       <input type="time" step="60" required data-slot="${i}" aria-label="收集时间 ${i + 1}" value="${esc(time)}">
       ${times.length > 1 ? `<button data-remove="${i}" aria-label="移除收集时间 ${i + 1}">${icon("X")}</button>` : ""}
       </div>`,
      )
      .join("");
    $('[data-op="add"]').disabled = times.length >= 1440;
  }
  function syncDays() {
    $$("[data-day]").forEach((b) =>
      b.setAttribute("aria-pressed", String(days.includes(Number(b.dataset.day)))),
    );
    $$("[data-pattern]").forEach((b) =>
      b.setAttribute("aria-pressed", String(same(patterns[Number(b.dataset.pattern)].days, days))),
    );
  }
  function syncHours() {
    const n = Number(hours);
    $$("[data-hours]").forEach((b) =>
      b.setAttribute("aria-pressed", String(Number(b.dataset.hours) === n)),
    );
    $('[data-op="decrease"]').disabled = n === 1;
    $('[data-op="increase"]').disabled = n === 9999;
    $("#interval-hint").textContent =
      (original.anchor && original.hours === n ? "沿用原来的起点。" : "从最终确认时开始计算。") +
      "跨天继续，错过多个间隔只补一次。";
  }
  function warn(text) {
    valid = null;
    apply.disabled = true;
    forecast.innerHTML = `<p class="plan-alert">${icon("WarningCircle")}${esc(text)}</p>`;
  }
  function preview(delay = 0) {
    const id = ++sequence;
    forecast.removeAttribute("aria-busy");
    clearTimeout(timer);
    valid = null;
    apply.disabled = true;
    const n = Number(hours);
    if (mode === "manual") {
      valid = { mode };
      forecast.innerHTML = "";
      apply.disabled = false;
      return;
    }
    if (mode === "interval") {
      const ok = /^[0-9]{1,4}$/.test(hours) && validHours(n);
      $("#every-hours").setAttribute("aria-invalid", String(!ok));
      if (!ok) return warn("请输入 1 至 9999 之间的整数小时。");
    }
    if (mode === "fixed") {
      if (!days.length) return warn("至少选一天，或切换到手动收集。");
      const complete = times.every(isTime),
        unique = new Set(times).size === times.length;
      $$("[data-slot]").forEach((f, i) =>
        f.setAttribute("aria-invalid", String(!isTime(times[i]) || times.indexOf(times[i]) !== i)),
      );
      if (!complete) return warn("请填完整每个时间，或移除未填的时间。");
      if (!unique) return warn("收集时间重复，请修改或移除其中一个。");
    }
    const schedule =
      mode === "interval" ? { mode, hours: n } : { mode, days: [...days], times: sorted(times) };
    const anchor = mode === "interval" && n === original.hours ? original.anchor : undefined;
    forecast.setAttribute("aria-busy", "true");
    forecast.innerHTML = '<div class="plan-pending">正在计算接下来的收集时间…</div>';
    timer = setTimeout(async () => {
      if (!editor.isConnected || id !== sequence) return;
      try {
        const result = await api("collection/preview", "POST", { schedule, anchor });
        if (!editor.isConnected || id !== sequence) return;
        valid = anchor ? { ...result.schedule, anchor } : result.schedule;
        const range = result.next_runs
          .map((stamp) => {
            const sameDate = isoDate(stamp) === isoDate(result.as_of);
            const tomorrow = isoDate(stamp) === isoDate(result.as_of + 86400000);
            const date = sameDate
              ? "今天"
              : tomorrow
                ? "明天"
                : when(stamp, { month: "numeric", day: "numeric" });
            const day = when(stamp, { weekday: "short" });
            return `<li><span>${date} ${day}</span><strong>${clock(stamp)}</strong></li>`;
          })
          .join("");
        forecast.innerHTML = `<div class="plan-preview">
          <div class="plan-legend"><h3>${icon("CalendarCheck")}接下来 3 次</h3><span>上海时间</span></div>
          <ol>${range}</ol></div>`;
        apply.disabled = false;
      } catch {
        if (id === sequence && editor.isConnected) {
          warn("暂时无法计算收集时间，当前设置未保存。");
          forecast.insertAdjacentHTML(
            "beforeend",
            '<button class="retry-plan" data-op="retry">重新计算</button>',
          );
        }
      } finally {
        if (id === sequence) forecast.removeAttribute("aria-busy");
      }
    }, delay);
  }

  editor.addEventListener("input", (event) => {
    const field = event.target;
    if (field.id === "every-hours") {
      hours = field.value;
      syncHours();
    } else if (field.dataset.slot !== undefined) {
      times[Number(field.dataset.slot)] = field.value;
    } else return;
    preview(140);
  });

  editor.addEventListener("click", (event) => {
    const b = event.target.closest("button");
    if (!b || b.disabled) return;
    const target = b.dataset;
    if (target.op === "cancel") return back();
    if (target.op === "apply") {
      if (valid) {
        try {
          onApply(valid);
        } catch (error) {
          ui.handleError(error);
        }
      }
      return;
    }
    if (target.mode) {
      if (mode !== target.mode) {
        mode = target.mode;
        draw();
      }
      return;
    }
    if (target.op === "add") {
      const blank = times.indexOf("");
      if (blank === -1) {
        times.push("");
        drawTimes();
      }
      $('[data-slot="' + (blank === -1 ? times.length - 1 : blank) + '"]').focus();
    } else if (target.remove !== undefined && times.length > 1) {
      const i = Number(target.remove);
      times.splice(i, 1);
      drawTimes();
      $('[data-slot="' + Math.min(i, times.length - 1) + '"]').focus();
    } else if (target.day || target.pattern !== undefined) {
      if (target.pattern !== undefined) days = [...patterns[Number(target.pattern)].days];
      else {
        const d = Number(target.day);
        days = days.includes(d) ? days.filter((v) => v !== d) : sorted([...days, d]);
      }
      syncDays();
    } else if (target.hours || ["decrease", "increase"].includes(target.op)) {
      const delta = target.op === "increase" ? 1 : -1;
      hours = target.hours || String(Math.min(9999, Math.max(1, (Number(hours) || 0) + delta)));
      $("#every-hours").value = hours;
      syncHours();
    }
    preview();
  });
  draw();
}

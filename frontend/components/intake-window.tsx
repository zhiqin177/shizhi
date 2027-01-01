"use client";

import { useState } from "react";
import { iso, shortDay } from "@/lib/calendar";
import {
  adjacentMonth,
  bounds,
  chooseDay,
  firstWeek,
  intakeChoice,
  monthDays,
  presets,
  rangeText,
  timeLabels,
  type Draft,
  type IntakeChoice,
} from "@/lib/intake-window";
import { Modal } from "./dialog";
import { CaretDown, CaretLeft, CaretRight } from "./icons";
import { ActionError } from "./work";
import type { useAction } from "./use-work";
import s from "./first-use.module.css";

// Keep a selection only for the reviewed sources in this open flow. Never carry
// an "all" choice across a different source, file, version, or new session.
export function useIntakeStep<T>() {
  const [screen, set] = useState<{ target: T; draft: Draft; open: boolean }>();
  function begin(target: T) {
    const today = iso(Date.now());
    set((previous) => {
      const same =
        previous?.draft.anchor_date === today &&
        JSON.stringify(previous.target) === JSON.stringify(target);
      return {
        target,
        draft: same ? previous.draft : firstWeek(today),
        open: true,
      };
    });
  }
  const step = screen?.open
    ? {
        target: screen.target,
        draft: screen.draft,
        change: (draft: Draft) => set({ ...screen, draft }),
        back: () => set({ ...screen, open: false }),
      }
    : null;
  return { begin, step, finish: () => set(undefined) };
}

type Selection = { draft: Draft; change: (draft: Draft) => void };
type Edge = "start_date" | "end_date";
const weekdays = ["一", "二", "三", "四", "五", "六", "日"];

function Calendar({ draft, change }: Selection) {
  const { start_date: start, end_date: end, anchor_date: today } = draft;
  const limit = today.slice(0, 7);
  const [month, display] = useState((end ?? start ?? today).slice(0, 7));
  const [editing, edit] = useState<Edge>();
  const year = month.slice(0, 4);
  const current = Number(month.slice(5));
  const latest = Number(limit.slice(0, 4));
  // Timestamps before the Unix epoch cannot occur in the source contract.
  const years = Array.from({ length: latest - 1970 + 1 }, (_, i) => latest - i);
  const pair = current % 2 === 0 ? current - 1 : current;
  function focus(edge: Edge) {
    const day = draft[edge];
    if (day) display(day.slice(0, 7));
    edit(edge);
  }
  function select(day: string) {
    const keep =
      editing === "start_date"
        ? end
        : editing === "end_date"
          ? start
          : undefined;
    change(
      chooseDay(
        editing
          ? { anchor_date: today, mode: "custom", start_date: keep }
          : draft,
        day,
      ),
    );
    edit(undefined);
  }
  function field(edge: Edge) {
    const isStart = edge === "start_date";
    const date = draft[edge];
    const name = isStart ? "开始日期" : "结束日期";
    return (
      <button
        type="button"
        aria-label={name + (date ? "，" + shortDay(date, true) : "，未选择")}
        aria-pressed={editing === edge}
        onClick={() => focus(edge)}
        disabled={!isStart && !start}
      >
        <span>{isStart ? "从" : "至"}</span>
        <strong>
          {date
            ? shortDay(
                date,
                date.slice(0, 4) !== today.slice(0, 4) ||
                  !!(start && end && start.slice(0, 4) !== end.slice(0, 4)),
              )
            : "选择" + name}
        </strong>
      </button>
    );
  }
  return (
    <>
      <div className={s.endpoints}>
        {field("start_date")}
        <span aria-hidden>—</span>
        {field("end_date")}
      </div>
      <div className={s.month}>
        <label>
          <select
            aria-label="选择年份"
            value={year}
            onChange={(e) => {
              const value = e.target.value + month.slice(4);
              display(value > limit ? limit : value);
            }}
          >
            {years.map((y) => (
              <option value={y} key={y}>
                {y} 年
              </option>
            ))}
          </select>
          <CaretDown aria-hidden size={12} />
        </label>
        <button
          type="button"
          aria-label="上个月"
          disabled={month <= "1970-01"}
          onClick={() => display(adjacentMonth(month, -1))}
        >
          <CaretLeft aria-hidden />
        </button>
        {[pair, pair + 1].map((n) => {
          const value = year + "-" + String(n).padStart(2, "0");
          return (
            <button
              key={n}
              type="button"
              aria-pressed={month === value}
              disabled={value > limit}
              onClick={() => display(value)}
            >
              {n} 月
            </button>
          );
        })}
        <button
          type="button"
          aria-label="下个月"
          disabled={month >= limit}
          onClick={() => display(adjacentMonth(month, 1))}
        >
          <CaretRight aria-hidden />
        </button>
      </div>
      <div
        className={s.calendar}
        role="group"
        aria-label={year + " 年 " + current + " 月"}
      >
        {weekdays.map((d) => (
          <span aria-hidden key={d}>
            {d}
          </span>
        ))}
        {monthDays(month).map((day, i) =>
          day ? (
            <button
              type="button"
              key={day}
              data-initial={day === (end ?? start ?? today) ? "" : undefined}
              aria-label={shortDay(day, true) + " 星期" + weekdays[i % 7]}
              aria-current={day === today ? "date" : undefined}
              aria-pressed={day === start || day === end}
              data-between={!!start && !!end && day > start && day < end}
              disabled={day > today}
              onClick={() => select(day)}
            >
              {Number(day.slice(-2))}
            </button>
          ) : (
            <span aria-hidden key={i} />
          ),
        )}
      </div>
      <p className={s.hint} aria-live="polite">
        {editing
          ? "请选择新的" + (editing === "start_date" ? "开始" : "结束") + "日期"
          : start && !end
            ? "已选 " + shortDay(start, true) + "，请选择结束日期"
            : start && end
              ? rangeText(start, end, true) + "，含首尾两天"
              : "含开始和结束当天"}
      </p>
    </>
  );
}

type Status = Pick<
  ReturnType<typeof useAction>,
  "busy" | "blocked" | "disabled" | "error" | "clear"
>;
export function IntakeDialog({
  step,
  action,
  confirm,
  recheck,
  identifyProjects,
  existing,
}: {
  step: Selection & { back: () => void };
  action: Status;
  confirm: (value: IntakeChoice) => void;
  recheck: () => void;
  existing?: string;
  identifyProjects?: boolean;
}) {
  const { draft, change } = step;
  const [calendar, show] = useState(false);
  const [reset, again] = useState(0);
  const [changed, warn] = useState(false);
  const { mode, anchor_date: anchor, start_date: start, end_date: end } = draft;
  const parsed = intakeChoice.safeParse(draft);
  function back() {
    if (action.busy) return;
    if (action.blocked) return recheck();
    action.clear();
    if (calendar) show(false);
    else step.back();
  }
  function update(value: Draft) {
    action.clear();
    warn(false);
    change(value);
  }
  function submit() {
    if (!parsed.success || action.disabled) return;
    const today = iso(Date.now());
    if (today !== anchor) {
      update({ ...draft, anchor_date: today });
      warn(true);
      return;
    }
    confirm(parsed.data);
  }
  return (
    <Modal
      key={calendar ? "custom" : "presets"}
      title={calendar ? "自定义收录时间" : "选择收录时间"}
      variant={s.card + " " + s.intake}
      onClose={back}
    >
      <p>
        {calendar ? (
          "先选开始日期，再选结束日期。同一天可以点两次。"
        ) : existing ? (
          <>
            仅补收「<bdi>{existing}</bdi>」已授权的资料，不改变收件计划。
          </>
        ) : identifyProjects ? (
          "只收录这一次。日期仅限问答和日报，同时识别所选应用的项目，不开启自动同步。"
        ) : identifyProjects === false ? (
          "仅收录这一次，不识别项目，不会自动同步。"
        ) : (
          "仅收录这一次，不会自动同步。"
        )}
      </p>
      <fieldset
        className={s.timeFields}
        disabled={action.disabled}
        aria-label="收录时间"
      >
        {calendar ? (
          <Calendar key={reset} draft={draft} change={update} />
        ) : (
          <>
            <div className={s.choices}>
              {presets.map((key) => {
                const option = { mode: key, anchor_date: anchor };
                const { from, to } = bounds(option);
                return (
                  <button
                    type="button"
                    key={key}
                    data-initial={mode === key ? "" : undefined}
                    aria-pressed={mode === key}
                    onClick={() => update(option)}
                  >
                    <strong>{timeLabels[key]}</strong>
                    <span>{rangeText(from, to)}</span>
                    {mode === key && <i aria-hidden />}
                  </button>
                );
              })}
              <button
                type="button"
                data-initial={mode === "custom" ? "" : undefined}
                aria-pressed={mode === "custom"}
                onClick={() => {
                  update({ ...draft, mode: "custom" });
                  show(true);
                }}
              >
                <strong>自定义</strong>
                <span>
                  {start && end
                    ? rangeText(start, end, true)
                    : start
                      ? "继续选择结束日期"
                      : "按开始和结束日期选择"}
                </span>
                <span className={s.nextTime} aria-hidden />
              </button>
            </div>
            <p className={s.hint}>
              按上海时间计算，含首尾两天。重复内容会跳过。
            </p>
          </>
        )}
      </fieldset>
      {changed && (
        <div role="alert" className={s.notice}>
          上海日期已变，请重新核对收录时间。
        </div>
      )}
      <ActionError error={action.error} recheck={recheck} />
      <footer className={s.actions}>
        {action.busy ? (
          <span role="status">正在提交收录范围…</span>
        ) : action.blocked ? (
          <>
            <button type="button" className={s.text} onClick={recheck}>
              返回核对来源
            </button>
            <button type="button" className={s.primary} disabled>
              {identifyProjects ? "确认收录并识别" : "确认收录一次"}
            </button>
          </>
        ) : (
          <>
            <button type="button" className={s.text} onClick={back}>
              上一步
            </button>
            {calendar && (
              <button
                type="button"
                className={s.secondary}
                onClick={() => {
                  update({ mode: "custom", anchor_date: anchor });
                  again(reset + 1);
                }}
              >
                重选
              </button>
            )}
            <button
              type="button"
              className={s.primary}
              onClick={submit}
              disabled={!parsed.success}
            >
              {identifyProjects ? "确认收录并识别" : "确认收录一次"}
            </button>
          </>
        )}
      </footer>
    </Modal>
  );
}

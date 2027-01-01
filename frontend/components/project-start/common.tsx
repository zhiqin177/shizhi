import type { ReactNode } from "react";
import { hm, iso, shortDay } from "@/lib/calendar";
import type { ProjectHints } from "@/lib/project-hints";
import type { ChoiceRoot } from "@/lib/project-choices";
import type { DailyPlan } from "@/lib/project-daily";
import type { Summary } from "@/lib/project-reading";
import { Modal } from "../dialog";
import { MagnifyingGlass } from "../icons";
import type { useAction } from "../use-work";
import base from "../first-use.module.css";
import s from "./start.module.css";

export type Selection = {
  data: ProjectHints;
  ids: string[];
  collecting?: boolean;
};
export type ProjectStart =
  | { kind: "add" | "apps" | "folder" | "refresh" | "manage" }
  | { kind: "manual"; name?: string }
  | { kind: "hints"; selection: Selection }
  | { kind: "pending"; ids: string[]; earlier?: boolean }
  | { kind: "schedule"; root: DailyPlan & { name: string } }
  | { kind: "progress" | "changes"; project: Summary };
export type Step =
  | ProjectStart
  | { kind: "match"; selection: Selection }
  | {
      kind: "choices";
      root: ChoiceRoot;
      selection?: Selection;
      fresh?: string[];
      newWorkspace?: boolean;
    };
export type Controls = {
  go: (next: Step) => void;
  cancel: () => void;
  complete: (id?: string) => void;
  connect: () => void;
};
export type Action = ReturnType<typeof useAction>;

export function Card({
  title,
  children,
  footer,
  close,
  op,
  recheck,
  busyLabel,
}: {
  title: string;
  children: ReactNode;
  footer: ReactNode;
  close: () => void;
  op?: Action;
  recheck?: () => void;
  busyLabel?: string;
}) {
  return (
    <Modal
      key={title}
      title={title}
      variant={base.card + " " + s.card}
      onClose={() => {
        if (!op?.busy) close();
      }}
    >
      {children}
      {op?.error && (
        <div role="alert" className={s.notes}>
          {op.error.message}
          {op.blocked && " 请核对当前记录，系统不会自动重复提交。"}
        </div>
      )}
      <footer className={base.actions}>
        {op?.busy ? (
          <span role="status">
            {busyLabel ?? "正在核对… 如已打开系统选择器，请选定位置或取消。"}
          </span>
        ) : op?.blocked ? (
          <>
            <button type="button" className={base.text} onClick={close}>
              关闭
            </button>
            <button
              type="button"
              className={base.primary}
              onClick={recheck ?? close}
            >
              重新核对
            </button>
          </>
        ) : (
          footer
        )}
      </footer>
    </Modal>
  );
}
export function Option({
  label,
  detail,
  action,
  history = false,
  disabled = false,
}: {
  label: string;
  detail?: string;
  action: () => void;
  history?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      className={s.option}
      onClick={action}
      disabled={disabled}
    >
      <span className={s.iconWell}>
        <i aria-hidden className={history ? s.history : s.folder} />
      </span>
      <span>
        <strong>{label}</strong>
        {detail && <small>{detail}</small>}
      </span>
      <i aria-hidden className={s.next} />
    </button>
  );
}
export function SearchRows({
  value,
  change,
  what,
}: {
  value: string;
  change: (v: string) => void;
  what: string;
}) {
  return (
    <label className={base.search}>
      <MagnifyingGlass size={17} aria-hidden />
      <input
        data-initial
        type="search"
        value={value}
        placeholder={what}
        aria-label={what}
        maxLength={100}
        onChange={(e) => change(e.target.value)}
      />
    </label>
  );
}
export function CheckAll({
  ids,
  visible,
  toggle,
  busy,
  limit = 128,
  caption = "最近更新优先",
}: {
  ids: string[];
  visible: string[];
  toggle: () => void;
  busy?: boolean;
  limit?: number;
  caption?: string;
}) {
  const marked = visible.filter((i) => ids.includes(i)).length;
  const all = !!visible.length && marked === visible.length;
  const capped = visible.length - marked > limit - ids.length;
  const full = ids.length >= limit;
  return (
    <label className={s.all}>
      <input
        type="checkbox"
        ref={(el) => {
          if (el) el.indeterminate = !!marked && !all;
        }}
        checked={all}
        disabled={busy || !visible.length || (full && !marked)}
        onChange={toggle}
      />
      {all
        ? "取消全选"
        : full && marked
          ? "取消本组勾选"
          : capped
            ? "选取前 " + (limit - ids.length) + " 项"
            : "全选"}
      <small>{caption}</small>
    </label>
  );
}
export function CheckTime({
  on,
  at,
  enable,
  setTime,
  busy,
}: {
  on: boolean;
  at: string;
  enable: (value: boolean) => void;
  setTime: (v: string) => void;
  busy: boolean;
}) {
  return (
    <div className={s.check}>
      <label>
        <input
          disabled={busy}
          type="checkbox"
          checked={on}
          onChange={(e) => enable(e.target.checked)}
        />
        每天{!on ? " " + at : ""}检查工作区
      </label>
      {on && (
        <input
          className={s.time}
          aria-label="每天检查工作区的时间，按北京时间"
          min="00:00"
          max="23:59"
          type="time"
          value={at}
          disabled={busy}
          onChange={(e) => setTime(e.target.value)}
        />
      )}
      <small>
        {on
          ? "有新项目或代码变动时提醒我。按北京时间，关闭时下次打开补查。"
          : "不按日检查，之后可以手动检查或调整时间。"}
      </small>
    </div>
  );
}
export function when(ms: number | null, current: number) {
  if (ms === null) return "时间未提供";
  const day = iso(ms),
    today = iso(current);
  if (day === today) return "今天 " + hm(ms);
  if (day === iso(current - 86400000)) return "昨天 " + hm(ms);
  return shortDay(day, today.slice(0, 4) !== day.slice(0, 4));
}
export function Side({
  onClick,
  children,
}: {
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button className={base.text} type="button" onClick={onClick}>
      {children}
    </button>
  );
}
export function Primary({
  onClick,
  children,
  disabled = false,
}: {
  onClick: () => void;
  children: ReactNode;
  disabled?: boolean;
}) {
  return (
    <button
      className={base.primary}
      type="button"
      disabled={disabled}
      onClick={onClick}
    >
      {children}
    </button>
  );
}

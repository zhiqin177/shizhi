"use client";

import { useState } from "react";
import { stamp, iso } from "@/lib/calendar";
import { useReadingOption } from "@/lib/history-visibility";
import { readChecks, timeOfDay } from "@/lib/project-daily";
import { samePlan, planText } from "@/lib/source-plan";
import type { AccessReview, Plan } from "@/lib/tool-access";
import {
  presets,
  projectTarget,
  scheduleTargets,
  previewSchedule,
  commitSchedule,
  dailyPlan,
  planLabel,
  type Target,
} from "@/lib/settings-schedules";
import { ProjectSetup, type ProjectStart } from "../project-start";
import { useRead, useAction } from "../use-work";
import { ActionNotice } from "../read-ui";
import { Choices, Group, Icon, Pending, Pop, Row } from "./controls";
import s from "./settings.module.css";

function sourceTitle(row: Target) {
  if ("root" in row) return "在研项目";
  const kind = row.entry.kind;
  if (kind === "reports") return "报告文件";
  if (kind === "progress_file" || kind === "progress_drop")
    return "项目进度文件";
  return row.kind === "news" ? "每日资讯" : "研究问答";
}

function describe(row: Target, remind: boolean) {
  if ("root" in row) {
    const r = row.root;
    return [
      r.name,
      r.pending_count
        ? r.pending_count + " 个新项目待确认"
        : "发现新项目时由你确认",
      r.issue,
    ]
      .filter(Boolean)
      .join(" · ");
  }
  const e = row.entry,
    job = e.recent;
  const last = job?.finished_at ?? e.last_success;
  const stats = job?.stats;
  const status = job?.state;
  const report =
    status === "failed" || status === "interrupted"
      ? "收录未完成"
      : status === "partial"
        ? "部分收录"
        : last && stats
          ? "新增 " + stats.added + " 条"
          : !last
            ? "尚未收录"
            : "已收录";
  const gap =
    remind && stats?.missing
      ? (row.kind === "news" ? "缺段 " : "待补回答 ") + stats.missing + " 条"
      : "";
  return [
    row.name,
    last ? stamp(last, iso(Date.now())) + " " + report : report,
    gap,
  ]
    .filter(Boolean)
    .join(" · ");
}

function revision(target: Target) {
  return "root" in target ? target.root.version : target.entry.version;
}

function PlanMenu({
  row,
  undo,
  close,
  manage,
  commit,
  action,
  retry,
}: {
  row: Target;
  undo?: Plan;
  close: () => void;
  manage: () => void;
  commit: (plan: Plan, review: AccessReview | null) => void;
  action: ReturnType<typeof useAction>;
  retry: () => void;
}) {
  const options = presets(row.kind);
  const index = options.findIndex((p) => samePlan(row.plan, p));
  const [pick, select] = useState(index);
  const [time, edit] = useState(
    row.plan?.mode === "fixed" ? row.plan.times[0] : "09:00",
  );
  const [review, show] = useState<AccessReview | null>(null);
  const current =
    pick === -2 ? dailyPlan([time]) : pick === -3 ? undo : options[pick];
  const invalid =
    !current ||
    samePlan(row.plan, current) ||
    (pick === -2 && !timeOfDay.safeParse(time).success);
  const display = sourceTitle(row);
  const approved = "entry" in row && !!row.tool;
  function save() {
    if (invalid || action.disabled) return;
    if (!approved || review) {
      commit(current, review);
      return;
    }
    void action.submit(() => previewSchedule(row, current), show);
  }
  return (
    <>
      <div className={s.stack}>
        <strong>
          {display} · {row.name}
        </strong>
        {index < 0 && (
          <small className={s.muted}>
            现有计划 ·{" "}
            {row.plan
              ? planText(row.plan)
              : "root" in row
                ? "每 30 分钟检查"
                : "原有自动计划"}
          </small>
        )}
        {review ? (
          <>
            <p>{review.details.impact}</p>
            <p>{planText(review.details.schedule)}</p>
            <p className={s.muted}>{review.details.scope}</p>
          </>
        ) : (
          <fieldset disabled={action.disabled} className={s.bare}>
            <Choices
              label={display + "同步频率"}
              selected={pick}
              options={options.map((p, i) => ({ key: i, label: planLabel(p) }))}
              onSelect={select}
            />
            <label className={s.time}>
              <input
                type="radio"
                checked={pick === -2}
                onChange={() => select(-2)}
              />
              每天自定
              <input
                type="time"
                aria-label="自定每天的时间"
                value={time}
                step={60}
                onFocus={() => select(-2)}
                onChange={(e) => {
                  edit(e.target.value);
                  select(-2);
                }}
              />
            </label>
            {undo && (
              <button
                className={s.link}
                type="button"
                aria-pressed={pick === -3}
                onClick={() => select(-3)}
              >
                撤销上次修改 · {planLabel(undo)}
                {pick === -3 ? " ✓" : ""}
              </button>
            )}
          </fieldset>
        )}
        <ActionNotice error={action.error} retry={retry} />
        <small className={s.muted}>
          上海时间，拾知运行时检查。
          {row.kind === "projects"
            ? "只检查这个工作区，不会自动加入新项目。"
            : "手动同步会停止定时检查，不会撤销读取授权。"}
        </small>
      </div>
      <div className={s.stay}>
        <button
          type="button"
          className={s.link}
          disabled={action.busy}
          onClick={manage}
        >
          {row.kind === "projects" ? "管理工作区" : "更多设置"}
        </button>
        <button
          type="button"
          className={s.btn}
          disabled={action.busy}
          onClick={review ? () => show(null) : close}
        >
          {review ? "返回" : "取消"}
        </button>
        <button
          type="button"
          className={s.primary}
          disabled={invalid || action.disabled}
          onClick={save}
        >
          {action.busy
            ? "请稍候…"
            : review
              ? "确认计划"
              : approved
                ? "核对计划"
                : "应用"}
        </button>
      </div>
    </>
  );
}

function SourceRow({
  row,
  report,
  install,
  manage,
  retry,
}: {
  row: Target;
  report: (m: string) => void;
  install: (next: Target) => void;
  manage: () => void;
  retry: () => void;
}) {
  const [open, set] = useState(false);
  const [undo, remember] = useState<{ plan: Plan; version: number }>();
  const action = useAction();
  const reminder = useReadingOption("reminders");
  const label = sourceTitle(row);
  const chosen = row.plan
    ? planLabel(row.plan)
    : "root" in row
      ? "每 30 分钟"
      : "原有计划";
  const value = row.blocked || chosen;
  function change(next: boolean) {
    if (action.busy) return;
    if (!action.blocked) action.clear();
    set(next);
  }
  function commit(plan: Plan, review: AccessReview | null) {
    void action.submit(
      () => commitSchedule(row, plan, review),
      (saved) => {
        remember(
          row.plan && (row.plan.mode !== "fixed" || row.plan.times.length <= 8)
            ? { plan: row.plan, version: revision(saved) }
            : undefined,
        );
        set(false);
        install(saved);
        report(row.name + " · 已保存为" + planLabel(plan));
      },
    );
  }
  const access = () => {
    set(false);
    manage();
  };
  return (
    <Row
      icon={
        row.kind === "projects"
          ? "folder"
          : row.kind === "news"
            ? "today"
            : "layers"
      }
      title={label}
      detail={describe(row, reminder === "on")}
      onClick={row.blocked ? access : () => change(true)}
    >
      {row.blocked ? (
        <button className={s.link} type="button" onClick={access}>
          {row.blocked} <Icon name="right" />
        </button>
      ) : (
        <Pop
          label={label + "同步计划 · " + row.name}
          value={value}
          wide
          expanded={open}
          onExpanded={change}
        >
          {(close) => (
            <PlanMenu
              row={row}
              undo={undo?.version === revision(row) ? undo.plan : undefined}
              close={close}
              action={action}
              manage={access}
              retry={retry}
              commit={commit}
            />
          )}
        </Pop>
      )}
    </Row>
  );
}

type Props = {
  manage: () => void;
  access: () => void;
  add: () => void;
  manual: () => void;
  report: (m: string) => void;
};
export function SourceGroup({ manage, access, add, manual, report }: Props) {
  const list = useRead("settings:schedules", scheduleTargets);
  const checks = useRead("settings:workspaces", readChecks);
  const [setup, start] = useState<ProjectStart>();
  const entries = list.data;
  const roots = checks.data?.roots;
  const retry = () => {
    list.reload();
    checks.reload();
  };
  const organize = () => start({ kind: roots?.length ? "manage" : "add" });
  const ordered = entries
    ?.slice()
    .sort((a, b) => Number(a.kind === "news") - Number(b.kind === "news"));
  return (
    <Group
      id="sources"
      title="资料来源"
      tools={
        <Pop
          tone="plus"
          label="添加来源"
          value={
            <>
              <Icon name="plus" />
              添加来源
            </>
          }
        >
          {(close) => (
            <>
              {[
                ["从应用识别", add],
                ["手动添加来源", manual],
                ["查看收录与同步", manage],
                ["管理应用授权", access],
                ["添加项目与工作区", () => start({ kind: "add" })],
              ].map(([name, go]) => (
                <button
                  className={s.option}
                  key={String(name)}
                  data-option
                  type="button"
                  onClick={() => {
                    close();
                    if (typeof go === "function") go();
                  }}
                >
                  {String(name)}
                </button>
              ))}
            </>
          )}
        </Pop>
      }
    >
      {!ordered ? (
        <Pending error={list.error} retry={list.reload} />
      ) : !ordered.length ? (
        <Row
          icon="layers"
          title="添加资料来源"
          detail="选择应用或本机文件，再确认要收录的内容和时间。"
        >
          <button type="button" className={s.btn} onClick={add}>
            选择来源
          </button>
        </Row>
      ) : (
        ordered.map(
          (row) =>
            "entry" in row && (
              <SourceRow
                key={row.entry.id}
                row={row}
                report={report}
                retry={retry}
                manage={row.tool || row.entry.profile_access ? access : manage}
                install={(next) =>
                  list.update((values) =>
                    values.map((r) =>
                      "entry" in r && r.entry.id === row.entry.id ? next : r,
                    ),
                  )
                }
              />
            ),
        )
      )}
      {!roots ? (
        <Pending error={checks.error} retry={checks.reload} />
      ) : !roots.length ? (
        <Row
          icon="folder"
          title="在研项目"
          detail="还没有设置工作区检查。可从已授权应用或项目文件夹添加。"
        >
          <button type="button" className={s.btn} onClick={organize}>
            添加项目
          </button>
        </Row>
      ) : (
        roots.map((root) => (
          <SourceRow
            key={root.id}
            row={projectTarget(root)}
            manage={organize}
            retry={retry}
            report={report}
            install={(saved) => {
              if ("root" in saved)
                checks.update((values) => ({
                  ...values,
                  roots: values.roots.map((r) =>
                    r.id === root.id ? saved.root : r,
                  ),
                }));
            }}
          />
        ))
      )}
      {setup && (
        <ProjectSetup
          start={setup}
          cancel={() => {
            start(undefined);
            retry();
          }}
          complete={() => {
            start(undefined);
            retry();
          }}
          connect={() => {
            start(undefined);
            add();
          }}
        />
      )}
    </Group>
  );
}

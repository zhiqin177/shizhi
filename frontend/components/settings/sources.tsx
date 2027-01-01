"use client";

import { useState } from "react";
import { stamp, iso } from "@/lib/calendar";
import { useReadingOption } from "@/lib/history-visibility";
import { readChecks, timeOfDay } from "@/lib/project-daily";
import { samePlan, planText } from "@/lib/source-plan";
import {
  category,
  currentPlan,
  grouped,
  needsReview,
  previewGroup,
  record,
  sameTiming,
  saveGroup,
  selectionKey,
  titles,
  type ScheduleChange,
  type Timing,
} from "@/lib/settings-schedules-group";
import {
  presets,
  projectTarget,
  scheduleTargets,
  dailyPlan,
  planLabel,
  type Target,
} from "@/lib/settings-schedules";
import { ProjectSetup, type ProjectStart } from "../project-start";
import { useRead, useAction } from "../use-work";
import { ActionNotice } from "../read-ui";
import { Choices, Group, Icon, Pending, Pop, Row } from "./controls";
import s from "./settings.module.css";
import css from "./sources.module.css";

function describe(row: Target, remind: boolean, name = true) {
  if ("root" in row) {
    const r = row.root;
    return [
      name && r.name,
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
    status === "running" || status === "queued"
      ? "正在同步"
      : status === "paused"
        ? "上次收录已暂停"
        : status === "failed" || status === "interrupted"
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
    name && row.name,
    last && !["queued", "running"].includes(status ?? "")
      ? stamp(last, iso(Date.now())) + " " + report
      : report,
    gap,
  ]
    .filter(Boolean)
    .join(" · ");
}

function shortStatus(rows: Target[], remind: boolean) {
  let last = 0,
    partial = 0,
    failed = 0,
    paused = 0,
    missing = 0,
    added = 0,
    finished = 0,
    gaps = 0,
    pending = 0;
  for (const row of rows) {
    if ("root" in row) {
      last = Math.max(last, row.root.checked_at);
      pending += row.root.pending_count;
      if (row.root.issue) failed++;
      continue;
    }
    if (row.blocked && row.blocked !== "正在同步") {
      paused++;
      continue;
    }
    const job = row.entry.recent;
    last = Math.max(last, job?.finished_at ?? row.entry.last_success ?? 0);
    if (job?.state === "partial") partial++;
    if (job?.state === "failed" || job?.state === "interrupted") failed++;
    if (job && (job.state === "done" || job.state === "partial")) {
      added += job.stats.added;
      finished++;
    }
    if (remind && job?.stats.missing) {
      missing += job.stats.missing;
      gaps++;
    }
  }
  return [
    last &&
      ("root" in rows[0] ? "最近检查 " : "最近同步 ") +
        stamp(last, iso(Date.now())),
    failed && failed + " 个检查未完成",
    partial > gaps && "部分收录 " + partial + " 个",
    paused && paused + " 个未参与",
    pending && pending + " 个新项目待确认",
    missing &&
      (rows[0].kind === "news"
        ? "缺段 " + missing + " 条"
        : gaps + " 个来源待补回答 " + missing + " 条"),
    !missing && !failed && !partial && finished && "新增 " + added + " 条",
  ]
    .filter(Boolean)
    .join(" · ");
}

type MemberProps = {
  rows: Target[];
  manage: (row: Target) => void;
};

function countLabel(rows: Target[]) {
  return rows.length + ("root" in rows[0] ? " 个工作区" : " 个来源");
}
function MemberList({
  rows,
  manage,
  remind,
  disabled,
  edit,
}: MemberProps & { remind: boolean; disabled: boolean; edit?: () => void }) {
  const title = titles[category(rows[0])];
  return (
    <span className={css.count}>
      <Pop
        label={title + " · 来源明细"}
        value="来源明细"
        tone="plus"
        wide
        disabled={disabled}
      >
        {(close) => (
          <>
            <div className={css.overview}>
              <strong>
                {title} · {countLabel(rows)}
              </strong>
              <small className={s.muted}>
                当前计划&#x3000;{currentPlan(rows).label}
              </small>
            </div>
            <ul className={css.members}>
              {rows.map((row) => (
                <li key={record(row).id}>
                  <div>
                    <span>{row.name}</span>
                    <button
                      className={s.link}
                      type="button"
                      aria-label={"管理 " + row.name}
                      onClick={() => {
                        close();
                        manage(row);
                      }}
                    >
                      管理
                    </button>
                  </div>
                  <small className={s.muted}>
                    {row.blocked ||
                      (row.plan
                        ? planText(row.plan)
                        : currentPlan([row]).label)}
                    {" · "}
                    {describe(row, remind, false)}
                  </small>
                </li>
              ))}
            </ul>
            <div className={s.stay}>
              {edit && (
                <button
                  className={s.link}
                  type="button"
                  onClick={() => {
                    close();
                    edit();
                  }}
                >
                  修改同步频率
                </button>
              )}
              <button className={s.btn} type="button" onClick={close}>
                关闭
              </button>
            </div>
          </>
        )}
      </Pop>
    </span>
  );
}

function reversible(active: Target[]) {
  return active.every((t) =>
    t.plan ? t.plan.mode !== "fixed" || t.plan.times.length <= 8 : "root" in t,
  );
}

function PlanMenu({
  rows,
  active,
  undo,
  close,
  manage,
  commit,
  action,
  retry,
}: {
  rows: Target[];
  active: Target[];
  undo?: Timing[];
  close: () => void;
  manage: () => void;
  commit: (changes: ScheduleChange[]) => void;
  action: ReturnType<typeof useAction>;
  retry: () => void;
}) {
  const row = active[0];
  const options = presets(row.kind);
  const current = currentPlan(active);
  const index = options.findIndex((p) => samePlan(current.plan, p));
  const [pick, select] = useState(index);
  const [time, edit] = useState(
    current.plan?.mode === "fixed" ? current.plan.times[0] : "09:00",
  );
  const [review, show] = useState<ScheduleChange[] | null>(null);
  const plan = pick === -2 ? dailyPlan([time]) : options[pick];
  const changes =
    pick === -3 && undo
      ? active.map((row, i) => ({ row, plan: undo[i] }))
      : plan
        ? active.map((row) => ({ row, plan }))
        : [];
  const invalid =
    !changes.some(({ row, plan }) => !sameTiming(row.plan, plan)) ||
    (pick === -2 && !timeOfDay.safeParse(time).success);
  const display = titles[category(row)];
  const approved =
    changes.some(needsReview) ||
    (changes.length > 1 && category(row) === "questions");
  const single = rows.length === 1;
  function save() {
    if (invalid || action.disabled) return;
    if (review || !approved) commit(review ?? changes);
    else void action.submit(() => previewGroup(changes), show);
  }
  return (
    <>
      <div className={s.stack}>
        <strong>
          {display} ·{" "}
          {single
            ? row.name
            : active.length + ("root" in row ? " 个工作区" : " 个来源")}
        </strong>
        {rows.length !== active.length && (
          <small className={s.muted}>
            仅调整已启用的来源，其余 {rows.length - active.length} 个保持原状。
          </small>
        )}
        {index < 0 && (
          <small className={s.muted}>
            {current.plan === undefined
              ? "当前频率不一，选定后统一。"
              : "现有计划 · " +
                (current.plan ? planText(current.plan) : current.label)}
          </small>
        )}
        {review ? (
          <>
            <strong>核对本次范围 · {countLabel(active)}</strong>
            <small className={s.muted}>
              只变更同步频率，不扩大读取范围。有来源失效时，整组都不更改。
            </small>
            {review.map(({ row, plan, review: check }) =>
              check ? (
                <div key={record(row).id}>
                  <b>
                    {row.name} · {planText(check.details.schedule)}
                  </b>
                  <p>{check.details.impact}</p>
                  <p className={s.muted}>{check.details.scope}</p>
                </div>
              ) : (
                <p key={record(row).id}>
                  {row.name} · {plan ? planLabel(plan) : "每 30 分钟"}
                </p>
              ),
            )}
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
              <>
                <button
                  className={s.link}
                  type="button"
                  aria-pressed={pick === -3}
                  onClick={() => select(-3)}
                >
                  撤销上次修改 ·{" "}
                  {single && undo[0] ? planLabel(undo[0]) : "恢复各自计划"}
                  {pick === -3 ? " ✓" : ""}
                </button>
                {pick === -3 &&
                  !single &&
                  active.map((r, i) => (
                    <small key={record(r).id} className={s.muted}>
                      {r.name} · {undo[i] ? planText(undo[i]) : "每 30 分钟"}
                    </small>
                  ))}
              </>
            )}
          </fieldset>
        )}
        <ActionNotice error={action.error} retry={retry} />
        {!reversible(active) && (
          <small className={s.muted}>
            含旧版或复杂计划，应用后无法一键恢复原频率。
          </small>
        )}
        <small className={s.muted}>
          上海时间，拾知运行时检查。
          {row.kind === "projects"
            ? "仅检查已选工作区，不会自动加入新项目。"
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
                ? "核对范围"
                : "保存计划"}
        </button>
      </div>
    </>
  );
}

function SourceRow({
  rows,
  report,
  install,
  manage,
  retry,
}: MemberProps & {
  report: (m: string) => void;
  install: (next: Target[]) => void;
  retry: () => void;
}) {
  const [open, set] = useState(false);
  const [undo, remember] = useState<{ plans: Timing[]; key: string }>();
  const action = useAction();
  const reminder = useReadingOption("reminders") === "on";
  const row = rows[0];
  const label = titles[category(row)];
  const single = rows.length === 1;
  const active = rows.filter((r) => !r.blocked);
  const busy = rows.some((r) => r.blocked === "正在同步");
  const current = currentPlan(rows);
  function change(next: boolean) {
    if (action.busy) return;
    if (!action.blocked) action.clear();
    set(next);
  }
  function commit(changes: ScheduleChange[]) {
    void action.submit(
      () => saveGroup(changes, single),
      (saved) => {
        const restorable = reversible(active);
        remember(
          restorable
            ? { plans: active.map((r) => r.plan), key: selectionKey(saved) }
            : undefined,
        );
        set(false);
        install(saved);
        const result = currentPlan(saved);
        const who = single
          ? row.name
          : label +
            " · " +
            saved.length +
            ("root" in row ? " 个工作区" : " 个来源");
        report(
          who +
            (result.plan === undefined
              ? " · 已恢复各自计划"
              : " · 已保存为" + result.label),
        );
      },
    );
  }
  const access = () => {
    set(false);
    manage(active[0] ?? row);
  };
  const locked = busy || !active.length;
  const key = selectionKey(active);
  const summary = [countLabel(rows), shortStatus(rows, reminder)]
    .filter(Boolean)
    .join(" · ");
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
      detail={
        <span className={css.summary} title={summary}>
          {summary}
        </span>
      }
      onClick={locked ? (busy ? retry : access) : () => change(true)}
    >
      <MemberList
        rows={rows}
        manage={manage}
        remind={reminder}
        disabled={action.busy}
        edit={locked ? undefined : () => change(true)}
      />
      {locked ? (
        <button
          className={s.link}
          type="button"
          onClick={busy ? retry : access}
        >
          {busy ? "正在同步 · 刷新" : current.label} <Icon name="right" />
        </button>
      ) : (
        <Pop
          label={label + "同步计划" + (single ? " · " + row.name : "")}
          value={current.label}
          wide
          expanded={open}
          onExpanded={change}
        >
          {(close) => (
            <PlanMenu
              key={key}
              rows={rows}
              active={active}
              undo={undo?.key === key ? undo.plans : undefined}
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
  const ordered = entries && grouped(entries);
  return (
    <Group
      id="sources"
      title="资料来源"
      note={
        !!(ordered?.length || roots?.length) && (
          <p className={css.note}>
            同类来源可统一同步频率。已暂停的来源不会重新开启。
          </p>
        )
      }
      tools={
        <Pop tone="plus" label="添加来源" value="添加来源">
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
        ordered.map((rows) => (
          <SourceRow
            key={category(rows[0])}
            rows={rows}
            report={report}
            retry={retry}
            manage={(row) =>
              "entry" in row && (row.tool || row.entry.profile_access)
                ? access()
                : manage()
            }
            install={(next) => {
              const updated = new Map(next.map((r) => [record(r).id, r]));
              list.update((values) =>
                values.map((r) => updated.get(record(r).id) ?? r),
              );
            }}
          />
        ))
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
        <SourceRow
          rows={roots.map(projectTarget)}
          manage={organize}
          retry={retry}
          report={report}
          install={(next) => {
            const updated = new Map(next.map((r) => [record(r).id, r]));
            checks.update((values) => ({
              ...values,
              roots: values.roots.map((r) => {
                const saved = updated.get(r.id);
                return saved && "root" in saved ? saved.root : r;
              }),
            }));
          }}
        />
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

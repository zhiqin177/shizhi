"use client";

import { useEffect, useEffectEvent, useState } from "react";
import { stamp } from "@/lib/calendar";
import { explain, type ReadError } from "@/lib/client";
import { revoked } from "@/lib/desk-reads";
import {
  describePlan,
  readChecks,
  isProjectEmpty,
  progressSources,
  type SavedChecks,
} from "@/lib/project-daily";
import { getPortfolio, needsFolder, type Summary } from "@/lib/project-reading";
import { route } from "@/lib/reading-navigation";
import { DeskLink } from "../desk-navigation";
import { useWorkspace } from "../use-work";
import { when, type ProjectStart } from "./common";
import s from "./portfolio.module.css";

type Start = (value: ProjectStart) => void;
type Files = Awaited<ReturnType<typeof progressSources>>;
type Status = {
  asOf?: number;
  checks?: SavedChecks;
  problem?: ReadError;
  files?: Files;
  filesProblem?: ReadError;
};
type List = Awaited<ReturnType<typeof getPortfolio>>;

// Read persisted status only. The scheduler in the local service owns scans,
// including catch-up after a shutdown. Focusing this page grants nothing.
export function useProjectUpdates(
  data: List | undefined,
  install: (v: List) => void,
  enabled: boolean,
) {
  const { deny } = useWorkspace();
  const [status, save] = useState<Status>();
  const [attempt, renew] = useState(0);
  const observe = useEffectEvent(
    async (signal: AbortSignal, refresh: boolean) => {
      if (!data) return;
      const next: Status = {};
      const report = (err: unknown) => {
        const fault = explain(err);
        if (revoked(fault)) throw fault;
        return fault;
      };
      try {
        const page = refresh ? await getPortfolio(signal) : data;
        signal.throwIfAborted();
        try {
          next.checks = await readChecks(signal);
        } catch (err) {
          next.problem = report(err);
        }
        signal.throwIfAborted();
        if (
          page.projects.some((p) => p.state === "active" && !needsFolder(p))
        ) {
          try {
            next.files = await progressSources(signal);
          } catch (err) {
            next.filesProblem = report(err);
          }
        }
        if (signal.aborted) return;
        if (refresh) install(page);
        save({ ...next, asOf: Date.now() });
      } catch (err) {
        if (signal.aborted) return;
        const problem = explain(err);
        if (revoked(problem)) deny(problem);
        else save({ problem });
      }
    },
  );
  const ready = !!data && enabled;
  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    const { signal } = controller;
    let loading = false,
      refresh = attempt > 0;
    async function read() {
      if (
        signal.aborted ||
        document.hidden ||
        loading ||
        (refresh && document.querySelector("dialog[open]"))
      )
        return;
      loading = true;
      try {
        await observe(signal, refresh);
        refresh = true;
      } finally {
        loading = false;
      }
    }
    void read();
    const timer = window.setInterval(read, 60_000);
    document.addEventListener("visibilitychange", read);
    window.addEventListener("focus", read);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      window.removeEventListener("focus", read);
      document.removeEventListener("visibilitychange", read);
    };
  }, [ready, attempt]);
  return {
    status: ready ? status : undefined,
    retry: () => renew((n) => n + 1),
  };
}

export function ProjectToolbar({ start }: { start: Start }) {
  return (
    <div className={s.tools}>
      <button
        type="button"
        aria-haspopup="dialog"
        onClick={() => start({ kind: "manual" })}
      >
        手动添加
      </button>
      <button
        type="button"
        className={s.primary}
        aria-haspopup="dialog"
        onClick={() => start({ kind: "add" })}
      >
        添加项目
      </button>
    </div>
  );
}

export function ProjectOverview({
  projects,
  start,
  status,
  retry,
}: {
  projects: Summary[];
  start: Start;
  status?: Status;
  retry: () => void;
}) {
  const checks = status?.checks;
  const fresh = checks?.arrivals ?? [];
  const earlier = checks?.earlier ?? [];
  const empty = isProjectEmpty(projects);
  return (
    <>
      {checks && !!checks.roots.length && (
        <div className={s.checks}>
          {checks.roots.map((root, i) => {
            const duplicate =
              checks.roots.filter((r) => r.name === root.name).length > 1;
            const title = (duplicate ? i + 1 + " · " : "") + root.name;
            return (
              <div key={root.id} className={s.root}>
                <span>
                  <i aria-hidden className={s.folder} />
                  <bdi>{title}</bdi>
                </span>
                <span title={"上次检查 " + stamp(root.checked_at)}>
                  {describePlan(root)}
                </span>
                <button
                  type="button"
                  aria-label={"调整「" + title + "」的检查计划"}
                  onClick={() =>
                    start({ kind: "schedule", root: { ...root, name: title } })
                  }
                >
                  调整
                </button>
                {!root.issue && !root.overlap && status?.asOf && (
                  <small>上次检查 · {when(root.checked_at, status.asOf)}</small>
                )}
                {(root.issue || root.overlap) && (
                  <button
                    className={s.alert}
                    type="button"
                    onClick={() => start({ kind: "manage" })}
                  >
                    {root.issue || "位置有重叠，请核对工作区"} · 管理工作区 ›
                  </button>
                )}
              </div>
            );
          })}
          {fresh.length > 0 && (
            <button
              type="button"
              className={s.arrival}
              onClick={() =>
                start({ kind: "pending", ids: fresh.map((a) => a.id) })
              }
            >
              <strong>发现 {fresh.length} 个新项目</strong>
              <span>
                <bdi>{fresh[0].name}</bdi>
                {fresh.length > 1 ? " 等" : ""}
              </span>
              <b>查看项目 ›</b>
            </button>
          )}
          {!!earlier.length && (
            <button
              type="button"
              className={s.unseen}
              onClick={() =>
                start({ kind: "pending", ids: earlier, earlier: true })
              }
            >
              {earlier.length} 个项目待核对 ›
            </button>
          )}
        </div>
      )}
      {(status?.problem || status?.filesProblem) && (
        <div className={s.message} role="status">
          {status.problem
            ? "工作区检查结果暂不可用。"
            : "进度来源暂时无法核对。"}
          <button type="button" onClick={retry}>
            重新读取
          </button>
        </div>
      )}
      {empty && (
        <div className={s.welcome}>
          <i aria-hidden className={s.folder} />
          <h2>把正在做的项目放在这里</h2>
          <p>
            从已授权的应用中查找项目，也可以选择一个工作区，批量识别其中的项目。
          </p>
          <div className={s.actions}>
            <button
              className={s.primary}
              type="button"
              onClick={() => start({ kind: "apps" })}
            >
              从应用识别
            </button>
            <button type="button" onClick={() => start({ kind: "folder" })}>
              选择工作区 <i className={s.arrow} aria-hidden />
            </button>
          </div>
        </div>
      )}
      {empty && (
        <p className={s.footnote}>
          只跟进你确认的项目。随时可以添加项目、调整检查时间或暂停。
        </p>
      )}
    </>
  );
}

export function ProjectUpdates({
  project: p,
  status,
  start,
}: {
  project: Summary;
  status?: Status;
  start: Start;
}) {
  const notes =
    status?.checks?.roots.flatMap((root) =>
      root.activities.filter((a) => a.project_id === p.id),
    ) ?? [];
  const files = status?.files?.filter((f) => f.project === p.id) ?? [];
  const code = notes.find((n) => n.activity === "changed");
  const missing = notes.some((n) => n.activity === "missing");
  const uncertain = notes.some((n) => n.activity === "unknown");
  const active = p.state === "active" && !needsFolder(p);
  if (!active && !p.pending) return null;
  return (
    <div className={s.updates}>
      {active && !!files.length && (
        <DeskLink href={route("sources")}>
          进度来源 · <bdi>{files[0].name}</bdi>
          {files.length > 1
            ? " 等 " + files.length + " 份"
            : files[0].active
              ? files[0].automatic
                ? ""
                : "（手动）"
              : "（已暂停）"}{" "}
          ›
        </DeskLink>
      )}
      {active && !!status?.files && !files.length && (
        <button
          type="button"
          onClick={() => start({ kind: "progress", project: p })}
        >
          添加进度来源 ›
        </button>
      )}
      {active && code && (
        <span>
          代码有更新{code.latest_at ? "（" + stamp(code.latest_at) + "）" : ""}
          ，进度以你确认的记录为准
        </span>
      )}
      {active && missing && <span>上次检查未找到项目文件夹</span>}
      {active && uncertain && !missing && !code && (
        <span>暂时无法判断代码变化</span>
      )}
      {!!p.pending && (
        <button
          type="button"
          className={s.change}
          onClick={() => start({ kind: "changes", project: p })}
        >
          核对 {p.pending} 项变化 ›
        </button>
      )}
    </div>
  );
}

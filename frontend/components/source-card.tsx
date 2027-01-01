import Link from "next/link";
import { useState } from "react";
import { AppIcon } from "./app-icon";
import { IntakeDialog, useIntakeStep } from "./intake-window";
import { ReadError } from "@/lib/client";
import {
  type Source,
  type Run,
  source,
  run,
  write,
  read,
  sources,
  decision,
  byId,
  sameId,
  isDaily,
  pending,
} from "@/lib/operations";
import { stamp, originNames } from "@/lib/today";
import {
  ArrowsClockwise,
  CaretDown,
  ChatCircleText,
  FolderOpen,
  Newspaper,
  Stack,
  WarningCircle,
} from "./icons";
import { useAction, usePolling, useWorkspace } from "./use-work";
import { ActionError, PollNotice } from "./work";
import { scope } from "./source-form";
import { SourceSchedule } from "./source-schedule";
import { issues } from "@/lib/source-issues";
import { planText } from "@/lib/source-plan";
import { canBackfill, syncSource } from "@/lib/first-use";
import {
  receiptText,
  receiptNotes,
  sameWindow,
  type IntakeChoice,
} from "@/lib/intake-window";

const summary = {
  queued: "等待同步",
  running: "正在同步",
  done: "同步完成",
  partial: "部分完成",
  failed: "同步失败",
  interrupted: "同步中断",
  paused: "读取已暂停",
};
const statistics = {
  checked: "检查",
  added: "新增",
  updated: "更新",
  duplicates: "重复",
  filtered: "已过滤",
  missing: "缺失",
  removed: "已移除",
  ignored: "已跳过",
  failed: "失败",
};
function times(t: number | null) {
  return t === null ? "暂无记录" : stamp(t);
}
export function RunDetails({ job }: { job: Run }) {
  return (
    <div className="run-details">
      <div className="work-line">
        <strong>{summary[job.state]}</strong>
        <span className="quiet">
          {times(job.finished_at ?? job.started_at ?? job.created_at)}
        </span>
      </div>
      {job.window && (
        <p className="quiet">收录时间 · {receiptText(job.window)}</p>
      )}
      {job.window && !pending(job.state) && receiptNotes(job.window) && (
        <p>{receiptNotes(job.window)}</p>
      )}
      {!pending(job.state) && (
        <div className="work-meta">
          {(Object.keys(statistics) as (keyof typeof statistics)[]).map((k) => (
            <span key={k}>
              {statistics[k]} {job.stats[k]}
            </span>
          ))}
        </div>
      )}
      {job.stats.issues.map((s, i) => (
        <p key={i}>
          {Object.hasOwn(issues, s)
            ? issues[s]
            : "部分资料无法处理，已有内容会保留。"}
        </p>
      ))}
    </div>
  );
}
function Switch({
  on,
  label,
  disabled,
  change,
}: {
  on: boolean;
  label: string;
  disabled: boolean;
  change: () => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      className="source-switch"
      aria-label={label}
      aria-checked={on}
      disabled={disabled}
      onClick={change}
    >
      <span />
    </button>
  );
}

export function SourceCard({
  initial,
  projectName,
  hidden = false,
  icon,
  onChange,
}: {
  initial: Source;
  hidden?: boolean;
  icon?: string | null;
  onChange?: (updated: Source) => void;
  projectName?: string;
}) {
  const [item, set] = useState(initial);
  const [open, expand] = useState(false);
  const [editingPlan, editPlan] = useState(false);
  const [notice, notify] = useState("");
  const op = useAction();
  const dates = useIntakeStep<string>();
  const { demo } = useWorkspace();
  const { recent: job, kind, enabled, automatic } = item;
  const daily = isDaily(kind);
  const profile = item.profile_access;
  // Before the access marker, a profile could look identical to a plain
  // source with a custom plan. Its old PATCH would revoke the grant.
  const uncertain =
    profile === undefined &&
    !!item.schedule &&
    !item.app_key &&
    ["ai_file", "reports", "progress_file"].includes(kind);
  const independent = !!profile || uncertain;
  const recurring = !!item.schedule && item.schedule.mode !== "manual";
  const dailySwitch = daily && item.schedule?.mode !== "manual";
  const working = !!job && pending(job.state);
  const canPlan = !independent && !demo && enabled && !working;
  const gap = job && ["partial", "failed", "interrupted"].includes(job.state);
  const poll = usePolling(
    working ? job.id : null,
    async (signal) => {
      const update = await byId("sync-runs", job!.id, run, signal);
      if (
        update.source_id !== item.id ||
        update.created_at !== job!.created_at ||
        !sameWindow(job!.window, update.window)
      )
        throw new ReadError("stale");
      if (pending(update.state)) return { ...item, recent: update };
      const current = (await read("sources", sources, signal)).find(
        (v) => v.id === item.id,
      );
      if (!current) throw new ReadError("not_found", 404);
      if (
        current.recent?.id === update.id &&
        !sameWindow(current.recent.window, update.window)
      )
        throw new ReadError("stale");
      return current;
    },
    (updated) => {
      set((previous) =>
        previous.version === item.version && previous.recent?.id === job?.id
          ? updated
          : previous,
      );
      if (updated.version >= item.version) onChange?.(updated);
      return !!updated.recent && pending(updated.recent.state);
    },
  );
  function configure(active: boolean, auto: boolean) {
    if (independent) return;
    if (
      active &&
      !auto &&
      recurring &&
      !confirm(
        "改为手动同步会替换原收件计划。要保留当前频率，可改用暂停读取。确认改为手动同步？",
      )
    )
      return;
    notify("");
    void op.submit(
      () =>
        write("sources/" + item.id, source, "PATCH", {
          ...decision(item),
          enabled: active,
          automatic: active && auto,
        }).then((r) => sameId(item.id, r)),
      (updated) => {
        set(updated);
        onChange?.(updated);
        notify(
          !updated.enabled
            ? "已停止读取，已收录的资料保留。"
            : updated.automatic
              ? updated.schedule
                ? "已按原计划恢复读取。"
                : daily
                  ? "已开启每日核对。"
                  : "已开启自动同步。"
              : "已切换为手动同步。",
        );
      },
    );
  }
  function revoke() {
    if (
      profile !== "granted" ||
      op.disabled ||
      !confirm(
        "撤销「" +
          item.label +
          "」的读取授权并停止收件？已收录的资料会保留。撤销后无法在此页恢复。",
      )
    )
      return;
    notify("");
    void op.submit(
      async () => {
        const updated = await write("sources/" + item.id, source, "PATCH", {
          ...decision(item),
          enabled: false,
          automatic: false,
        });
        if (
          updated.id !== item.id ||
          updated.version <= item.version ||
          updated.profile_access !== "revoked" ||
          updated.enabled
        )
          throw new ReadError("stale", 409);
        return updated;
      },
      (updated) => {
        set(updated);
        onChange?.(updated);
      },
    );
  }
  const scopeKey = item.id + ":" + item.version;
  const dated = !demo && !uncertain && canBackfill(item);
  function sync(range?: IntakeChoice) {
    if (range && (!dated || dates.step?.target !== scopeKey)) return;
    notify("");
    void op.submit(
      () => syncSource(item, range),
      (result) => {
        if (range) dates.finish();
        const next = {
          ...item,
          recent: result,
          last_attempt: range ? item.last_attempt : result.created_at,
        };
        set(next);
        onChange?.(next);
        expand(true);
      },
    );
  }
  const Symbol = daily
    ? Newspaper
    : kind === "reports"
      ? FolderOpen
      : kind.startsWith("progress")
        ? Stack
        : ChatCircleText;
  const location = item.location.split("/").filter(Boolean).at(-1);
  const short = location || "本机可读范围";
  const title = daily
    ? kind === "grok_daily"
      ? "Grok Bot 本机缓存"
      : kind === "grok_file"
        ? "指定文件"
        : "专用文件夹"
    : item.label;
  const dailyOn = enabled && automatic;
  const counts = item.collected;
  const description =
    counts && (kind === "orca" || kind.endsWith("_history"))
      ? `${counts.total.toLocaleString("zh-CN")} 个问题 · ${counts.answered.toLocaleString("zh-CN")} 个有回答`
      : counts && kind === "grok_daily"
        ? `已收录 ${counts.total.toLocaleString("zh-CN")} 份日报`
        : counts && (kind === "ai_file" || kind === "ai_folder")
          ? "已收录 " + counts.total.toLocaleString("zh-CN") + " 条资料"
          : short;
  const onlyUnpaired =
    (kind === "orca" || kind.endsWith("_history") || kind.startsWith("ai_")) &&
    job?.state === "partial" &&
    job.stats.failed === 0 &&
    job.stats.issues.length === 1 &&
    job.stats.issues[0] === "unknown_pair";
  const origin = daily ? "grok_daily" : kind.split("_")[0];
  const family = Object.hasOwn(originNames, origin)
    ? (origin as keyof typeof originNames)
    : null;
  const partial = job?.state === "partial" && job.finished_at !== null;
  function status() {
    if (profile === "revoked") return "授权已撤销";
    if (!enabled) return "已暂停";
    if (working) return summary[job.state];
    if (gap) return onlyUnpaired ? "部分缺答" : "有缺口";
    if (!automatic) return "手动同步";
    if (recurring) return "按计划收件";
    return daily ? "每日核对" : "自动同步";
  }
  return (
    <article
      hidden={hidden}
      className={"source-card" + (daily ? " daily" : "")}
    >
      <div className="source-row">
        <AppIcon icon={demo ? null : icon}>
          <span className={"work-symbol" + (gap ? " warm" : "")}>
            <Symbol size={21} aria-hidden />
          </span>
        </AppIcon>
        <button
          id={"source-title-" + item.id}
          className="source-info"
          aria-expanded={open}
          aria-controls={"source-" + item.id}
          onClick={() => expand(!open)}
        >
          <span className="work-line">
            <strong>{title}</strong>
            <CaretDown size={14} aria-hidden />
          </span>
          <span className="source-subtitle">
            {projectName ? projectName + " · " : ""}
            {description}
          </span>
        </button>
        <div className="last-success">
          <span>{partial ? "上次检查" : "上次成功"}</span>
          <span>{times(partial ? job.finished_at : item.last_success)}</span>
        </div>
        <div className="source-status" role="status">
          <span
            className={
              "work-badge" + (!enabled ? " plain" : gap ? " warm" : "")
            }
          >
            {status()}
          </span>
        </div>
        {independent ? (
          <span className="quiet">应用来源</span>
        ) : dailySwitch ? (
          <Switch
            on={dailyOn}
            label={(recurring ? "按计划核对 " : "每日核对 ") + short}
            disabled={op.disabled}
            change={() => configure(!dailyOn, !dailyOn)}
          />
        ) : (
          <button
            className="text-link"
            disabled={op.disabled}
            onClick={() => configure(!enabled, !enabled && recurring)}
          >
            {enabled ? "暂停读取" : recurring ? "按原计划恢复读取" : "恢复读取"}
          </button>
        )}
      </div>
      {independent && (
        <p className="quiet">
          {uncertain
            ? "无法确认授权方式，已停用本页的授权和计划操作。请更新本机服务后再核对。"
            : profile === "revoked"
              ? "此来源的读取授权已撤销，已收录的资料保留。"
              : (enabled
                  ? "已单独授权，收件已开启。"
                  : "已授权，收件已暂停。") +
                "此页不能单独暂停或恢复收件，也不能调整应用的收件计划。"}
          {!demo && profile === "granted" && (
            <Link
              prefetch={false}
              className="text-link"
              href="/today?view=settings&panel=permissions"
            >
              前往权限管理
            </Link>
          )}
        </p>
      )}
      {profile !== "revoked" &&
        (item.schedule || (!independent && !demo) || dated) && (
          <div className="work-line quiet">
            {item.schedule && <span>收件计划 · {planText(item.schedule)}</span>}
            {item.next_collection_at != null && (
              <span>下次收件 · {stamp(item.next_collection_at)}</span>
            )}
            {dated && (
              <button
                type="button"
                className="text-link"
                aria-haspopup="dialog"
                aria-describedby={"source-title-" + item.id}
                disabled={op.disabled}
                onClick={() => {
                  op.clear();
                  notify("");
                  dates.begin(scopeKey);
                }}
              >
                按日期补收
              </button>
            )}
            {canPlan && (
              <button
                type="button"
                className="text-link"
                aria-haspopup="dialog"
                aria-describedby={"source-title-" + item.id}
                disabled={op.disabled}
                onClick={() => {
                  notify("");
                  op.clear();
                  editPlan(true);
                }}
              >
                调整收件计划
              </button>
            )}
            {!independent && !demo && (!enabled || working) && (
              <span>
                {enabled ? "同步结束后可调整计划。" : "恢复读取后可调整计划。"}
              </span>
            )}
          </div>
        )}
      {dates.step && dated && dates.step.target === scopeKey && (
        <IntakeDialog
          step={dates.step}
          action={op}
          existing={
            item.location && (daily || kind.startsWith("ai_")) ? short : title
          }
          recheck={() => window.location.reload()}
          confirm={sync}
        />
      )}
      {editingPlan && canPlan && (
        <SourceSchedule
          item={item}
          action={op}
          close={() => editPlan(false)}
          saved={(updated) => {
            set(updated);
            onChange?.(updated);
            editPlan(false);
            notify("收件计划已更新。");
          }}
        />
      )}
      {daily && item.location && !demo && (
        <p className="chosen-path">{item.location}</p>
      )}
      {gap && enabled && (
        <div className="source-warning">
          <WarningCircle aria-hidden size={17} />
          {onlyUnpaired
            ? "已收录的问答可在知识库查看。无法核对回答时只保留问题。"
            : job.message || "部分记录未能读取，展开查看详情。"}
        </div>
      )}
      {family && (
        <div className="source-links">
          <Link
            prefetch={false}
            className="text-link"
            href={"/library?source=" + family}
          >
            查看{originNames[family]}资料
          </Link>
          {(onlyUnpaired ||
            !!(
              counts &&
              counts.answered < counts.total &&
              (kind === "orca" || kind.endsWith("_history"))
            )) && (
            <Link
              prefetch={false}
              className="text-link"
              href={"/library?source=" + family + "&missing=1"}
            >
              查看缺答问题
            </Link>
          )}
        </div>
      )}
      {item.project_id && (
        <div className="source-links">
          <Link
            prefetch={false}
            className="text-link"
            href={"/projects/" + item.project_id}
          >
            查看项目进度
          </Link>
        </div>
      )}
      {notice && (
        <p className="quiet source-message" role="status">
          {notice}
        </p>
      )}
      <div id={"source-" + item.id} hidden={!open} className="source-expanded">
        <p>{scope(kind)}</p>
        {item.location && !daily && (
          <p className="chosen-path">
            {demo ? "隔离样例目录 / " + short : item.location}
          </p>
        )}
        <p className="quiet">上次尝试 · {times(item.last_attempt)}</p>
        {job ? (
          <RunDetails job={job} />
        ) : (
          <p className="quiet">还没有同步记录。</p>
        )}
        <div className="work-actions">
          <button
            className="outline-action"
            disabled={!enabled || working || op.disabled}
            onClick={() => sync()}
          >
            <ArrowsClockwise className={working ? "spin" : ""} size={17} />
            {working ? "同步中…" : "立即同步"}
          </button>
          {profile === "granted" && (
            <button
              type="button"
              className="text-link"
              disabled={op.disabled}
              onClick={revoke}
            >
              撤销读取授权
            </button>
          )}
          {!independent &&
            !daily &&
            enabled &&
            item.schedule?.mode !== "manual" && (
              <button
                className="text-link"
                disabled={op.disabled}
                onClick={() => configure(true, !automatic)}
              >
                {automatic ? "改为手动同步" : "开启自动同步"}
              </button>
            )}
          {!independent && dailySwitch && enabled && !automatic && (
            <button
              className="text-link"
              disabled={op.disabled}
              onClick={() => configure(false, false)}
            >
              暂停手动读取
            </button>
          )}
        </div>
        {!independent && !daily && enabled && !item.schedule && (
          <p className="quiet">
            开启自动同步后，约每 5 分钟检查一次，直到你关闭。
          </p>
        )}
      </div>
      <PollNotice poll={poll} />
      {!editingPlan && !dates.step && <ActionError error={op.error} />}
    </article>
  );
}

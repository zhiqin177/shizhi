"use client";

import Link from "next/link";
import { useState } from "react";
import { z } from "zod";
import { ReadError } from "@/lib/client";
import { byId, pending, picked, read, run, uid, write } from "@/lib/operations";
import type { Access } from "@/lib/reading-access";
import { planText } from "@/lib/source-plan";
import {
  previewOperation,
  runTool,
  saveOperation,
  toolKinds,
  type AccessReview,
  type Operation,
  type Tool,
} from "@/lib/tool-access";
import { Modal } from "./dialog";
import { ScheduleEditor } from "./source-schedule";
import { AddTool, categories, sourcesUrl } from "./tool-discovery";
import { useAction, usePolling, useRead, useWorkspace } from "./use-work";
import { PollNotice } from "./work";
import s from "./reading-access.module.css";
import t from "./tool-access.module.css";

const project = z.object({
  id: uid,
  version: z.int().positive(),
  name: z.string().min(1),
  state: z.string(),
});
type Project = z.infer<typeof project>;
type Entry = Access["tools"][number];
type Update = (message: string) => void;
const confirmation = {
  grant: "确认允许读取",
  start: "确认开启收件",
  pause: "确认暂停收件",
  revoke: "确认撤销授权",
  schedule: "确认更换计划",
};
const changes = {
  grant: "已允许读取，收件仍关闭。开启收件后可手动同步。",
  start: "已开启收件。可在工具的收件设置中立即同步。",
  pause: "收件已暂停，原授权范围保留。",
  revoke: "已撤销读取并停止收件，已收资料保留。",
  schedule: "已更新这个工具的收件计划。",
};
const guidance = {
  research:
    "选择一份 JSON、JSONL 或 NDJSON 问答导出文件。不会打开应用或读取其他聊天。",
  progress:
    "选择一份 JSON、Markdown 或 TXT 进度文件。新进度须本人核对后才会采纳。",
  reports:
    "选择专用报告文件夹，只检查第一层的 PDF、Word 文档、网页和纯文本等支持的文件。",
};
const taskState = {
  queued: "已排队",
  running: "正在同步",
  done: "同步完成",
  partial: "部分完成",
  failed: "同步失败",
  interrupted: "同步中断",
  paused: "已停止",
};
function accessLabel(tool: Tool) {
  if (!tool.readable) return "未授权";
  if (!tool.collecting) return "已允许读取 · 暂停收件";
  return "已开启收件 · " + planText(tool.schedule);
}

function ProjectTarget({
  value,
  choose,
  disabled,
}: {
  value?: Project;
  choose: (v?: Project) => void;
  disabled: boolean;
}) {
  const { data, error, reload } = useRead("tools:projects", (signal) =>
    read("projects", z.object({ projects: z.array(project) }), signal),
  );
  if (!data)
    return error ? (
      <button type="button" className={s.action} onClick={reload}>
        重新获取项目
      </button>
    ) : (
      <p role="status">正在核对跟进中的项目…</p>
    );
  const following = data.projects.filter((p) => p.state === "active");
  if (!following.length)
    return <p className={s.help}>请先在项目中选择跟进，再设置进度来源。</p>;
  return (
    <label className={t.field}>
      跟进中的项目
      <select
        disabled={disabled}
        value={value?.id ?? ""}
        onChange={(e) => choose(following.find((p) => p.id === e.target.value))}
      >
        <option value="">请选择一个项目</option>
        {following.map((p) => (
          <option value={p.id} key={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </label>
  );
}

function ManageTool({
  entry,
  close,
  changed,
}: {
  entry: Entry;
  close: () => void;
  changed: Update;
}) {
  const { tool } = entry;
  const action = useAction();
  const [location, select] = useState("");
  const [target, choose] = useState<Project>();
  const [review, show] = useState<AccessReview>();
  const [editing, edit] = useState(false);
  const [job, setJob] = useState(entry.recent);
  const running = job && pending(job.state);
  const poll = usePolling(
    running ? job.id : null,
    async (signal) => {
      const current = await byId("sync-runs", job!.id, run, signal);
      if (current.source_id !== tool.source_id)
        throw new ReadError("stale", 409);
      return current;
    },
    (current) => {
      setJob(current);
      return pending(current.state);
    },
  );
  function cancel() {
    if (action.busy) return;
    if (action.blocked || job !== entry.recent) changed("");
    else close();
  }
  function preview(operation: Operation) {
    void action.submit(
      () => previewOperation(tool, operation),
      (next) => {
        edit(false);
        show(next);
      },
    );
  }
  if (editing)
    return (
      <ScheduleEditor
        item={{
          label: tool.name,
          schedule: tool.schedule,
          automatic: tool.schedule.mode !== "manual",
        }}
        action={action}
        submitPlan={(schedule) => preview({ action: "schedule", schedule })}
        close={() => (action.blocked ? cancel() : edit(false))}
        review
      />
    );
  const folder = tool.purpose === "reports";
  const projectRequired = tool.purpose === "progress";
  return (
    <Modal
      key={review ? "review" : "edit"}
      title={
        review ? "核对授权范围" : tool.readable ? "收件与授权" : "允许读取"
      }
      variant={s.dialog + " " + t.dialog}
      onClose={cancel}
    >
      <div className={s.copy}>
        <strong>
          {tool.name} · {categories[tool.purpose]}
        </strong>
        <p>{tool.scope}</p>
      </div>
      {review ? (
        <>
          <dl className={t.review}>
            <dt>{folder ? "收件箱" : "文件"}</dt>
            <dd>
              {review.input.operation.action === "grant"
                ? review.input.operation.location
                : review.details.target}
            </dd>
            {review.details.project && (
              <>
                <dt>项目</dt>
                <dd>{review.details.project}</dd>
              </>
            )}
            <dt>收件计划</dt>
            <dd>{planText(review.details.schedule)}</dd>
          </dl>
          <p className={t.impact}>{review.details.impact}</p>
          <p className={s.help}>原件保持不变。不会扩大模型、外发或设备权限。</p>
        </>
      ) : tool.readable ? (
        <>
          <p className={t.impact}>
            {accessLabel(tool)}
            {!tool.collecting && " · 保留计划为" + planText(tool.schedule)}
          </p>
          <div className={s.actions}>
            {tool.collecting && (
              <button
                className={s.action}
                type="button"
                disabled={action.disabled || !!running}
                onClick={() => void action.submit(() => runTool(tool), setJob)}
              >
                {running ? "正在同步…" : "立即同步"}
              </button>
            )}
            <button
              className={s.action}
              type="button"
              disabled={action.disabled}
              onClick={() =>
                preview({ action: tool.collecting ? "pause" : "start" })
              }
            >
              {tool.collecting ? "暂停收件" : "开启收件"}
            </button>
            <button
              className={s.action}
              type="button"
              disabled={action.disabled || !!running}
              onClick={() => {
                action.clear();
                edit(true);
              }}
            >
              调整计划
            </button>
          </div>
          {job && (
            <p role="status">
              最近一次 · {taskState[job.state]}
              {!running &&
                " · 新增 " +
                  job.stats.added +
                  " · 更新 " +
                  job.stats.updated +
                  " · 重复 " +
                  job.stats.duplicates +
                  " · 待补 " +
                  job.stats.missing +
                  " · 失败 " +
                  job.stats.failed}
              {job.message && "。" + job.message}
            </p>
          )}
          <PollNotice poll={poll} />
          <Link prefetch={false} className={t.inline} href={sourcesUrl}>
            在资料来源查看读取位置与收件详情
          </Link>
        </>
      ) : (
        <>
          <p className={s.help}>{guidance[tool.purpose]}</p>
          {projectRequired && (
            <ProjectTarget
              value={target}
              choose={choose}
              disabled={action.disabled}
            />
          )}
          <label className={t.field}>
            {folder ? "报告收件箱" : "指定文件"}
            <input
              autoComplete="off"
              spellCheck={false}
              placeholder="选择位置，或填写完整本机路径"
              maxLength={1024}
              disabled={action.disabled}
              value={location}
              onChange={(e) => select(e.target.value)}
            />
          </label>
          <button
            type="button"
            className={s.action}
            disabled={action.disabled}
            onClick={() =>
              void action.submit(
                () =>
                  write("sources/pick", picked, "POST", {
                    kind: toolKinds[tool.purpose],
                  }),
                (result) => select(result.location),
              )
            }
          >
            {folder ? "选择文件夹" : "选择文件"}
          </button>
          <p className={s.help}>预览只核对位置和文件类型，不读取正文。</p>
        </>
      )}
      {action.error && (
        <p className={s.notice} role="alert">
          {action.error.message}
        </p>
      )}
      <footer className={s.footer}>
        <button
          type="button"
          className={s.action}
          disabled={action.busy}
          onClick={cancel}
        >
          {action.blocked
            ? "关闭并刷新"
            : review || !tool.readable
              ? "取消"
              : "关闭"}
        </button>
        {review ? (
          <>
            <button
              type="button"
              className={s.link}
              disabled={action.disabled}
              onClick={() => {
                show(undefined);
                action.clear();
              }}
            >
              返回
            </button>
            <button
              type="button"
              className={s.primary}
              disabled={action.disabled}
              onClick={() =>
                void action.submit(
                  () => saveOperation(tool, review),
                  () => changed(changes[review.details.action]),
                )
              }
            >
              {confirmation[review.details.action]}
            </button>
          </>
        ) : tool.readable ? (
          <button
            type="button"
            className={t.revoke}
            disabled={action.disabled}
            onClick={() => preview({ action: "revoke" })}
          >
            撤销读取授权
          </button>
        ) : (
          <button
            type="button"
            className={s.primary}
            disabled={
              action.disabled ||
              !location.trim() ||
              (projectRequired && !target)
            }
            onClick={() =>
              preview({
                action: "grant",
                location,
                ...(target && {
                  project_id: target.id,
                  project_version: target.version,
                }),
              })
            }
          >
            预览范围
          </button>
        )}
      </footer>
    </Modal>
  );
}

export function ToolAccess({
  entries,
  changed,
}: {
  entries: Entry[];
  changed: Update;
}) {
  const { demo, discovery } = useWorkspace();
  const [current, manage] = useState<Entry | "add">();
  if (demo) return null;
  const close = () => manage(undefined);
  return (
    <>
      <h2>本机工具</h2>
      <div className={s.row}>
        <div className={s.copy}>
          <strong>从工具收件</strong>
          <p>手动添加或从本机发现。先保存用途，再单独允许读取和收件。</p>
        </div>
        <button
          type="button"
          className={s.action}
          aria-haspopup="dialog"
          onClick={() => manage("add")}
        >
          <i className={s.plus} aria-hidden />
          添加工具
        </button>
      </div>
      {entries.map((row) => (
        <div key={row.tool.id} className={s.row}>
          <div className={s.copy}>
            <strong>
              {row.tool.name} · {categories[row.tool.purpose]}
            </strong>
            <p>{accessLabel(row.tool)}</p>
          </div>
          <button
            type="button"
            className={s.action}
            aria-haspopup="dialog"
            aria-label={
              row.tool.name +
              " · " +
              (row.tool.readable ? "收件与授权" : "允许读取")
            }
            onClick={() => manage(row)}
          >
            {row.tool.readable ? "收件与授权" : "允许读取"}
          </button>
        </div>
      ))}
      {current === "add" ? (
        <AddTool
          tools={entries.map((row) => row.tool)}
          discovery={!!discovery}
          close={close}
          changed={changed}
        />
      ) : (
        current && (
          <ManageTool entry={current} close={close} changed={changed} />
        )
      )}
    </>
  );
}

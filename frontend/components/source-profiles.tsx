import { useState } from "react";
import Link from "next/link";
import { ReadError } from "@/lib/client";
import {
  type ClassificationTarget,
  type Profile,
  changeProfile,
  collectOnce,
  matchesProfile,
  planText,
  purposes,
  sourceKind,
} from "@/lib/profile-contracts";
import {
  type Project,
  type Source,
  byId,
  picked,
  pending,
  run,
  write,
} from "@/lib/operations";
import { ActionError, PollNotice } from "./work";
import { useAction, usePolling } from "./use-work";
import { Modal } from "./dialog";
import { FolderOpen, Plus } from "./icons";
import { RunDetails } from "./source-card";
import type { ProfileActions } from "./source-classification";
import { PlanDialog } from "./source-plan";

type ProfilePanel = Omit<ProfileActions, "close"> & {
  projects: Project[];
  sources: Source[];
  classify: (target: ClassificationTarget) => void;
};
type Intent = "grant" | "revoke" | "start" | "stop" | "sync";
const titles = {
  grant: "允许读取",
  revoke: "撤回读取许可",
  start: "开启收件",
  stop: "暂停收件",
  sync: "手动收件",
};
const formats = {
  research: "选择一份 JSON、JSONL 或 NDJSON 格式的问答导出文件。",
  reports:
    "只检查专用文件夹的第一层，支持 PDF、DOCX、Markdown、TXT、HTML 和 CSV。",
  progress: "选择已跟进项目的一份 JSON、Markdown 或 TXT 文件。",
};
const extensions = {
  research: /\.(?:json|jsonl|ndjson)$/i,
  reports: /./,
  progress: /\.(?:json|md|txt)$/i,
};

function ScopeDialog({
  row,
  intent,
  source,
  projects,
  close,
  refresh,
  complete,
}: ProfileActions & {
  row: Profile;
  intent: Intent;
  source?: Source;
  projects: Project[];
}) {
  const [path, input] = useState("");
  const [projectId, select] = useState("");
  const action = useAction();
  const picker = useAction();
  const granting = intent === "grant";
  const folder = row.purpose === "reports";
  const progress = row.purpose === "progress";
  const project = projects.find((p) => p.id === projectId);
  const busy = action.busy || picker.busy;
  const location = path.trim();
  const invalid =
    granting &&
    (!location.startsWith("/") ||
      location.length < 2 ||
      location.length > 1024 ||
      !extensions[row.purpose].test(location) ||
      (progress && !project));
  function cancel() {
    if (busy) return;
    close();
    if (action.blocked) refresh();
  }
  function submit() {
    if (busy || invalid || action.blocked) return;
    if (intent === "sync") {
      if (source)
        void action.submit(
          () => collectOnce(row, source),
          () => complete(row.name + " 已提交一次收件，进度可在应用卡片查看。"),
        );
      return;
    }
    void action.submit(
      () =>
        changeProfile(
          row,
          granting
            ? {
                field: "permission",
                enabled: true,
                location,
                project,
              }
            : intent === "revoke"
              ? {
                  field: "permission",
                  enabled: false,
                }
              : { field: "collection", enabled: intent === "start" },
        ),
      (saved) =>
        complete(
          saved.name +
            " " +
            (granting
              ? "已允许读取，尚未开启收件。"
              : intent === "revoke"
                ? "已撤回读取许可并停止收件。"
                : intent === "start"
                  ? "已开启收件。"
                  : "已暂停收件，读取许可仍保留。"),
        ),
    );
  }
  return (
    <Modal title={titles[intent]} variant="work-dialog" onClose={cancel}>
      <div className="work-stack">
        <div className="work-line">
          <strong>{row.name}</strong>
          <span className="work-badge">{purposes[row.purpose]}</span>
        </div>
        <p>{row.scope}</p>
        {granting ? (
          <>
            {progress &&
              (projects.length ? (
                <label className="work-field">
                  跟进中的项目
                  <select
                    value={projectId}
                    disabled={busy || action.blocked}
                    onChange={(e) => select(e.target.value)}
                  >
                    <option value="">请选择项目</option>
                    {projects.map((p) => (
                      <option value={p.id} key={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
              ) : (
                <div className="work-aside">
                  请先跟进一个项目。
                  <Link className="desk-cta" prefetch={false} href="/projects">
                    去项目跟进
                  </Link>
                </div>
              ))}
            <div className="source-path">
              <label className="work-field">
                {folder ? "专用收件箱" : "文件位置"}
                <input
                  data-initial
                  autoComplete="off"
                  spellCheck={false}
                  maxLength={1024}
                  value={path}
                  placeholder="选择或粘贴本机完整路径"
                  disabled={busy || action.blocked}
                  onChange={(e) => {
                    input(e.target.value);
                    picker.clear();
                    action.clear();
                  }}
                />
              </label>
              <button
                className="outline-action"
                disabled={busy || action.blocked || picker.blocked}
                onClick={() =>
                  void picker.submit(
                    () =>
                      write("sources/pick", picked, "POST", {
                        kind: sourceKind[row.purpose],
                      }),
                    (result) => {
                      input(result.location);
                      action.clear();
                    },
                  )
                }
              >
                <FolderOpen size={17} />
                {picker.busy ? "等待选择…" : folder ? "选择文件夹" : "选择文件"}
              </button>
            </div>
            <p className="quiet">{formats[row.purpose]}</p>
            <ActionError error={picker.error} recheck={picker.clear} />
            {location && <p className="chosen-path">{location}</p>}
            <p>只允许读取所选范围，收件保持关闭。更换位置需先撤回许可。</p>
          </>
        ) : (
          <>
            {source && <p className="chosen-path">{source.location}</p>}
            {intent === "start" && (
              <>
                <p>{planText(row.schedule)}</p>
                <p>
                  {row.schedule.mode === "manual"
                    ? "开启后，只有点击手动收件才会读取。"
                    : "开启后，拾知运行时将按计划读取这个范围。可随时暂停。"}
                </p>
              </>
            )}
            {intent === "stop" && (
              <p>停止当前和后续收件，保留读取许可、收件计划和已有资料。</p>
            )}
            {intent === "revoke" && (
              <p>同时停止收件。已有资料和时间计划保留，恢复时需重新授权。</p>
            )}
            {intent === "sync" && <p>立即读取这一次，收件计划保持不变。</p>}
          </>
        )}
        <ActionError error={action.error} recheck={cancel} />
        <div className="work-actions end">
          <button className="outline-action" disabled={busy} onClick={cancel}>
            取消
          </button>
          <button
            className="work-button"
            disabled={busy || action.blocked || invalid}
            onClick={submit}
          >
            {action.busy ? "正在提交…" : "确认" + titles[intent]}
          </button>
        </div>
      </div>
    </Modal>
  );
}

function ProfileCard({
  row,
  source,
  projects,
  refresh,
  complete,
  classify,
}: Omit<ProfilePanel, "sources"> & { row: Profile; source?: Source }) {
  const [intent, open] = useState<Intent | "plan">();
  const [recent, result] = useState(source?.recent);
  const running = recent && pending(recent.state);
  const poll = usePolling(
    running ? recent.id : null,
    async (signal) => {
      const task = await byId("sync-runs", recent!.id, run, signal);
      if (task.source_id !== row.source_id) throw new ReadError("stale");
      return task;
    },
    (task) => {
      result(task);
      return pending(task.state);
    },
  );
  const mismatch = row.readable && (!source || !matchesProfile(row, source));
  const actions = { row, refresh, complete, close: () => open(undefined) };
  const project = projects.find((p) => p.id === row.project_id);
  return (
    <article className="source-card work-stack small-gap" aria-label={row.name}>
      <div className="work-line">
        <strong>{row.name}</strong>
        <span className="quiet">{purposes[row.purpose]}</span>
        <span className={"work-badge" + (row.collecting ? "" : " plain")}>
          {mismatch
            ? "待核对"
            : !row.readable
              ? "未允许读取"
              : row.collecting
                ? "已允许读取 · 收件已开启"
                : "已允许读取 · 收件已关闭"}
        </span>
      </div>
      <p className="quiet">
        {project && project.name + " · "}
        {row.scope}
      </p>
      <p className="quiet">计划 · {planText(row.schedule)}</p>
      {mismatch ? (
        <div className="work-note caution" role="alert">
          读取范围或版本已变化，请先核对。
          <button className="text-link" onClick={refresh}>
            重新读取
          </button>
        </div>
      ) : (
        <>
          {source && (
            <details>
              <summary className="text-link">查看读取位置</summary>
              <p className="chosen-path">{source.location}</p>
            </details>
          )}
          {recent && <RunDetails job={recent} />}
          <PollNotice poll={poll} />
          <div className="work-actions">
            {!row.readable && (
              <button className="outline-action" onClick={() => open("grant")}>
                允许读取
              </button>
            )}
            {row.readable && (
              <button
                className="outline-action"
                onClick={() => open(row.collecting ? "stop" : "start")}
              >
                {row.collecting ? "暂停收件" : "开启收件"}
              </button>
            )}
            {row.collecting && (
              <button
                className="text-link"
                disabled={!!running}
                onClick={() => open("sync")}
              >
                {running ? "正在收件…" : "手动收件"}
              </button>
            )}
            <button className="text-link" onClick={() => open("plan")}>
              收件计划
            </button>
            <button
              className="text-link"
              onClick={() => classify({ kind: "edit", row })}
            >
              调整归类
            </button>
            {row.readable && (
              <button className="text-link" onClick={() => open("revoke")}>
                撤回读取许可
              </button>
            )}
          </div>
          {intent === "plan" ? (
            <PlanDialog {...actions} />
          ) : (
            intent && (
              <ScopeDialog
                {...actions}
                intent={intent}
                projects={projects}
                source={source}
              />
            )
          )}
        </>
      )}
    </article>
  );
}

export function ProfileSection({
  items,
  sources,
  ...props
}: ProfilePanel & { items: Profile[] }) {
  const byId = new Map(sources.map((source) => [source.id, source]));
  return (
    <section className="source-section" aria-label="应用用途与收件">
      <h2>应用用途与收件</h2>
      <p>
        先归类，再决定允许读取的位置。收件单独开启，暂停或撤回许可都保留已有资料。
      </p>
      {items.length ? (
        <div className="work-list grants">
          {items.map((row) => (
            <ProfileCard
              key={row.id + "." + row.version}
              row={row}
              source={row.source_id ? byId.get(row.source_id) : undefined}
              {...props}
            />
          ))}
        </div>
      ) : (
        <div className="empty-box">
          还没有归类的应用。可从发现列表中选择，或手动填写名称。
        </div>
      )}
      <button
        className="text-link"
        onClick={() => props.classify({ kind: "manual" })}
      >
        <Plus size={16} aria-hidden />
        手动添加应用
      </button>
    </section>
  );
}

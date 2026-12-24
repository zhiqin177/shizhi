import { useState, type FormEvent } from "react";
import Link from "next/link";
import {
  type SourceKind,
  type Project,
  isDaily,
  write,
  picked,
  source,
} from "@/lib/operations";
import { Modal } from "./dialog";
import { ActionError } from "./work";
import { useAction, useDirty } from "./use-work";
import { FolderOpen, ShieldCheck } from "./icons";

export const kinds: Record<SourceKind, string> = {
  codex_history: "ChatGPT · Codex",
  claude_history: "Claude Code",
  deepseek_history: "DeepSeek Harness",
  workbuddy_history: "WorkBuddy",
  qwen_history: "千问工作台",
  gemini_history: "Gemini CLI",
  ai_file: "AI 导出文件",
  ai_folder: "AI 专用资料夹",
  orca: "Orca 本机历史",
  grok: "Grok Bot 本机缓存",
  orca_export: "Orca 导出文件",
  grok_export: "Grok Bot 导出文件",
  reports: "报告收件箱",
  progress_file: "指定进度文件",
  progress_drop: "进度投递目录",
  grok_file: "日报 · 单个文件",
  grok_folder: "日报 · 专用文件夹",
  grok_daily: "日报 · Grok Bot 本机缓存",
};
const groups: { label: string; options: SourceKind[] }[] = [
  {
    label: "研究问答",
    options: ["orca", "grok", "orca_export", "grok_export"],
  },
  { label: "报告", options: ["reports"] },
  { label: "项目进度", options: ["progress_file", "progress_drop"] },
  {
    label: "Grok Bot 日报",
    options: ["grok_file", "grok_folder", "grok_daily"],
  },
];
export const schedule =
  "拾知运行时按上海时间每天 09:00 核对。未收到时再于 09:10、09:30、10:00 补查。";
const research =
  "收录各领域的研究问题与可核实的同轮回答，过滤闲聊、需求和操作指令。";
export function scope(kind: SourceKind) {
  if (kind.endsWith("_history"))
    return (
      "只检索" +
      kinds[kind] +
      "已获授权的本机会话，不会拉取云端历史。" +
      research
    );
  if (kind === "ai_file" || kind === "ai_folder")
    return (
      (kind === "ai_file" ? "只读所选文件。" : "只读所选资料夹第一层。") +
      "对话只收研究问答，文档作为资料收录。"
    );
  if (kind === "orca")
    return (
      "仅检查本机可读的 Orca 会话历史，覆盖范围受本机索引限制。" + research
    );
  if (kind === "grok")
    return "仅检查 Grok Bot 本机可读的对话缓存，不读取云端。" + research;
  if (kind === "reports")
    return "只收专用文件夹第一层的报告。支持带文字的 PDF、DOCX、Markdown、TXT、HTML、CSV。";
  if (kind.startsWith("progress"))
    return (
      (kind === "progress_file"
        ? "只读所选进度文件。"
        : "只读专用文件夹第一层的进度文件。") +
      "支持 JSON、Markdown、TXT。新进度先交给你核对。"
    );
  if (kind === "grok_daily")
    return "仅在本机缓存查找 Grok Bot 日报，不会同时开启研究收集。";
  if (isDaily(kind))
    return (
      (kind === "grok_file" ? "只读所选日报文件。" : "只读专用文件夹第一层。") +
      "支持 Markdown、TXT、JSON、JSONL。请提前让 Grok Bot 投递。"
    );
  return "只读你指定的 JSON 或 JSONL 文件。" + research;
}

export function SourceForm({
  initial,
  initialProject = "",
  projects,
  close,
  added,
}: {
  initial: SourceKind;
  initialProject?: string;
  projects: Project[];
  close: () => void;
  added: (daily: boolean) => void;
}) {
  const [kind, choose] = useState(initial);
  const [location, path] = useState("");
  const [automatic, auto] = useState(false);
  const [project, select] = useState(initialProject);
  const save = useAction(),
    pick = useAction();
  const native = ["orca", "grok", "grok_daily"].includes(kind);
  const folder = ["reports", "progress_drop", "grok_folder"].includes(kind);
  const daily = isDaily(kind),
    progress = kind.startsWith("progress");
  const busy = pick.busy || save.busy;
  const valid =
    (native ||
      (location.trim().startsWith("/") && location.trim().length > 1)) &&
    (!progress || !!project);
  const confirmClose = useDirty(
    !!(location || (project && project !== initialProject) || automatic) &&
      !save.busy,
  );
  const cancel = () => {
    if (!busy && confirmClose()) close();
  };
  function submit(e: FormEvent) {
    e.preventDefault();
    if (!valid || busy) return;
    void save.submit(
      () =>
        write("sources", source, "POST", {
          kind,
          confirm: true,
          automatic: daily || automatic,
          ...(!native && { location: location.trim() }),
          ...(progress && { project_id: project }),
        }),
      () => added(daily),
    );
  }
  return (
    <Modal title="添加资料来源" variant="work-dialog" onClose={cancel}>
      <form className="work-stack" onSubmit={submit} autoComplete="off">
        <label className="work-field">
          读取内容
          <select
            data-initial
            value={kind}
            disabled={busy || save.blocked}
            onChange={(e) => {
              choose(e.target.value as SourceKind);
              path("");
              select(
                e.target.value.startsWith("progress") ? initialProject : "",
              );
              auto(false);
              save.clear();
              pick.clear();
            }}
          >
            {groups.map((g) => (
              <optgroup label={g.label} key={g.label}>
                {g.options.map((k) => (
                  <option key={k} value={k}>
                    {kinds[k]}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
          <small>{scope(kind)}</small>
        </label>
        {progress &&
          (projects.length ? (
            <label className="work-field">
              对应项目
              <select
                required
                disabled={busy}
                value={project}
                onChange={(e) => select(e.target.value)}
              >
                <option value="">选择跟进中的项目</option>
                {projects.map((p) => (
                  <option value={p.id} key={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <div className="work-aside">
              需要先选定一个跟进中的项目。
              <Link prefetch={false} href="/projects" className="desk-cta">
                去项目跟进
              </Link>
            </div>
          ))}
        {!native && (
          <div className="work-stack small-gap">
            <div className="source-path">
              <label className="work-field">
                {folder ? "文件夹位置" : "文件位置"}
                <input
                  value={location}
                  disabled={busy}
                  required
                  maxLength={1024}
                  spellCheck={false}
                  placeholder="选择或粘贴本机完整路径"
                  onChange={(e) => {
                    path(e.target.value);
                    pick.clear();
                  }}
                />
              </label>
              <button
                type="button"
                className="outline-action"
                disabled={busy}
                onClick={() =>
                  void pick.submit(
                    () => write("sources/pick", picked, "POST", { kind }),
                    (v) => {
                      path(v.location);
                      pick.clear();
                    },
                  )
                }
              >
                <FolderOpen size={17} />
                {pick.busy ? "等待选择…" : folder ? "选择文件夹" : "选择文件"}
              </button>
            </div>
            <p className="quiet">
              选择只填入位置。授权范围限于这里，不会扫描整个桌面或磁盘。
            </p>
            {location && <p className="chosen-path">{location}</p>}
            {pick.error && (
              <p className="error-line" role="alert">
                {pick.error.message}
              </p>
            )}
          </div>
        )}
        {daily ? (
          <div className="work-aside">
            <strong>开启即持续授权，重启后仍生效。</strong>
            <p>{schedule}关闭即停止。更换位置请关闭原位置后重新选择。</p>
          </div>
        ) : (
          <label className="work-check">
            <input
              type="checkbox"
              disabled={busy}
              checked={automatic}
              onChange={(e) => auto(e.target.checked)}
            />
            <span>
              持续自动同步
              <small>
                拾知运行时约每 5 分钟核对一次。关闭时，只在点击同步后读取。
              </small>
            </span>
          </label>
        )}
        <div className="work-line quiet">
          <ShieldCheck size={16} />
          只用于本机整理，不会同时授权模型发送。
        </div>
        <ActionError error={save.error} />
        <div className="work-actions end">
          <button
            className="outline-action"
            type="button"
            disabled={busy}
            onClick={cancel}
          >
            取消
          </button>
          <button
            className="work-button"
            type="submit"
            disabled={busy || save.blocked || !valid}
          >
            {save.busy
              ? "正在保存…"
              : daily
                ? "开启日报检查"
                : automatic
                  ? "授权并开启自动同步"
                  : "授权手动同步"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

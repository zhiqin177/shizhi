import { client, explain, ReadError } from "./client";
import type { Job, Library, Project, Projects, Reading } from "./contracts";

export type Part<T> =
  { data: T; error?: never } | { error: ReadError; data?: never };
export type Dashboard = {
  demo: boolean;
  discoveryCount?: number;
  discoveryPrompt?: number;
  projects: Part<Projects>;
  library: Part<Library>;
  live: Part<Reading>;
  issue: Part<Reading | null>;
  job: Part<Job | null>;
};

export async function part<T>(request: Promise<T>): Promise<Part<T>> {
  try {
    return { data: await request };
  } catch (error) {
    const problem = explain(error);
    if (problem.unauthorized) throw problem;
    return { error: problem };
  }
}

export async function loadDesk(signal: AbortSignal): Promise<Dashboard> {
  if (!(await client.session(signal)).authenticated)
    throw new ReadError("login_required", 401);
  const [workspace, projects, library, live, job] = await Promise.all([
    client.workspace(signal),
    part(client.projects(signal)),
    part(client.library(signal)),
    part(client.live(signal)),
    part(client.jobs(signal).then((r) => r.jobs[0] ?? null)),
  ]);
  const latest = live.data?.latest;
  let issue: Part<Reading | null> = { data: null };
  if (latest) issue = await part(readIssue(latest.cutoff, signal));
  return {
    demo: workspace.demonstration,
    ...(workspace.discovery_prompt != null && {
      discoveryPrompt: workspace.discovery_prompt,
    }),
    ...(workspace.discovery_count != null && {
      discoveryCount: workspace.discovery_count,
    }),
    projects,
    library,
    live,
    issue,
    job,
  };
}
export async function readIssue(
  cutoff: number,
  signal: AbortSignal,
  offset = 0,
  newsOffset = 0,
) {
  const result = await client.issue(cutoff, signal, offset, newsOffset);
  if (
    result.issue?.cutoff !== cutoff ||
    result.offset !== offset ||
    result.news_offset !== newsOffset
  )
    throw new ReadError("stale");
  return result;
}

import { hm, shortDay } from "./calendar";
export {
  hm,
  shortDay,
  iso,
  stamp,
  dateLabel,
  labels,
  originNames,
  fieldNames,
  kindNames,
  issueTitle,
} from "./calendar";
export function dueText(p: Project, today: string) {
  if (!p.due) return "待补充";
  if (p.bucket === "today") return "今天";
  return (
    (p.bucket === "overdue" ? "已逾期 · " : "") +
    shortDay(p.due, p.due.slice(0, 4) !== today.slice(0, 4))
  );
}
export function intro(list: Project[], at: number) {
  const hour = Number(hm(at).slice(0, 2));
  const greet =
    hour < 6
      ? "夜深了"
      : hour < 12
        ? "上午好"
        : hour < 18
          ? "下午好"
          : "晚上好";
  const due = list.filter((p) => p.bucket === "today");
  const late = list.filter((p) => p.bucket === "overdue");
  const pending = list.filter((p) => p.pending > 0);
  const count = due.length
    ? "今天有 " + due.length + " 项到期"
    : late.length
      ? "有 " + late.length + " 项已逾期"
      : list.length
        ? "有 " + list.length + " 个项目在跟进"
        : "欢迎回到拾知";
  const first = late[0] || due[0] || list[0];
  const action = first?.next_step;
  const hint = action
    ? "先" +
      action.slice(0, 30).replace(/[。！]+$/, "") +
      (action.length > 30 ? "…" : "。")
    : first
      ? "「" + first.name + "」的下一步待补充。"
      : "还没有跟进的项目。";
  return {
    title: greet + "，" + count + "。",
    hint:
      hint +
      (pending.length
        ? pending.length === 1
          ? " " + pending[0].name + "有新进度，等你核对。"
          : " 有 " + pending.length + " 个项目等你核对。"
        : ""),
  };
}
export function jobState(job: Job) {
  if (job.error?.code === "stale_preview") return "预览已失效";
  switch (job.state) {
    case "queued":
      return "已排队";
    case "running":
      return "正在整理";
    case "waiting":
      return "未发送";
    case "done":
      return job.usage.structure === "omissions" ? "部分完成" : "模型摘要";
    case "fallback":
      return job.error?.code === "interrupted"
        ? "上次中断，保留本机摘录"
        : "未生成，保留本机摘录";
    case "local":
      return "本机摘录";
  }
}
export function activeProjects(d: Dashboard) {
  return d.projects.data?.projects.filter((p) => p.state === "active") ?? [];
}
export function highlights(d: Dashboard) {
  const published = d.issue.data?.news ?? [];
  const news = [...(d.live.data?.news ?? []), ...published].filter(
    (n) => n.state === "available" && n.title,
  );
  const first = news.find((n) => n.kind === "benchmark") ?? news[0];
  const second =
    news.find((n) => n !== first && n.kind === "practice") ??
    news.find((n) => n !== first);
  return first ? (second ? [first, second] : [first]) : [];
}

export type View =
  | "brief"
  | "next"
  | "recent"
  | "news"
  | "job"
  | "status"
  | "menu"
  | "tools"
  | "find"
  | `project:${string}`
  | `entry:${string}`
  | `article:${number}`;
export function parseView(search: string): View | null {
  const value = new URLSearchParams(search).get("view");
  return value &&
    /^(brief|next|recent|news|job|status|(entry|project):[0-9a-f]{32})$/.test(
      value,
    )
    ? (value as View)
    : null;
}

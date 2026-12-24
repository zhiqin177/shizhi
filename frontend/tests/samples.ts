import type { Card, Job, Project, Reading } from "@/lib/contracts";
import type { Dashboard } from "@/lib/today";

export const noon = Date.parse("2026-12-23T12:00:00+08:00");
export const project: Project = {
  id: "1".repeat(32),
  name: "语音笔记",
  next_step: "复核说话人标签",
  stage: "内测",
  pending: 1,
  state: "active",
  risk: "",
  due: "2026-12-25",
  bucket: "upcoming",
  updated_at: noon,
  provenance: { due: [{ label: "试用进度.md", kind: "progress_file", observed_at: noon }] },
};
export const card: Card = {
  id: "2".repeat(32),
  title: "转写对比",
  category: "question",
  excerpt: "首字延迟 220 毫秒",
  missing: "",
  corrected: false,
  updated_at: noon,
  created_at: noon,
  project_ids: [project.id],
  sources: [{ source: "orca", locator: "语音研究", observed_at: noon }],
};
export const job: Job = {
  id: "3".repeat(32),
  label: "模拟核对",
  purpose: "summary",
  state: "done",
  created_at: noon,
  model: "offline",
  summary: { items: [{ text: "只有试用用户可用", refs: ["N1"] }] },
  materials: [{ ref: "N1", text: "仅向试用用户开放" }],
  local: [{ text: "摘录只限试用", refs: ["N1"] }],
  usage: { structure: "valid" },
  error: null,
};
export const last = {
  kind: "noon" as const,
  start_at: noon - 64800000,
  cutoff: noon,
  created_at: noon,
  catch_up: false,
};
export const live: Reading = {
  as_of: noon + 1000,
  next_at: noon + 21600000,
  generating: false,
  last_success: noon - 1000,
  latest: last,
  issue: null,
  incomplete: 0,
  pending: 1,
  actions: [],
  total: 0,
  offset: 0,
  news_total: 0,
  news_offset: 0,
  items: [],
  news: [],
};
export const issue: Reading = {
  ...live,
  issue: last,
  actions: [
    {
      name: project.name,
      next_step: project.next_step,
      stage: "内测",
      due: "2026-12-25",
      changed: true,
    },
  ],
  items: [
    {
      title: "录音测试",
      excerpt: "一次试录",
      sources: ["orca"],
      state: "available",
      late: false,
      missing: false,
      published_at: noon - 1200,
    },
  ],
  total: 1,
  news: [
    {
      topic: "转写",
      title: "延迟测试",
      kind: "benchmark",
      source: "Grok Bot 日报",
      excerpt: "安静环境的中位数 220 毫秒",
      step: "",
      method: "",
      stated_date: false,
      late: false,
      state: "available",
      published_at: noon - 120000,
    },
  ],
  news_total: 1,
};
export const desk: Dashboard = {
  demo: true,
  projects: { data: { today: "2026-12-23", projects: [project] } },
  library: { data: { items: [card], total: 1 } },
  live: { data: live },
  issue: { data: issue },
  job: { data: job },
};
export const authenticated = { authenticated: true };

export function dataFor(path: string) {
  switch (path.split("?")[0]) {
    case "/api/v1/session/status":
      return authenticated;
    case "/api/v1/workspace":
      return { demonstration: true };
    case "/api/v1/projects":
      return desk.projects.data;
    case "/api/v1/library":
      return desk.library.data;
    case "/api/v1/briefs":
      return path.includes("?") ? issue : live;
    case "/api/v1/jobs":
      return { jobs: [job] };
    case "/api/v1/library/" + card.id:
      return { ...card, body: "首字延迟为 220 毫秒。" };
    default:
      throw new Error("unexpected request");
  }
}

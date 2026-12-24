import type { Edition, Issue } from "@/lib/editions";
import type { Evidence, Choices, Topic, Method, Devices } from "@/lib/journal";
export const key = "a".repeat(32),
  other = "b".repeat(32);
export const noon = Date.parse("2026-12-23T12:00:00+08:00"),
  hour = 3600000;
export const lunch: Issue = {
  kind: "noon",
  start_at: noon - 18 * hour,
  cutoff: noon,
  created_at: noon,
  catch_up: false,
};
export const evening: Issue = {
  kind: "evening",
  start_at: noon,
  cutoff: noon + 6 * hour,
  created_at: noon + 6 * hour,
  catch_up: false,
};
export const issue: Edition = {
  as_of: noon + 8 * hour,
  start_at: noon,
  next_at: noon + 24 * hour,
  synced_at: noon + 5 * hour,
  generating: false,
  last_success: noon + 5 * hour,
  latest: evening,
  history: [evening, lunch],
  more_history: false,
  issue: evening,
  actions: [
    {
      name: "练习",
      next_step: "核对第一批",
      due: "2026-12-27",
      risk: "",
      stage: "复盘",
      confirmed_at: noon + hour,
      near: true,
      changed: true,
    },
  ],
  incomplete: 0,
  pending: 1,
  offset: 0,
  total: 1,
  items: [
    {
      title: "录音环境补充说明",
      category: "report",
      excerpt: "噪声会干扰录音。",
      missing: false,
      sources: ["reports"],
      revision: "import",
      published_at: noon - 18 * 60_000,
      received_at: noon + 12 * 60_000,
      late: true,
      state: "available",
    },
  ],
  news_total: 1,
  news_offset: 0,
  news: [
    {
      state: "available",
      title: "语音 2.0",
      kind: "feedback",
      source: "Grok Bot 日报",
      topic: "语音-2.0",
      excerpt: "个人体验",
      url: "https://fixture.example/test",
      published_at: noon + hour,
      received_at: noon + hour,
      late: false,
      stated_date: false,
      method: "",
      step: "",
    },
  ],
};
export const live: Edition = {
  ...issue,
  issue: null,
  start_at: evening.cutoff,
};
export const evidence: Evidence = {
  id: key,
  version: 1,
  source: "Grok Bot 日报",
  channel: "independent",
  kind: "benchmark",
  topic: "弦音-2.0",
  title: "转写延迟",
  url: "https://fixture.example/audio",
  excerpt: "同一设备",
  facts: {
    scope: "",
    task: "首字转写",
    conditions: "安静室内",
    result: "220 毫秒",
    limitation: "未测户外",
    comparison: "上一版",
  },
  reviewed: false,
  archived: false,
  published_at: noon,
  received_at: noon + hour,
  stated_date: false,
  origin_ids: [other],
  saved_version: 0,
  project_id: null,
};
export const topic: Topic = {
  label: "弦音 2.0",
  topic: evidence.topic,
  evidence: [evidence],
  total: 1,
  gaps: ["缺少公告"],
  suggestion: "复测",
  references: [key],
};
export const empty: Choices = {
  prefer: [],
  reduce: [],
  days: null,
  version: 0,
  state: "empty",
  confirmed_at: null,
  basis: "",
  default_days: 7,
};
export const chosen: Choices = {
  ...empty,
  days: 0,
  state: "active",
  confirmed_at: noon,
  version: 1,
  prefer: ["语音"],
};
export const method: Method = {
  key: "launch",
  source: "本机整理",
  url: "",
  title: "测试升级",
  terms: [],
  applies: "内测",
  limit: "缺样本时不可用",
  steps: ["固定任务", "对照"],
  example: "用一组录音复核延迟",
  template: "任务和环境｜\n测量结果｜",
  saved_version: 0,
  article_version: null,
  project_id: null,
};
const url = "http://localhost:12345";
export const devices: Devices = {
  mode: "preview",
  url,
  devices: [],
  grant: {
    label: "手机",
    requested: false,
    expires_at: noon,
    id: key,
    url: url + "/#pair=" + key + ".B" + "A".repeat(86),
  },
};

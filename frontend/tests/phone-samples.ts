import type { Feed, Progress, Projects, Slot } from "@/phone/projection";

export const card: Progress = {
  alias: "测量工具",
  stage: "校准",
  updated: "2026-12-31T23:59",
  latest: "样本已经去重。",
  next: "复核离群值",
  due: "2027-01-01",
  history: [
    ["12 月 30 日", "收齐记录。"],
    ["2026-12-31", "核对重复项。"],
  ],
};
export const projectPage: Projects = {
  schema_version: "phone.projects.v1",
  items: [card],
};
export const item: Slot = {
  section: "news",
  day: "2026-12-30",
  time_info: {
    basis: "original",
    precision: "day",
    datetime: "2026-12-30",
    label: "原文 · 2026 年 12 月 30 日",
  },
  story: {
    state: "available",
    title: "测量精度更新",
    topic: "测量",
    excerpt: "支持按来源筛选。",
    source: "每日摘录",
    kind: "lead",
    published_at: 1798560000000,
    received_at: null,
    late: false,
    stated_date: true,
    stated_time: false,
    url: "",
    method: "",
    step: "",
  },
};
export const feed: Feed = {
  schema_version: "phone.feed.v1",
  today: "2027-01-01",
  items: [item],
  next_page: {
    before: null,
    offset: 0,
    cutoff: 1798689600000,
    news_offset: 12,
  },
};
export const last: Feed = {
  ...feed,
  items: [
    {
      ...item,
      section: "product",
      story: { ...item.story, title: "怎样核对表格" },
    },
  ],
  next_page: null,
};

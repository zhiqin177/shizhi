import { describe, expect, it } from "vitest";
import {
  advances,
  continuation,
  feedSchema,
  projectsSchema,
} from "@/phone/projection";
import { pageFor, readingPath } from "@/phone/route";
import type { Feed, Progress, Projects, Slot } from "@/phone/projection";

const card: Progress = {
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
const projectPage: Projects = {
  schema_version: "phone.projects.v1",
  items: [card],
};
const item: Slot = {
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
const feed: Feed = {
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
const last: Feed = {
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

describe("strict approved card schema", () => {
  it("accepts the full 20-card response and calendar-valid history without splitting Unicode", () => {
    const complete = {
      ...card,
      alias: "🌊".repeat(32),
      latest: "测".repeat(140),
      next: "查".repeat(120),
      history: Array(5).fill(["2 月 29 日", "核".repeat(64)]),
    };
    const full = {
      ...projectPage,
      items: Array.from({ length: 20 }, (_, i) => ({
        ...complete,
        alias: "🌊".repeat(30) + String(i).padStart(2, "0"),
      })),
    };
    expect(projectsSchema.parse(full)).toEqual(full);
    expect(
      projectsSchema.safeParse({ ...full, items: [...full.items, complete] })
        .success,
    ).toBe(false);
  });
  it.each([
    { alias: "" },
    { alias: "甲".repeat(33) },
    { stage: "长".repeat(25) },
    { latest: "" },
    { latest: "展".repeat(141) },
    { next: "续".repeat(121) },
    { glyph: "remote" },
    { history: [["2027-02-29", "文字"]] },
    { history: [["4 月 31 日", "文字"]] },
    { history: [["6 月 2 日", ""]] },
    { history: Array(6).fill(["1 月 2 日", "改"]) },
    { due: "2027-02-29" },
    { due: "2027-10-01T00:00" },
    { updated: "2026-12-31T24:00" },
    { updated: "2026-12-31T23:59Z" },
    { updated: "2026-12-31T23:59:59" },
    { updated: "2026-11-31T00:00" },
    { source_id: "not a mobile field" },
    { risk: "hidden" },
    { device: "not approved" },
    { name: "private name" },
  ])("rejects invalid or non-mobile properties %#", (extra) => {
    expect(
      projectsSchema.safeParse({
        ...projectPage,
        items: [{ ...card, ...extra }],
      }).success,
    ).toBe(false);
  });
  it("does not accept a desktop envelope, an unversioned array or a changed version", () => {
    for (const p of [
      { ...projectPage, schema_version: "phone.progress.v1" },
      projectPage.items,
      { ...projectPage, credentials: 1 },
      { items: [] },
    ]) {
      expect(projectsSchema.safeParse(p).success).toBe(false);
    }
    expect(projectsSchema.parse({ ...projectPage, items: [] }).items).toEqual(
      [],
    );
  });
});

describe("reader time precision and public continuation", () => {
  it("preserves the release day and exactly proven midnight", () => {
    expect(feedSchema.parse(feed).items[0].time_info).toEqual(item.time_info);
    const exact = {
      ...item,
      story: { ...item.story, stated_time: true },
      time_info: {
        ...item.time_info,
        precision: "minute",
        datetime: "2026-12-30T00:00+08:00",
        label: "原文 · 2026 年 12 月 30 日 00:00",
      },
    };
    expect(
      feedSchema.parse({ ...feed, items: [exact] }).items[0].time_info,
    ).toEqual(exact.time_info);
  });
  it.each([
    { label: "原文 · 2026 年 12 月 30 日 00:00" },
    { datetime: "2026-12-29" },
    { datetime: "2026-12-30T00:00+08:00" },
    {
      precision: "minute",
      datetime: "2026-12-30T00:00+08:00",
      label: "原文 · 2026 年 12 月 30 日 00:00",
    },
    {
      precision: "minute",
      datetime: "2026-12-30T09:33+07:00",
      label: "原文 · 2026 年 12 月 30 日 09:33",
    },
    {
      precision: "unknown",
      datetime: null,
      basis: "unknown",
      label: "时间未注明",
    },
  ])("rejects inconsistent date or precision %#", (partial) => {
    const broken = { ...item, time_info: { ...item.time_info, ...partial } };
    expect(feedSchema.safeParse({ ...feed, items: [broken] }).success).toBe(
      false,
    );
  });
  it("never accepts metadata or unexpected reader query capabilities", () => {
    expect(
      feedSchema.safeParse({ ...feed, schema_version: "phone.feed.v2" })
        .success,
    ).toBe(false);
    for (const extra of [
      { before: 1 },
      { owner: 1 },
      { query: "q" },
      { news_offset: -1 },
      { offset: 10000001 },
    ]) {
      expect(
        feedSchema.safeParse({
          ...feed,
          next_page: { ...feed.next_page, ...extra },
        }).success,
      ).toBe(false);
    }
    for (const extra of [
      { origin_path: "home" },
      { device_id: "example" },
      { owner: "no" },
    ]) {
      expect(
        feedSchema.safeParse({
          ...feed,
          items: [{ ...item, story: { ...item.story, ...extra } }],
        }).success,
      ).toBe(false);
    }
  });
  it("treats a live cutoff as absent and only follows forward offsets or an older cutoff", () => {
    const live: Feed = {
      ...feed,
      next_page: { cutoff: null, before: null, offset: 0, news_offset: 12 },
    };
    expect(continuation(live)).toEqual({ offset: 0, news_offset: 12 });
    expect(advances({}, live)).toBe(true);
    expect(advances({ news_offset: 12 }, live)).toBe(false);
    expect(advances({ news_offset: 24 }, live)).toBe(false);
    expect(advances({ cutoff: 1 }, live)).toBe(false);
    expect(advances({ cutoff: 1 }, feed)).toBe(false);
    expect(advances({ cutoff: 1798689600001 }, feed)).toBe(true);
    expect(advances({}, last)).toBe(true);
    expect(continuation(last)).toBeUndefined();
  });
  it("keeps old bookmarks and never serializes an article, item, or query", () => {
    for (const route of [
      "#home",
      "#live",
      "#history",
      "#projects",
      "#feed",
      "#connection",
    ]) {
      expect(readingPath(pageFor(route))).toBe(route);
    }
    expect(readingPath(pageFor(""))).toBe("#feed");
    expect(readingPath(pageFor("#article"))).toBe("#feed");
    expect(pageFor("#projects?owner=foo").query).toEqual({});
  });
});

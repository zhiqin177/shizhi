import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Source, sourceTitle } from "@/components/daily-reading/feed";
import { sourceLabel } from "@/components/read-ui";
import { scope } from "@/components/source-form";
import type { Story } from "@/lib/reader-data";

afterEach(cleanup);

function article(source: string, title: string, url = ""): Story {
  const id = "a".repeat(32);
  return {
    id,
    key: "article:" + id,
    version: 1,
    title: "松堤资讯",
    section: "news",
    summary: "",
    summary_kind: "excerpt",
    source,
    risk: "",
    missing: "",
    topic: "",
    tags: [],
    favorite: false,
    corrected: false,
    day: "2026-12-31",
    day_end: true,
    today_end: true,
    time_info: {
      basis: "daily",
      precision: "day",
      label: "当日",
      datetime: null,
    },
    daily_original: {
      state: "available",
      text: "虚构的新闻正文。",
      url,
      report: { id: "b".repeat(32), version: 1, title, position: 1 },
    },
  };
}

it("keeps the internal daily family neutral and separates the native cache", () => {
  expect(sourceLabel("grok_daily")).toBe("每日资讯");
  expect(sourceLabel("grok")).toBe("Grok Bot");
  expect(scope("grok_file") + scope("grok_folder")).not.toContain("Grok");
  expect(scope("grok_daily")).toContain("Grok Bot");
});

it.each([
  [
    "指定文件",
    "松堤日报",
    "https://publisher.example.org/item",
    "publisher.example.org",
  ],
  ["指定文件", "松堤日报", "", "松堤日报"],
  ["专用文件夹", "Grok Bot 每日资讯", "", "专用文件夹"],
  ["Grok Bot 日报", "每日资讯", "", "Grok Bot 日报"],
  ["每日资讯", "Grok Bot 每日资讯", "", "每日资讯"],
  ["每日资讯", "虚构账号@example.invalid", "", "每日资讯"],
])(
  "shows the verified link, report or receipt for %s and %s",
  (source, title, url, expected) => {
    render(<Source item={article(source, title, url)} open={vi.fn()} />);
    expect(
      screen.getByRole("button", { name: "查看出处 · " + expected }),
    ).toBeVisible();
  },
);

it.each([
  ["original", "原文 · 12 月 27 日", "发布日期 · 12 月 27 日"],
  ["daily", "日报 · 12 月 27 日", "日报 · 12 月 27 日"],
  ["record", "本机记录 · 12 月 27 日", "本机记录 · 12 月 27 日"],
] as const)(
  "separates %s dates from the availability of daily text",
  (basis, label, expected) => {
    const item = article("每日资讯", "虚构简讯");
    item.time_info = { basis, label, precision: "day", datetime: "2026-12-27" };
    item.daily_original = { state: "missing", text: "", report: null, url: "" };
    render(<Source item={item} open={vi.fn()} />);
    expect(screen.getByText(expected)).toHaveAttribute("title", expected);
    expect(sourceTitle(item)).toBe("资料出处");
    expect(screen.queryByText(/^原文 ·/)).toBeNull();
  },
);

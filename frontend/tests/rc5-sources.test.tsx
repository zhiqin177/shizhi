import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Row, Source, sourceTitle } from "@/components/daily-reading/feed";
import { sourceLabel } from "@/components/read-ui";
import { scope } from "@/components/source-form";
import {
  feed,
  matchesSection,
  todayScope,
  type Story,
} from "@/lib/reader-data";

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

it("keeps Today scoped to news when leaving research with an active search and date", () => {
  const all = { section: "all", q: "虚构", day: "2026-12-31" } as const;
  const research = todayScope({ ...todayScope(all), section: "research" });
  const question = {
    section: "research",
    key: "entry:" + "c".repeat(32),
  } as const;
  expect(research).toEqual({ ...all, section: "research" });
  expect(matchesSection(research, question)).toBe(true);
  expect(matchesSection(all, question)).toBe(true);
  const back = todayScope({ ...research, section: "all" });
  expect(back).toEqual({ ...all, daily_only: true });
  expect(matchesSection(back, question)).toBe(false);
  const news = article("每日资讯", "虚构简讯");
  expect(matchesSection(back, { ...news, section: "research" })).toBe(false);
  for (const section of ["news", "product", "tech"] as const) {
    const item = { ...news, section };
    expect(matchesSection(back, item)).toBe(true);
    expect(matchesSection(research, item)).toBe(false);
    expect(matchesSection(todayScope({ ...research, section }), item)).toBe(
      true,
    );
  }
});

function preview(item: Story, compact = true) {
  const target = {
    link: item,
    scope: todayScope({ section: "all", q: "" }),
    anchor: item.key,
  };
  return <Row compact={compact} item={item} target={target} open={vi.fn()} />;
}

it("uses only verified report positions for six separate Today headlines", () => {
  const items = Array.from({ length: 6 }, (_, index) => {
    const story = article("每日资讯", "虚构日报");
    story.title = "虚构工具更新第" + (index + 1) + "项";
    story.id = String(index + 1).repeat(32);
    story.key = "article:" + story.id;
    const report = story.daily_original!.report!;
    report.position = index + 1;
    report.sectioned = true;
    return story;
  });
  const { items: rows } = feed.parse({
    schema_version: "reading.feed.v1",
    snapshot: "fixture",
    today: "2026-12-31",
    items,
    next_cursor: null,
  });
  const { container, rerender } = render(
    <>
      {rows.map((item) => (
        <div key={item.id}>{preview(item)}</div>
      ))}
    </>,
  );
  expect(screen.getAllByRole("article")).toHaveLength(6);
  expect(
    Array.from(
      container.querySelectorAll(".reading-item-number"),
      (n) => n.textContent,
    ),
  ).toEqual(["01", "02", "03", "04", "05", "06"]);
  expect(container.querySelectorAll(".reading-news-copy")).toHaveLength(6);
  expect(screen.getAllByRole("button", { name: /阅读全文/ })).toHaveLength(6);
  for (const item of rows)
    expect(screen.getByRole("heading", { name: item.title })).toBeVisible();
  rerender(preview(article("每日资讯", "普通日报")));
  expect(container.querySelector("[data-report-item]")).toBeNull();
});

it("limits only the Today presentation and keeps the original, source and warning intact", () => {
  const item = article("每日资讯", "虚构简讯");
  item.risk = "待核实线索，暂不作为结论。".repeat(8);
  const text = "第一段。\n" + "第二段内容。".repeat(300) + "\n结尾限定。";
  item.daily_original!.text = text;
  const { container, rerender } = render(preview(item));
  expect(container.querySelector(".reading-news-copy")?.textContent).toBe(text);
  expect(container.querySelectorAll(".reading-paragraph")).toHaveLength(3);
  expect(screen.getByRole("article")).toHaveAttribute("data-compact");
  expect(screen.getByRole("button", { name: /阅读全文/ })).toBeVisible();
  expect(screen.getByRole("button", { name: /查看出处/ })).toBeVisible();
  expect(screen.getByText(item.risk)).toHaveAttribute("title", item.risk);
  rerender(preview(item, false));
  expect(screen.getByRole("article")).not.toHaveAttribute("data-compact");
  expect(container.querySelector(".reading-news-copy")?.textContent).toBe(text);
});

it.each(["missing", "ambiguous"] as const)(
  "never labels %s copy as full text",
  (state) => {
    const item = article("每日资讯", "虚构简讯");
    item.daily_original = { state, text: "", report: null, url: "" };
    item.summary = "仅有摘录。".repeat(90);
    render(preview(item));
    expect(
      screen.getByText(
        state === "missing" ? "未提供该条原文" : "无法唯一对应原文",
      ),
    ).toBeVisible();
    expect(screen.getByText(/已有摘录/)).toBeVisible();
    expect(screen.queryByRole("button", { name: /阅读全文/ })).toBeNull();
  },
);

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

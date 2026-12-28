import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import { Phone } from "@/phone/phone";
import { live } from "./journal-samples";
import {
  feedSchema,
  projectsSchema,
  type Feed,
  type Slot,
} from "@/phone/projection";
import type { Reader, Snapshot } from "@/phone/session";

const title = "折页新增按修订日期筛选版本，日期缺失时保留原有索引";
const excerpt =
  "虚构快讯。" +
  "有文字层的文档按列名定位。".repeat(11) +
  "\n最后一行仅在中央索引展示。";
function news(name: string, text: string, source = "Grok Bot 日报"): Slot {
  return {
    section: "news",
    day: "2026-12-26",
    time_info: {
      basis: "original",
      precision: "minute",
      datetime: "2026-12-26T17:42+08:00",
      label: "原文 · 12 月 26 日 17:42",
    },
    story: {
      state: "available",
      kind: "announcement",
      topic: "版本筛选",
      title: name,
      excerpt: text,
      source,
      stated_date: true,
      stated_time: true,
      published_at: 1798278120000,
      received_at: null,
      late: false,
      method: "",
      step: "",
      url: "",
    },
  };
}
const brief = news(title, excerpt);
const other = news("图像检索仅覆盖带文字层的资料", "虚构素材，不含扫描页。");
const summary: Slot = {
  section: "research",
  day: "2026-12-26",
  time_info: {
    basis: "confirmed",
    precision: "minute",
    datetime: "2026-12-26T15:01+08:00",
    label: "摘要确认 · 12 月 26 日 15:01",
  },
  story: {
    state: "available",
    category: "report",
    title: "研究摘要",
    excerpt: "研究样例仅允许对比公开的索引字段。",
    published_at: 1798268460000,
    received_at: null,
    late: false,
    missing: false,
    sources: [],
    revision: null,
  },
};
const question: Slot = {
  section: "research",
  day: "2026-12-25",
  time_info: {
    basis: "record",
    precision: "minute",
    datetime: "2026-12-25T09:34+08:00",
    label: "本机记录 · 12 月 25 日 09:34",
  },
  story: {
    state: "available",
    category: "question",
    title: "如何区分修订日期与导入时间？",
    excerpt: "资料记录的是哪一种时间？",
    published_at: 1798162440000,
    received_at: null,
    late: false,
    missing: true,
    sources: ["orca"],
    revision: null,
  },
};
function page(items: Slot[], next = 0): Feed {
  return feedSchema.parse({
    schema_version: "phone.feed.v1",
    today: "2026-12-26",
    items,
    next_page: next
      ? { before: null, cutoff: null, offset: 0, news_offset: next }
      : null,
  });
}
function reading(...feed: Feed[]): Snapshot {
  return {
    screen: "reading",
    page: { view: "feed", query: {} },
    busy: false,
    supportsFeed: true,
    supportsProjects: true,
    feed,
  };
}

// Only feed/progress view state is simulated. No pairing, transport, device
// keys, real storage, microphone or browser is needed to mount this view.
function mount(initial: Snapshot) {
  let state = initial;
  const listeners = new Set<() => void>();
  const publish = (next: Snapshot) => {
    state = next;
    listeners.forEach((f) => f());
  };
  const more = vi.fn(async () => {});
  const reader = {
    subscribe(f: () => void) {
      listeners.add(f);
      return () => listeners.delete(f);
    },
    snapshot: () => state,
    more,
    refresh: vi.fn(),
  } as unknown as Reader;
  render(<Phone reader={reader} />);
  return {
    more,
    publish,
    replace: (next: Snapshot) => act(() => publish(next)),
  };
}
const button = (name: string) => screen.getByRole("button", { name });
const tap = (name: string) => fireEvent.click(button(name));
const toolbar = (name: string) =>
  within(screen.getByRole("navigation", { name: "文章导航" })).getByRole(
    "button",
    { name },
  );
const search = (value: string) => {
  tap("搜索资讯");
  fireEvent.change(screen.getByRole("searchbox"), { target: { value } });
};
const copy = () => document.querySelector(".reading-room");

beforeAll(() => {
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
  }
});
beforeEach(() => {
  history.replaceState(null, "", "#feed");
  vi.stubGlobal("scrollY", 0);
  vi.stubGlobal(
    "scrollTo",
    vi.fn((_x: number, y: number) => {
      vi.stubGlobal("scrollY", y);
    }),
  );
  vi.stubGlobal(
    "fetch",
    vi.fn(() => {
      throw Error("unexpected network");
    }),
  );
});
afterEach(() => {
  cleanup();
  expect(fetch).not.toHaveBeenCalled();
});

describe("手机阅读 · 按已获准的字段逐条显示", () => {
  it("keeps every projected line on the home page without collapsing two related articles", () => {
    const long = "虚构样本".repeat(15) + "结尾";
    const older = news(long, "");
    older.time_info = {
      basis: "daily",
      precision: "day",
      datetime: "2026-12-25",
      label: "日报 · 12 月 25 日",
    };
    older.day = "2026-12-25";
    mount(reading(page([brief, other, older])));
    const cards = screen.getAllByRole("article");
    expect(cards).toHaveLength(3);
    expect(cards[0].querySelector("p")?.textContent).toBe(excerpt);
    expect(cards[0]).toHaveTextContent("资讯摘录");
    expect(cards[0]).toHaveTextContent("12 月 26 日 17:42");
    expect(cards[1]).toHaveTextContent(other.story.title);
    expect(cards[2]).toHaveTextContent(long);
    expect(cards[2]).toHaveTextContent("原文未提供");
    expect(cards[2]).toHaveTextContent("日报 · 12 月 25 日");
    expect(cards[2]).not.toHaveTextContent("00:00");
    expect(screen.getByText("昨天")).toBeVisible();
    expect(screen.getByText("今日已更新至最新")).toBeVisible();
    tap(long);
    expect(screen.getByText("原文未提供")).toBeVisible();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("keeps a missing question and its real source distinct from a summary or an inferred answer", () => {
    mount(reading(page([summary, question])));
    expect(button(summary.story.excerpt)).toBeVisible();
    expect(screen.getByText("已确认摘要")).toBeVisible();
    expect(screen.getByText("缺少回答")).toBeVisible();
    tap("查看出处 · 已确认摘要");
    expect(screen.getByRole("dialog")).toHaveTextContent("出处未提供");
    expect(screen.getByRole("dialog")).toHaveTextContent("时间为确认时间");
    expect(screen.getByRole("dialog")).not.toHaveTextContent("Orca");
    tap("返回阅读");
    search("ＯＲＣＡ 资料记录");
    expect(screen.getAllByRole("article")).toHaveLength(1);
    tap(question.story.title);
    expect(screen.getByText("原回答待补充")).toBeVisible();
    expect(screen.getByRole("heading", { name: "问题摘录" })).toBeVisible();
    expect(screen.getByText(question.story.excerpt)).toBeVisible();
    fireEvent.click(toolbar("出处"));
    expect(screen.getByRole("dialog")).toHaveTextContent("Orca");
    expect(screen.getByRole("dialog")).toHaveTextContent(
      "本机记录 · 12 月 25 日 09:34",
    );
  });

  it("builds its outline from supplied text only and jumps within the current article", async () => {
    const expanded = news("公开查询示例", "仅有公开表格。");
    if (!("kind" in expanded.story)) throw Error("invalid fixture");
    expanded.story.method = "核查列名和脚注。";
    expanded.story.step = "再对照原始页码。";
    expanded.story.url = "https://example.org/table";
    mount(reading(page([expanded, summary])));
    tap(expanded.story.title);
    const link = screen.getByRole("link", { name: "查看原文" });
    expect(link).toHaveAttribute("referrerpolicy", "no-referrer");
    expect(link).toHaveAttribute("rel", "noreferrer noopener");
    const heading = screen.getByRole("heading", { name: "方法" });
    heading.scrollIntoView = vi.fn();
    tap("文章目录");
    const outline = within(
      screen.getByRole("navigation", { name: "文章段落" }),
    );
    expect(outline.getAllByRole("button")).toHaveLength(4);
    fireEvent.click(outline.getByRole("button", { name: "方法" }));
    await waitFor(() => expect(heading).toHaveFocus());
    expect(heading.scrollIntoView).toHaveBeenCalledWith({ block: "start" });
    fireEvent.click(toolbar("下一篇"));
    expect(screen.getAllByText(summary.story.excerpt)).toHaveLength(1);
    expect(screen.getByRole("heading", { name: "研究摘要" })).toBeVisible();
    expect(screen.queryByRole("link")).toBeNull();
    tap("文章目录");
    expect(screen.queryByRole("button", { name: "方法" })).toBeNull();
    expect(screen.queryByRole("button", { name: "步骤" })).toBeNull();
  });
  it("does not present a category as a real source or expose an invalid link", () => {
    const missing = news("未署名的虚构记录", "<img src=x> 保持原样", "");
    if (!("kind" in missing.story)) throw Error("invalid fixture");
    missing.story.url = "not a link";
    mount(reading(page([missing])));
    expect(screen.getByText(missing.story.excerpt)).toBeVisible();
    expect(document.querySelector("img")).toBeNull();
    tap("查看出处 · 出处未提供");
    expect(screen.getByRole("dialog")).toHaveTextContent(
      "手机未收到可打开的原文链接",
    );
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByRole("dialog")).not.toHaveTextContent("官方发布");
  });

  it("restores the original focus, scroll and search after reading filtered neighbors", async () => {
    mount(reading(page([brief, summary, other, question])));
    tap("AI 动态");
    search("每日 资讯");
    vi.stubGlobal("scrollY", 415);
    tap(title);
    expect(toolbar("首篇")).toBeDisabled();
    fireEvent.click(toolbar("下一篇"));
    expect(toolbar("末篇")).toBeDisabled();
    expect(
      screen.getByRole("heading", { name: other.story.title }),
    ).toBeVisible();
    history.back();
    await waitFor(() =>
      expect(screen.getByRole("searchbox")).toHaveValue("每日 资讯"),
    );
    expect(button("AI 动态")).toHaveAttribute("aria-pressed", "true");
    expect(button(title)).toHaveFocus();
    expect(window.scrollY).toBe(415);
    expect(location.hash).toBe("#feed");
  });

  it("keeps local lookup on the authorized feed and clears an article before showing matches", async () => {
    mount(reading(page([brief, other, summary])));
    tap("研究问答");
    tap(summary.story.excerpt);
    tap("语音助手");
    const sheet = within(screen.getByRole("dialog"));
    expect(sheet.getByText(/不会录音/)).toBeVisible();
    fireEvent.change(sheet.getByRole("searchbox"), {
      target: { value: "中央索引" },
    });
    fireEvent.click(sheet.getByRole("button", { name: "在已加载内容中查找" }));
    await waitFor(() =>
      expect(screen.getByRole("searchbox")).toHaveValue("中央索引"),
    );
    expect(button("全部")).toHaveAttribute("aria-pressed", "true");
    expect(button(title)).toBeVisible();
    expect(screen.queryByText(summary.story.excerpt)).toBeNull();
    expect(location.hash).toBe("#feed");
    expect(window.scrollY).toBe(0);
  });
});

describe("手机分页、替换与排版", () => {
  it("stops at one older page per tap, explains filtered gaps, then follows the next available title", async () => {
    const a = page([brief], 1),
      b = page([question], 2),
      c = page([other]);
    const mock = mount(reading(a));
    mock.more
      .mockImplementationOnce(async () => mock.publish(reading(a, b)))
      .mockImplementationOnce(async () => mock.publish(reading(a, b, c)));
    tap("AI 动态");
    tap(title);
    await act(async () => {
      fireEvent.click(toolbar("下一篇"));
    });
    expect(mock.more).toHaveBeenCalledOnce();
    expect(screen.getByRole("status")).toHaveTextContent("没有匹配");
    expect(screen.queryByText(question.story.excerpt)).toBeNull();
    await act(async () => {
      fireEvent.click(toolbar("下一篇"));
    });
    expect(mock.more).toHaveBeenCalledTimes(2);
    expect(toolbar("末篇")).toBeDisabled();
    expect(
      screen.getByRole("heading", { name: other.story.title }),
    ).toBeVisible();
  });

  it("does not let an earlier next request advance a reopened article", async () => {
    const a = page([brief, other], 2),
      b = page([question]);
    const mock = mount(reading(a));
    const deferred = Promise.withResolvers<void>();
    mock.more.mockImplementationOnce(async () => {
      await deferred.promise;
      mock.publish(reading(a, b));
    });
    tap(other.story.title);
    fireEvent.click(toolbar("下一篇"));
    fireEvent.click(toolbar("上一篇"));
    fireEvent.click(toolbar("下一篇"));
    await act(async () => {
      deferred.resolve();
    });
    expect(
      screen.getByRole("heading", { name: other.story.title }),
    ).toBeVisible();
    fireEvent.click(toolbar("下一篇"));
    expect(
      screen.getByRole("heading", { name: question.story.title }),
    ).toBeVisible();
  });

  it("does not preview unrelated material from an empty search or keep an old sample after replacement", () => {
    const mock = mount(reading(page([other, brief])));
    search("不存在的样本");
    tap("阅读设置");
    expect(screen.getByRole("dialog")).not.toHaveTextContent(
      other.story.excerpt,
    );
    tap("暖纸");
    tap("增大字号");
    tap("舒展");
    tap("黑体");
    tap("完成");
    tap("夜间模式");
    expect(copy()).toHaveAttribute("data-paper", "dark");
    tap("夜间模式");
    expect(copy()).toHaveAttribute("data-paper", "warm");
    expect(copy()).toHaveAttribute("data-size", "19");
    expect(copy()).toHaveAttribute("data-leading", "open");
    expect(copy()).toHaveAttribute("data-font", "sans");
    tap("关闭搜索");
    tap(other.story.title);
    tap("阅读设置");
    expect(screen.getByRole("dialog")).toHaveTextContent(other.story.excerpt);
    mock.replace(reading(page([brief])));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.body).not.toHaveTextContent(other.story.excerpt);
    expect(button(title)).not.toHaveFocus();
    expect(location.hash).toBe("#feed");
  });

  it("removes a source sheet and unsafe stale labels after replacement, refusal or disconnection", () => {
    const mock = mount(reading(page([other])));
    expect(document.body).not.toHaveTextContent("Grok Bot");
    tap("查看出处 · 每日资讯");
    expect(screen.getByRole("dialog")).toHaveTextContent("每日资讯");
    mock.replace(reading(page([])));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.body).not.toHaveTextContent(other.story.title);
    expect(screen.getByText("暂无可阅读的内容")).toBeVisible();
    mock.replace({ ...reading(page([brief])), supportsProjects: false });
    expect(screen.queryByRole("button", { name: "项目进度" })).toBeNull();
    mock.replace({
      screen: "expired",
      busy: false,
      page: { view: "feed", query: {} },
    });
    expect(
      screen.getByRole("heading", { name: "配对已失效或被撤销" }),
    ).toBeVisible();
    expect(document.body).not.toHaveTextContent(title);
  });
});

describe("手机只读项目页与返回", () => {
  const project = {
    alias: "虚构项目",
    latest: "验算后保留校准记录。",
    next: "",
    due: "2027-01-01",
    updated: "2026-12-31T23:59",
    stage: "核对中",
    history: [["12 月 31 日", "完成首次验算。"]],
  };
  function progress(items: (typeof project)[]): Snapshot {
    return {
      screen: "reading",
      busy: false,
      page: { view: "projects", query: {} },
      supportsFeed: true,
      supportsProjects: true,
      projects: projectsSchema.parse({
        schema_version: "phone.projects.v1",
        items,
      }),
    };
  }
  it("keeps a due-only date across Shanghai midnight and refreshes its display year", () => {
    vi.useFakeTimers({
      toFake: ["Date"],
      now: new Date("2026-12-31T23:59:55+08:00"),
    });
    try {
      const mock = mount(progress([project]));
      expect(screen.getByText("12 月 31 日 23:59 更新")).toHaveAttribute(
        "datetime",
        project.updated,
      );
      expect(screen.queryByText("下一步")).toBeNull();
      expect(screen.getByText("2027 年 1 月 1 日")).toHaveAttribute(
        "datetime",
        "2027-01-01",
      );
      vi.setSystemTime(new Date("2027-01-01T00:00:12+08:00"));
      mock.replace(progress([project]));
      expect(screen.getByText("1 月 1 日")).toHaveAttribute(
        "datetime",
        "2027-01-01",
      );
      expect(
        screen.getByText("2026 年 12 月 31 日 23:59 更新"),
      ).toHaveAttribute("datetime", project.updated);
      expect(screen.queryByText("下一步")).toBeNull();
      expect(screen.queryByRole("textbox")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });
  it("clears approved history before a refresh, an empty result or an error", () => {
    const mock = mount(progress([{ ...project, due: "", next: "复核样本" }]));
    expect(screen.getByText("未提供")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: /查看历程/ }));
    expect(screen.getByText("完成首次验算。")).toBeVisible();
    mock.replace({ ...progress([]), projects: undefined, busy: true });
    expect(screen.queryByRole("article")).toBeNull();
    expect(screen.getByText("正在读取项目进度…")).toBeVisible();
    mock.replace(progress([]));
    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.getByText("暂无可查看的项目进度")).toBeVisible();
    mock.replace(progress([project]));
    expect(screen.queryByText("完成首次验算。")).toBeNull();
    mock.replace({
      screen: "checking",
      page: { view: "projects", query: {} },
      busy: false,
      fault: "offline",
    });
    expect(document.body).not.toHaveTextContent(project.latest);
    expect(
      screen.getByRole("heading", { name: "暂时连不上电脑" }),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "返回阅读" })).toBeVisible();
  });
  it("restores only search, palette and scroll after returning to a refreshed page", async () => {
    const mock = mount(reading(page([brief, other])));
    tap("AI 动态");
    search("每日资讯");
    tap("夜间模式");
    vi.stubGlobal("scrollY", 220);
    tap("项目进度");
    mock.replace(progress([project]));
    expect(location.hash).toBe("#projects");
    expect(copy()).toHaveAttribute("data-paper", "dark");
    expect(screen.queryByRole("searchbox")).toBeNull();
    tap("返回阅读");
    await waitFor(() => expect(location.hash).toBe("#feed"));
    mock.replace(reading(page([other])));
    expect(screen.getByRole("searchbox")).toHaveValue("每日资讯");
    expect(button("AI 动态")).toHaveAttribute("aria-pressed", "true");
    expect(button(other.story.title)).toBeVisible();
    expect(screen.queryByText(title)).toBeNull();
    expect(window.scrollY).toBe(220);
  });
});

describe("a legacy eligibility marker is not evidence of a publisher", () => {
  it("does not expose the legacy tag in an edition or rewrite the response", () => {
    const input = structuredClone(live);
    expect(input.news[0].source).toBe("Grok Bot 日报");
    mount({
      screen: "reading",
      page: { view: "live", query: {} },
      busy: false,
      data: input,
    });
    expect(document.body).toHaveTextContent(input.news[0].title);
    expect(document.body).toHaveTextContent("每日资讯");
    expect(document.body).not.toHaveTextContent("Grok Bot");
    expect(input).toEqual(live);
  });

  it("keeps the review annotation without guessing a publisher on old devices", () => {
    const input = structuredClone(live);
    input.news[0].source = "Grok Bot 日报 · 本人核对";
    mount({
      screen: "reading",
      page: { view: "live", query: {} },
      busy: false,
      data: input,
    });
    expect(document.body).toHaveTextContent("每日资讯 · 本人核对");
    expect(document.body).not.toHaveTextContent("Grok Bot");
    expect(input.news[0].source).toBe("Grok Bot 日报 · 本人核对");
  });

  it("preserves a named source and searches only the displayed attribution", () => {
    const sample = news("另一项虚构资讯", "正文片段", "虚构周刊");
    mount(reading(page([other, sample])));
    expect(button("查看出处 · 虚构周刊")).toBeVisible();
    expect(button("查看出处 · 每日资讯")).toBeVisible();
    tap("搜索资讯");
    fireEvent.change(screen.getByRole("searchbox"), {
      target: { value: "Grok Bot" },
    });
    expect(screen.queryByText(other.story.title)).toBeNull();
    fireEvent.change(screen.getByRole("searchbox"), {
      target: { value: "每日资讯" },
    });
    expect(button(other.story.title)).toBeVisible();
    expect(screen.queryByText(sample.story.title)).toBeNull();
  });
});

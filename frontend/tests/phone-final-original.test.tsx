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
import type { Companion } from "@/phone/companion";
import type { DeviceKeys } from "@/phone/device";
import { feedSchema, newsSchema } from "@/phone/projection";
import { pageFor } from "@/phone/route";
import { Reader } from "@/phone/session";
import { live } from "./journal-samples";

const title = "虚构文章 · 怎样核对脚注";
const source = "虚构公开日报";
const url = "https://example.org/table?id=12";
const text =
  "  📖 核对版本。第一句只是例子。\r\n\r\n扫描件只保留页码。\n  <img src=x> 正文按原样展示。\u2028核对版本。再查原图。\n";
const original = { state: "available", source, url, text, position: 2 };
const first = {
  section: "tech",
  day: null,
  story: {
    ...live.news[0],
    title,
    excerpt: "本条报道讨论脚注。",
    source,
    url,
    stated_time: false,
  },
  time_info: {
    datetime: null,
    label: "时间未注明",
    basis: "unknown",
    precision: "unknown",
  },
  original,
};
const missing = {
  ...first,
  story: {
    ...first.story,
    title: "暂缺原文",
    excerpt: "只有这一段摘录。",
    url: "",
  },
  original: { state: "missing", source: "", url: "", position: null, text: "" },
};
const ambiguous = {
  ...missing,
  story: { ...missing.story, title: "多条匹配" },
  original: { ...missing.original, state: "ambiguous" },
};
const summary = {
  section: "research",
  day: null,
  time_info: first.time_info,
  story: {
    ...live.items[0],
    category: "report",
    title: "研究摘要",
    excerpt: "只分享此摘要。",
    sources: [],
    revision: null,
  },
};
const page = {
  schema_version: "phone.news.v1",
  today: "2026-12-26",
  items: [first, missing, ambiguous, summary],
  next_page: null,
};
const accepts = (row: unknown) =>
  newsSchema.safeParse({ ...page, items: [row] }).success;
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const tap = (name: string | RegExp) => fireEvent.click(button(name));
const next = () =>
  fireEvent.click(
    within(screen.getByRole("navigation", { name: "文章导航" })).getByRole(
      "button",
      { name: "下一篇" },
    ),
  );
const mountedText = () => screen.queryByRole("region", { name: "资讯原文" });

let mounted: Reader | undefined;
async function mount(companion?: Companion) {
  const device = { id: "isolated" } as DeviceKeys;
  const storage = vi.fn(async () => device);
  const blocked = async () => {
    throw Error("unexpected operation");
  };
  const news = vi.fn(async () => newsSchema.parse(page));
  const api = {
    exchange: blocked,
    status: blocked,
    negotiate: async () => ({ paired: true, capabilities: ["phone.news.v1"] }),
    logout: blocked,
    read: blocked,
    feed: blocked,
    projects: blocked,
    news,
  };
  const reader = new Reader(pageFor("#feed"), api, storage, true);
  mounted = reader;
  await reader.start(null);
  const view = render(<Phone reader={reader} companion={companion} />);
  return { reader, storage, device, news, view };
}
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
  vi.stubGlobal("scrollTo", vi.fn());
  vi.stubGlobal(
    "fetch",
    vi.fn(() => {
      throw Error("unexpected network");
    }),
  );
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
    configurable: true,
    value: vi.fn(),
  });
});
afterEach(() => {
  cleanup();
  mounted?.suspend();
  mounted = undefined;
  expect(fetch).not.toHaveBeenCalled();
});

describe("strict opt-in mobile public text", () => {
  it("accepts only the new schema, preserves one available text and its original metadata", () => {
    expect(newsSchema.parse(page)).toEqual(page);
    expect(
      feedSchema.safeParse({ ...page, schema_version: "phone.feed.v1" })
        .success,
    ).toBe(false);
    expect(
      newsSchema.safeParse({ ...page, schema_version: "phone.feed.v1" })
        .success,
    ).toBe(false);
    expect(
      accepts({
        ...first,
        original: { ...original, text: "📖".repeat(8192), position: null },
      }),
    ).toBe(true);
    expect(
      accepts({ ...first, original: { ...original, text: "📖".repeat(8193) } }),
    ).toBe(false);
  });
  it.each([
    { text: " " },
    { text: "\ud800" },
    { source: "另一来源" },
    { url: "https://example.org/other" },
    { position: 0 },
    { position: 1.5 },
    { id: "opaque" },
    { owner: "private" },
    { origin_path: "not allowed" },
    { state: "ambiguous" },
    { state: "missing", text: "" },
    { state: "unknown" },
  ])("rejects a partial, unverifiable or oversized original %#", (partial) => {
    expect(accepts({ ...first, original: { ...original, ...partial } })).toBe(
      false,
    );
  });
  it.each([
    "file:///x",
    "http://example.org/table",
    "https://127.0.0.1/x",
    "https://example.internal/x",
    "https://example.org:443/x",
    "https://example.org/%2e%2e/x",
    "https://example.org/?extra=anything",
    "https://example.org/%00",
    "https://localhost/x",
  ])("rejects nonpublic or unapproved links %#", (link) => {
    expect(
      accepts({
        ...first,
        story: { ...first.story, url: link },
        original: { ...original, url: link },
      }),
    ).toBe(false);
  });
  it("cannot extend a study, project, corrected or withdrawn slot with public text", () => {
    for (const section of ["research", "product"]) {
      expect(accepts({ ...summary, section, original })).toBe(false);
      expect(accepts({ ...summary, section, original: null })).toBe(false);
    }
    expect(accepts({ ...first, section: "research" })).toBe(false);
    expect(
      accepts({
        ...first,
        time_info: { ...first.time_info, basis: "confirmed" },
      }),
    ).toBe(false);
    for (const state of ["withdrawn", "corrected"]) {
      const row = { ...first, section: null, story: { ...first.story, state } };
      expect(accepts(row)).toBe(false);
      expect(
        newsSchema.parse({ ...page, items: [{ ...row, original: undefined }] })
          .items,
      ).toEqual([]);
    }
    expect(
      accepts({
        ...first,
        story: { ...first.story, library_id: "not approved" },
      }),
    ).toBe(false);
  });
});

describe("one approved original at a time", () => {
  it("preserves the full text and exact line breaks, links genuine paragraphs and an original sentence", async () => {
    await mount();
    expect(mountedText()).toBeNull();
    tap("搜索资讯");
    fireEvent.change(screen.getByRole("searchbox"), {
      target: { value: "再查原图" },
    });
    expect(screen.getAllByRole("article")).toHaveLength(1);
    tap(title);
    expect(mountedText()?.textContent).toBe(text);
    expect(document.querySelector("img")).toBeNull();
    expect(
      screen.getByRole("complementary", { name: "资讯摘录" }),
    ).toHaveTextContent(first.story.excerpt);
    expect(screen.getByRole("link", { name: "原文链接" })).toHaveAttribute(
      "referrerpolicy",
      "no-referrer",
    );
    expect(
      screen.getByRole("region", { name: "原文与出处" }),
    ).toHaveTextContent("虚构公开日报 · 日报第 2 条");
    tap("文章目录");
    expect(
      within(screen.getByRole("navigation", { name: "文章段落" })).getAllByRole(
        "button",
      ),
    ).toHaveLength(6);
    tap(/第 4 段 · 核对版本/);
    await waitFor(() =>
      expect(document.querySelector("#room-part-3")).toHaveFocus(),
    );
    tap("出处");
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "原文与出处" })).toHaveFocus(),
    );
    tap(/回到第 1 段/);
    await waitFor(() => expect(document.querySelector("mark")).toHaveFocus());
    expect(document.querySelector("mark")?.textContent).toBe("📖 核对版本。");
    expect(mountedText()?.textContent).toBe(text);
    expect(location.hash).toBe("#article");
    expect(history.state).toBeNull();
    tap("语音助手");
    expect(screen.getByRole("dialog")).toHaveTextContent("只读查找");
  });
  it("distinguishes missing and ambiguous articles from projected summaries, with no stale text or links", async () => {
    await mount();
    tap(title);
    next();
    expect(mountedText()).toBeNull();
    expect(screen.getByText("原文未提供")).toBeVisible();
    expect(screen.getByText(missing.story.excerpt)).toBeVisible();
    expect(screen.queryByRole("link")).toBeNull();
    next();
    expect(screen.getByText(/有多条原文/)).toBeVisible();
    expect(screen.queryByRole("link")).toBeNull();
    next();
    expect(screen.getByText(summary.story.excerpt)).toBeVisible();
    expect(mountedText()).toBeNull();
    expect(document.body).not.toHaveTextContent("核对版本。");
  });
  it("clears the article and its open outline when authorization is revoked", async () => {
    const { reader, device } = await mount();
    tap(title);
    tap("文章目录");
    act(() => reader.invalidate(device.id));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(mountedText()).toBeNull();
    expect(document.body).not.toHaveTextContent("核对版本。");
  });
});

const quote = "核对版本。";
const start = text.lastIndexOf(quote);
const citation = { start, end: start + quote.length, quote };
const reply = {
  answer: "模拟答复，引用的是最后一段的同一句话。",
  citations: [citation],
};
const question = "模拟的提问内容";
function adapter() {
  return {
    transcribe: vi.fn<Companion["transcribe"]>(async ({ sample }) => ({
      text: sample === 0 ? question : "另一句模拟问题",
    })),
    answer: vi.fn<Companion["answer"]>(async () => reply),
  };
}
const openVoice = () => {
  tap(title);
  tap("语音伴读");
};
const enterQuestion = async () => {
  openVoice();
  await act(async () => {
    tap("试用语音示例");
  });
};
const submit = async () =>
  act(async () => {
    tap("向伴读提问");
  });
const change = (value: string) =>
  fireEvent.change(screen.getByRole("textbox", { name: "提问内容" }), {
    target: { value },
  });
const dialog = () => screen.getByRole("dialog");
describe("explicitly injected, single-story companion", () => {
  beforeEach(() => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw Error("unexpected persistence");
    });
    vi.stubGlobal("indexedDB", {
      open: vi.fn(() => {
        throw Error("unexpected store");
      }),
    });
  });
  afterEach(() => {
    expect(Storage.prototype.setItem).not.toHaveBeenCalled();
    expect(indexedDB.open).not.toHaveBeenCalled();
  });
  it("waits for confirmation, submits only the edit and this public text, then highlights the exact repeated sentence", async () => {
    const companion = adapter();
    const { storage } = await mount(companion);
    await enterQuestion();
    expect(companion.transcribe).toHaveBeenCalledExactlyOnceWith(
      { sample: 0 },
      expect.any(AbortSignal),
    );
    expect(companion.answer).not.toHaveBeenCalled();
    expect(dialog()).toHaveAccessibleName("确认提问");
    expect(dialog()).toHaveTextContent("模拟转写");
    expect(screen.getByRole("textbox")).toHaveValue(question);
    await act(async () => {
      tap("换一句示例");
    });
    expect(screen.getByRole("textbox")).toHaveValue("另一句模拟问题");
    change("   ");
    expect(button("向伴读提问")).toBeDisabled();
    change("   换版后怎么核对？   ");
    expect(companion.answer).not.toHaveBeenCalled();
    await submit();
    expect(companion.answer).toHaveBeenCalledExactlyOnceWith(
      { intent: "ask", question: "换版后怎么核对？", text },
      expect.any(AbortSignal),
    );
    expect(dialog()).toHaveAccessibleName("拾知伴读");
    expect(dialog()).toHaveTextContent("模拟回答");
    expect(dialog()).toHaveTextContent(reply.answer);
    tap(/回到第 4 段/);
    await waitFor(() =>
      expect(document.querySelector("#room-part-3 mark")).toHaveFocus(),
    );
    expect(document.querySelector("mark")?.textContent).toBe(quote);
    expect(document.querySelector("#room-part-0 mark")).toBeNull();
    expect(mountedText()?.textContent).toBe(text);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(storage.mock.calls.every((args) => !args.length)).toBe(true);
    expect(location.hash).toBe("#article");
    expect(history.state).toBeNull();
  });
  it("lets a reader start over, dismiss or ask a typed follow-up with no previous transcript", async () => {
    const companion = adapter();
    await mount(companion);
    await enterQuestion();
    tap("重新说");
    expect(screen.queryByRole("textbox")).toBeNull();
    tap("取消");
    expect(companion.answer).not.toHaveBeenCalled();
    tap("语音伴读");
    tap("输入问题");
    expect(screen.getByRole("textbox")).toHaveValue("");
    change("来自哪一段？");
    await submit();
    tap("继续追问");
    expect(screen.getByRole("textbox")).toHaveValue("");
    expect(dialog()).not.toHaveTextContent(reply.answer);
    tap("关闭");
    expect(companion.answer).toHaveBeenCalledOnce();
  });
  it("summarizes only on an explicit tap and leaves missing articles and summaries on local lookup", async () => {
    const companion = adapter();
    await mount(companion);
    openVoice();
    expect(dialog()).toHaveTextContent("不调用麦克风");
    expect(companion.answer).not.toHaveBeenCalled();
    await act(async () => {
      tap("总结本文");
    });
    expect(companion.answer).toHaveBeenCalledExactlyOnceWith(
      { intent: "summary", question: "", text },
      expect.any(AbortSignal),
    );
    expect(companion.transcribe).not.toHaveBeenCalled();
    tap("回到阅读");
    for (let i = 0; i < 3; i++) {
      next();
      expect(screen.queryByRole("button", { name: "语音伴读" })).toBeNull();
      tap("语音助手");
      expect(dialog()).toHaveTextContent("只读查找");
      tap("取消");
    }
    expect(companion.answer).toHaveBeenCalledOnce();
  });
  it.each([
    { start: -1 },
    { start: 1.5 },
    { start: text.length, end: text.length + quote.length },
    { end: start },
    { end: start + quote.length - 1 },
    { quote: "别篇内容。" },
    { start: 2, end: 3, quote: text.slice(2, 3) },
    { start: 0, end: text.length, quote: text },
    { private_id: "extra property" },
  ])(
    "refuses all of an answer with any out-of-bounds, split, cross-paragraph or forged quote %#",
    async (bad) => {
      const companion = adapter();
      companion.answer.mockResolvedValueOnce({
        ...reply,
        citations: [citation, { ...citation, ...bad }],
      });
      await mount(companion);
      await enterQuestion();
      await submit();
      expect(screen.getByRole("alert")).toHaveTextContent("未能核对");
      expect(dialog()).not.toHaveTextContent(reply.answer);
      expect(
        within(dialog()).queryByRole("button", { name: /回到第/ }),
      ).toBeNull();
      expect(document.querySelector("mark")).toBeNull();
    },
  );
  it.each([
    {},
    { text: " " },
    { text: "长".repeat(301) },
    { text: "看似正常", extra: true },
  ])(
    "rejects a malformed transcript before any question is submitted %#",
    async (invalid) => {
      const companion = adapter();
      companion.transcribe.mockResolvedValueOnce(invalid);
      await mount(companion);
      await enterQuestion();
      expect(screen.getByRole("alert")).toHaveTextContent("未取得有效");
      expect(screen.queryByRole("textbox")).toBeNull();
      expect(companion.answer).not.toHaveBeenCalled();
    },
  );
  it("declines a question about another text and does not fabricate an answer or quote", async () => {
    const companion = adapter();
    companion.answer.mockResolvedValueOnce({ state: "unsupported" });
    await mount(companion);
    await enterQuestion();
    await submit();
    expect(dialog()).toHaveTextContent("没有足够的原文");
    expect(
      within(dialog()).queryByRole("button", { name: /回到第/ }),
    ).toBeNull();
  });
  it.each([
    "article",
    "hide",
    "suspend",
    "offline",
    "revoke",
    "refresh",
  ] as const)(
    "drops an open conversation and ignores a delayed reply on %s",
    async (event) => {
      const companion = adapter();
      const hold = Promise.withResolvers<unknown>();
      companion.answer.mockReturnValueOnce(hold.promise);
      const { reader, device, news } = await mount(companion);
      await enterQuestion();
      tap("向伴读提问");
      const signal = companion.answer.mock.calls[0][1];
      expect(signal.aborted).toBe(false);
      if (event === "article") next();
      else if (event === "refresh") {
        news.mockResolvedValueOnce(newsSchema.parse({ ...page, items: [] }));
        await act(async () => {
          await reader.refresh();
        });
      } else if (event === "revoke") act(() => reader.invalidate(device.id));
      else act(() => reader[event]());
      expect(signal.aborted).toBe(true);
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(mountedText()).toBeNull();
      await act(async () => {
        hold.resolve(reply);
      });
      expect(document.body).not.toHaveTextContent(reply.answer);
      expect(document.body).not.toHaveTextContent(question);
      expect(document.body).not.toHaveTextContent(quote);
      expect(document.querySelector("mark")).toBeNull();
      expect(history.state).toBeNull();
    },
  );
  it("discards a delayed transcript after dismissal, without filling a reopened prompt", async () => {
    const companion = adapter();
    const hold = Promise.withResolvers<unknown>();
    companion.transcribe.mockReturnValueOnce(hold.promise);
    await mount(companion);
    openVoice();
    tap("试用语音示例");
    tap("关闭");
    expect(companion.transcribe.mock.calls[0][1].aborted).toBe(true);
    tap("语音伴读");
    tap("输入问题");
    change("另一条人工输入");
    await act(async () => {
      hold.resolve({ text: question });
    });
    expect(screen.getByRole("textbox")).toHaveValue("另一条人工输入");
    expect(companion.answer).not.toHaveBeenCalled();
  });
  it("forgets an already rendered reply when the article is reverified after returning to the page", async () => {
    const companion = adapter();
    const { reader } = await mount(companion);
    await enterQuestion();
    await submit();
    expect(dialog()).toHaveTextContent(reply.answer);
    act(() => reader.hide());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.body).not.toHaveTextContent(quote);
    await act(async () => {
      await reader.resume();
    });
    expect(screen.queryByRole("dialog")).toBeNull();
    openVoice();
    expect(dialog()).not.toHaveTextContent(reply.answer);
    expect(dialog()).not.toHaveTextContent(question);
  });
  it("blocks a missing citation, malformed output or a raw adapter error", async () => {
    const companion = adapter();
    companion.answer
      .mockResolvedValueOnce({ ...reply, citations: [] })
      .mockResolvedValueOnce({ ...reply, extra: "not a field" })
      .mockRejectedValueOnce(Error("raw service details"));
    await mount(companion);
    await enterQuestion();
    for (let i = 0; i < 3; i++) {
      await submit();
      expect(screen.getByRole("alert")).toHaveTextContent("未能核对");
      expect(dialog()).not.toHaveTextContent("raw service details");
      expect(dialog()).not.toHaveTextContent(reply.answer);
    }
    expect(companion.answer).toHaveBeenCalledTimes(3);
  });
  it("times out once without resubmitting, then ignores an old answer after a manual retry", async () => {
    vi.useFakeTimers();
    try {
      const companion = adapter();
      const hold = Promise.withResolvers<unknown>();
      companion.answer.mockReturnValueOnce(hold.promise);
      await mount(companion);
      await enterQuestion();
      tap("向伴读提问");
      expect(button("向伴读提问")).toBeDisabled();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(10000);
      });
      expect(screen.getByRole("alert")).toHaveTextContent("响应超时");
      expect(companion.answer.mock.calls[0][1].aborted).toBe(true);
      expect(companion.answer).toHaveBeenCalledOnce();
      await submit();
      expect(dialog()).toHaveTextContent(reply.answer);
      await act(async () => {
        hold.resolve({ ...reply, answer: "应丢弃的旧答复" });
      });
      expect(dialog()).not.toHaveTextContent("应丢弃的旧答复");
      expect(dialog()).toHaveTextContent(reply.answer);
    } finally {
      vi.useRealTimers();
    }
  });
});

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
import type { DeviceKeys } from "@/phone/device";
import { Phone } from "@/phone/phone";
import { feedSchema, newsSchema } from "@/phone/projection";
import { pageFor } from "@/phone/route";
import { Reader } from "@/phone/session";
import { live } from "./journal-samples";

const title = "归档版本与表格脚注";
const duplicate = "请核对版本。";
const body =
  "📖 " +
  duplicate +
  "  " +
  duplicate +
  "\r\n\r\n  原文另有ＡＢＣ页码。\n扫描件仍需回到原图核对。";
const nextTitle = "索引更新";
const secondBody = "另一篇文章没有脚注。";
const source = "虚构日报";
const method = "后台工作指令";
const step = "未公开的工作步骤";
function item(name: string, text: string) {
  const story = {
    ...live.news[0],
    title: name,
    excerpt: "简短摘录",
    source,
    method,
    step,
    url: "",
    stated_time: false,
  };
  return {
    section: "tech",
    day: null,
    story,
    time_info: {
      basis: "unknown",
      label: "时间未注明",
      precision: "unknown",
      datetime: null,
    },
    original: {
      state: text ? "available" : "missing",
      text,
      source,
      url: "",
      position: text ? 1 : null,
    },
  };
}
const missingTitle = "缺少完整原文";
function news(text = body) {
  return newsSchema.parse({
    schema_version: "phone.news.v1",
    today: "2026-12-27",
    items: [
      item(title, text),
      item(nextTitle, secondBody),
      item(missingTitle, ""),
    ],
    next_page: null,
  });
}
const { day, story, section, time_info } = item(title, body);
const oldPage = feedSchema.parse({
  schema_version: "phone.feed.v1",
  today: "2026-12-27",
  next_page: null,
  items: [{ day, story, section, time_info }],
});
const tap = (label: string) =>
  fireEvent.click(screen.getByRole("button", { name: label }));
const cards = () => screen.getAllByRole("article");
const copies = () =>
  Array.from(
    document.querySelectorAll(".stream-original"),
    (p) => p.textContent,
  );
const open = () => {
  tap(title);
  tap("原句摘读");
};
const next = () =>
  fireEvent.click(
    within(screen.getByRole("navigation", { name: "文章导航" })).getByRole(
      "button",
      { name: "下一篇" },
    ),
  );
let active: Reader | undefined;
async function mount(initial = body) {
  let current = { id: "isolated" } as DeviceKeys;
  const read = vi.fn(async () => news(initial));
  const blocked = async () => {
    throw Error("unexpected operation");
  };
  const negotiate = vi.fn(async () => ({
    paired: true,
    capabilities: ["phone.feed.v1", "phone.news.v1"],
  }));
  const storage = vi.fn(async () => current);
  const api = {
    exchange: blocked,
    read: blocked,
    logout: blocked,
    status: blocked,
    feed: async () => oldPage,
    news: read,
    negotiate,
  };
  const reader = new Reader(pageFor("#feed"), api, storage, true);
  active = reader;
  await reader.start(null);
  render(<Phone reader={reader} />);
  return {
    reader,
    read,
    negotiate,
    storage,
    replace: () => {
      current = { id: "replacement" } as DeviceKeys;
    },
  };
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
  vi.stubGlobal(
    "fetch",
    vi.fn(() => {
      throw Error("unexpected network");
    }),
  );
  vi.stubGlobal("scrollTo", vi.fn());
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw Error("unexpected write");
  });
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
    configurable: true,
    value: vi.fn(),
  });
});
afterEach(() => {
  cleanup();
  active?.suspend();
  active = undefined;
  expect(fetch).not.toHaveBeenCalled();
  expect(Storage.prototype.setItem).not.toHaveBeenCalled();
});

describe("the approved originals in today's reading", () => {
  it("shows every complete item on first load, preserves all 8192 code points, and folds only one card", async () => {
    const long = "📖".repeat(8190) + "末行";
    const { read } = await mount(long);
    expect(copies()).toEqual([long, secondBody]);
    expect(cards()[0]).not.toHaveTextContent("简短摘录");
    expect(cards()[2]).toHaveTextContent("简短摘录");
    expect(
      within(cards()[2]).queryByRole("button", { name: /全文/ }),
    ).toBeNull();
    const toggle = within(cards()[0]).getByRole("button", { name: "收起全文" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(toggle);
    expect(copies()).toEqual([secondBody]);
    expect(toggle).toHaveAccessibleName("展开全文");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(cards()[0]).toHaveTextContent("摘录");
    expect(cards()[0]).not.toHaveTextContent("末行");
    fireEvent.click(toggle);
    expect(copies()).toEqual([long, secondBody]);
    expect(read).toHaveBeenCalledOnce();
    expect(location.hash).toBe("#feed");
  });

  it("searches exact originals even when folded, jumps to the matching paragraph, and never indexes job fields", async () => {
    const { read } = await mount();
    fireEvent.click(
      within(cards()[0]).getByRole("button", { name: "收起全文" }),
    );
    tap("搜索资讯");
    const search = screen.getByRole("searchbox");
    fireEvent.change(search, { target: { value: "abc 页码" } });
    expect(cards()).toHaveLength(1);
    tap("定位第 2 段");
    expect(document.querySelector("#room-part-1")).toHaveFocus();
    expect(document.querySelector("#room-part-1")).toHaveTextContent(
      "另有ＡＢＣ页码",
    );
    expect(location.hash).toBe("#article");
    history.back();
    await waitFor(() =>
      expect(screen.getByRole("searchbox")).toHaveValue("abc 页码"),
    );
    expect(screen.getByRole("button", { name: "展开全文" })).toBeVisible();
    for (const value of [method, step]) {
      fireEvent.change(screen.getByRole("searchbox"), { target: { value } });
      expect(screen.queryByRole("article")).toBeNull();
    }
    tap("关闭搜索");
    tap(missingTitle);
    expect(document.body).not.toHaveTextContent(method);
    expect(document.body).not.toHaveTextContent(step);
    expect(screen.getByText("原文未提供")).toBeVisible();
    expect(screen.queryByRole("button", { name: "原句摘读" })).toBeNull();
    expect(read).toHaveBeenCalledOnce();
  });

  it("does not reuse the folded state for a replacement at the same position", async () => {
    const { reader, read } = await mount();
    fireEvent.click(
      within(cards()[0]).getByRole("button", { name: "收起全文" }),
    );
    read.mockResolvedValueOnce(news("重新核准的另一条原文。"));
    await act(async () => {
      await reader.refresh();
    });
    expect(copies()).toEqual(["重新核准的另一条原文。", secondBody]);
    expect(document.body).not.toHaveTextContent(duplicate);
  });
});

describe("read-only sentence location, scoped to a single article", () => {
  it("does not accept personal notes as a source of sentences", () => {
    const current = news();
    const first = current.items[0];
    for (const row of [
      { ...first, notes: [] },
      { ...first, original: { ...first.original, note: "个人想法" } },
      { ...first, story: { ...first.story, saved_quote: "来自电脑的摘记" } },
    ]) {
      expect(newsSchema.safeParse({ ...current, items: [row] }).success).toBe(
        false,
      );
    }
  });

  it("jumps to the second identical sentence at its true position without opening an editor", async () => {
    const { read, storage } = await mount();
    open();
    const sheet = screen.getByRole("dialog", { name: "原句摘读" });
    expect(sheet).toHaveTextContent("只来自当前文章");
    expect(sheet).not.toHaveTextContent(secondBody);
    expect(within(sheet).queryByRole("textbox")).toBeNull();
    expect(
      within(sheet).queryByRole("button", { name: /保存|编辑/ }),
    ).toBeNull();
    const matches = within(sheet).getAllByRole("button", {
      name: /请核对版本/,
    });
    expect(matches).toHaveLength(2);
    fireEvent.click(matches[1]);
    await waitFor(() => expect(document.querySelector("mark")).toHaveFocus());
    const mark = document.querySelector("mark")!;
    expect(mark.textContent).toBe(duplicate);
    expect(mark.previousSibling?.textContent).toBe("📖 " + duplicate + "  ");
    expect(document.querySelector(".room-full-text")?.textContent).toBe(body);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(read).toHaveBeenCalledOnce();
    expect(storage.mock.calls.every((args) => !args.length)).toBe(true);
    expect(history.state).toBeNull();
    expect(location.hash).toBe("#article");
    next();
    expect(document.querySelector("mark")).toBeNull();
    tap("原句摘读");
    expect(screen.getByRole("dialog")).toHaveTextContent(secondBody);
    expect(screen.getByRole("dialog")).not.toHaveTextContent(duplicate);
  });

  it.each([
    "hide",
    "offline",
    "revoke",
    "change",
    "replace",
    "downgrade",
  ] as const)(
    "drops an open sentence view when its read ends on %s",
    async (event) => {
      const { reader, replace, negotiate } = await mount();
      open();
      if (event === "revoke") act(() => reader.invalidate("isolated"));
      else if (event === "change") next();
      else if (event === "replace" || event === "downgrade") {
        if (event === "replace") replace();
        else
          negotiate.mockResolvedValueOnce({
            paired: true,
            capabilities: ["phone.feed.v1"],
          });
        await act(async () => {
          await reader.refresh();
        });
      } else act(() => reader[event]());
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(document.querySelector("mark")).toBeNull();
      const shown = document.querySelector(".room-full-text");
      if (event === "change") expect(shown?.textContent).toBe(secondBody);
      else expect(shown).toBeNull();
      expect(document.body).not.toHaveTextContent(duplicate);
      expect(document.body).not.toHaveTextContent("原文另有ＡＢＣ页码");
      expect(document.querySelector(".stream-original")).toBeNull();
      if (event === "downgrade") {
        tap(title);
        expect(screen.queryByRole("button", { name: "原句摘读" })).toBeNull();
        expect(screen.getByRole("button", { name: "语音助手" })).toBeVisible();
        expect(screen.getByText(method)).toBeVisible();
      }
    },
  );
});

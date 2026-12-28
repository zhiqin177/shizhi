import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { ArticleReader } from "@/components/desktop-reader/article";
import {
  defaults,
  loadAppearance,
  saveAppearance,
} from "@/components/desktop-reader/appearance";
import { adjacent } from "@/components/desktop-reader/sequence";
import { chapterAt } from "@/components/desktop-reader/position";
import {
  CataloguePreview,
  sequencePage,
  windowFor,
} from "@/components/desktop-reader/catalogue";
import { EntryInfo, ArticleInfo } from "@/components/reading";
import { ReportMarkdown } from "@/components/report-markdown";
import { WorkspaceContext } from "@/components/use-work";
import { client, ReadError } from "@/lib/client";
import * as library from "@/lib/library";
import type { Page } from "@/lib/operations";
import { card } from "./samples";

const filters = {
  ...library.clearFilters,
  q: "夏日",
  category: "report" as const,
  favorite: true,
};
const page: Page = {
  items: Array.from({ length: 14 }, (_, i) => ({
    ...card,
    id: (12 + i).toString(16).padStart(32, "0"),
    title: "夏日 " + (i + 12),
    version: 1,
    tags: [],
    favorite: true,
    group_id: null,
    related: [],
    published_at: card.created_at,
    sources: [],
  })),
  offset: 11,
  total: 26,
  available_tags: [],
};
const place = { id: page.items[1].id, offset: 12 };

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
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("文章目录", () => {
  it("keeps repeated, formatted and code-like headings distinct and updates after raw toggles", async () => {
    const markdown = [
      "## **夏日**",
      "第一段",
      "~~~txt\n## 代码示例\n~~~",
      "### 夏日",
      "另一段",
      "## [出处](https://fixture.example/)",
      "最后一段",
    ].join("\n\n");
    const { container } = render(
      <div className="modal-body">
        <ArticleReader sources={<p>原始记录</p>}>
          <ReportMarkdown text={markdown} term="夏日" />
        </ArticleReader>
      </div>,
    );
    const toc = within(screen.getByRole("navigation", { name: "文章目录" }));
    const entries = await toc.findAllByRole("button", { name: "夏日" });
    expect(entries).toHaveLength(2);
    expect(toc.queryByText("代码示例")).toBeNull();
    expect(toc.getByRole("button", { name: "出处" })).toBeVisible();
    fireEvent.click(entries[1]);
    expect(container.querySelectorAll(".report-title")[1]).toHaveFocus();
    expect(location.hash).toBe("");
    fireEvent.click(toc.getByRole("button", { name: "原文与出处" }));
    expect(screen.getByText("原始记录").parentElement).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "查看原始文本" }));
    await toc.findByRole("button", { name: "正文" });
    expect(toc.queryByText("夏日")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "返回排版" }));
    expect(await toc.findAllByRole("button", { name: "夏日" })).toHaveLength(2);
  });
  it("tracks a long outline in logarithmic time without mistaking the sidebar for the last section", () => {
    const measure = vi.fn();
    const headings = Array.from({ length: 4097 }, (_, i) => {
      const node = document.createElement("h4");
      node.getBoundingClientRect = () => {
        measure();
        return new DOMRect(0, i < 4096 ? i * 30 : 0, 300, 30);
      };
      return { node, title: "章节" + i, nested: false };
    });
    expect(chapterAt(headings, 37005, true)).toBe(1233);
    expect(measure.mock.calls.length).toBeLessThanOrEqual(13);
    expect(chapterAt(headings, -30, true)).toBe(0);
    expect(chapterAt(headings, 150000, true)).toBe(4095);
  });

  it("does not turn an unavailable answer into text or chapters", async () => {
    vi.spyOn(client, "detail").mockResolvedValue({
      ...card,
      missing: "unavailable",
      body: "不能展示的原文",
    });
    render(<EntryInfo id={card.id} authLost={vi.fn()} />);
    expect(await screen.findByText(/仅问题/)).toBeVisible();
    expect(screen.queryByText("不能展示的原文")).toBeNull();
    expect(screen.queryByText(card.excerpt)).toBeNull();
  });

  it.each(["withdrawn", "corrected"] as const)(
    "never exposes stale news (%s)",
    (state) => {
      render(
        <ArticleInfo
          item={{
            state,
            kind: "practice",
            topic: "方法",
            title: "旧标题",
            excerpt: "旧摘录",
            method: "材料",
            source: "旧出处",
            step: "旧步骤",
            published_at: null,
            late: false,
            stated_date: false,
          }}
        />,
      );
      expect(screen.queryByText(/旧标题|旧摘录|旧出处|旧步骤/)).toBeNull();
    },
  );
});

describe("阅读设置", () => {
  it.each([
    "invalid",
    "null",
    '{"size":18}',
    JSON.stringify({ ...defaults, size: 17.5 }),
    JSON.stringify({ ...defaults, size: 24 }),
    JSON.stringify({ ...defaults, line: 100 }),
    JSON.stringify({ ...defaults, paper: "purple" }),
    JSON.stringify({ ...defaults, body: "ignored" }),
  ])("ignores invalid or unexpected local preferences (%#)", (value) => {
    vi.spyOn(Storage.prototype, "getItem").mockReturnValue(value);
    expect(loadAppearance()).toEqual(defaults);
  });
  it("keeps the rendered view usable when storage is blocked", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(loadAppearance()).toEqual(defaults);
    expect(saveAppearance(defaults)).toBe(false);
    const { container } = render(<ArticleReader>临时正文</ArticleReader>);
    fireEvent.click(screen.getAllByRole("button", { name: "阅读设置" })[0]);
    fireEvent.click(screen.getByRole("button", { name: "暖纸" }));
    expect(screen.getByText(/浏览器未能保存/)).toBeVisible();
    expect(container.querySelector('[data-paper="warm"]')).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "完成" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  it("keeps the article behind a preview in step only after a successful save", () => {
    const { container } = render(
      <>
        <ArticleReader inline>先前的正文</ArticleReader>
        <ArticleReader>预览的正文</ArticleReader>
      </>,
    );
    const first = container.querySelector('[data-inline="true"]');
    const second = container.querySelector('[data-inline="false"]');
    fireEvent.click(screen.getAllByRole("button", { name: "阅读设置" })[3]);
    fireEvent.click(screen.getByRole("button", { name: "暖纸" }));
    expect(first).toHaveAttribute("data-paper", "warm");
    expect(second).toHaveAttribute("data-paper", "warm");
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });
    fireEvent.click(screen.getByRole("button", { name: "深色" }));
    expect(second).toHaveAttribute("data-paper", "dark");
    expect(first).toHaveAttribute("data-paper", "warm");
    expect(loadAppearance().paper).toBe("warm");
  });
  it("resets just size on 标准 and resets every property on 恢复默认", () => {
    const { container } = render(<ArticleReader>测试段落</ArticleReader>);
    fireEvent.click(screen.getAllByRole("button", { name: "阅读设置" })[1]);
    const btn = (name: string) => screen.getByRole("button", { name });
    for (const name of ["黑体", "舒展", "深色", "A ＋ 放大字号"])
      fireEvent.click(btn(name));
    fireEvent.click(
      within(screen.getByRole("group", { name: "字号" })).getByText("标准"),
    );
    expect(loadAppearance()).toEqual({
      font: "sans",
      size: 19,
      paper: "dark",
      line: 40,
    });
    expect(
      container.querySelector(
        '[data-font="sans"][data-line="40"][data-size="19"]',
      ),
    ).toBeVisible();
    fireEvent.click(btn("恢复默认"));
    expect(loadAppearance()).toEqual(defaults);
    expect(localStorage.length).toBe(1);
    expect(localStorage.getItem(localStorage.key(0)!)).not.toContain(
      "测试段落",
    );
  });
});

describe("连续阅读", () => {
  it("never loops, infers a missing item or resolves a neighbour by duplicate title", () => {
    const select = vi.fn(),
      back = vi.fn();
    const titles = ["同名", "同名", "三"];
    expect(adjacent(titles, -1, select, back)).toBeUndefined();
    expect(adjacent(titles, 3, select, back)).toBeUndefined();
    expect(adjacent(titles, 0, select, back)?.previous).toBeUndefined();
    expect(adjacent(titles, 2, select, back)?.next).toBeUndefined();
    adjacent(titles, 0, select, back)?.next?.open();
    expect(select).toHaveBeenCalledWith(1);
    adjacent(titles, 1, select, back)?.previous?.open();
    expect(select).toHaveBeenLastCalledWith(0);
  });
  it("requests only the current page with two edge cards using the same filters", () => {
    const left = windowFor(filters, 0);
    const middle = windowFor(filters, 12);
    expect(left.from).toBe(0);
    expect(left.path).toBe(library.query(filters, 0, 13));
    expect(middle.from).toBe(11);
    expect(middle.path).toBe(library.query(filters, 11, 14));
    expect(sequencePage(page, place, "")?.titles.slice(0, 3)).toEqual([
      "夏日 12",
      "夏日 13",
      "夏日 14",
    ]);
  });
  it("refuses stale, duplicated, out-of-scope or incomplete neighbourhoods", () => {
    expect(sequencePage(page, { ...place, id: card.id }, "")).toBeUndefined();
    expect(
      sequencePage(page, { ...place, id: page.items[0].id }, ""),
    ).toBeUndefined();
    expect(
      sequencePage(page, { ...place, id: page.items[13].id }, ""),
    ).toBeUndefined();
    expect(
      sequencePage(
        { ...page, items: [page.items[1], ...page.items] },
        place,
        "",
      ),
    ).toBeUndefined();
    expect(
      sequencePage({ ...page, items: page.items.slice(0, 2) }, place, ""),
    ).toBeUndefined();
  });
  it("can retry a failed list, and only reads a body after the matching card is known", async () => {
    const list = vi
      .spyOn(library, "getPage")
      .mockRejectedValueOnce(new ReadError("offline"))
      .mockResolvedValue(page);
    const detail = vi
      .spyOn(client, "detail")
      .mockImplementation(async (id) => ({ ...card, id, body: "阅读 " + id }));
    render(
      <CataloguePreview start={place} filters={filters} close={vi.fn()} />,
    );
    const retry = await screen.findByRole("button", { name: "重试" });
    expect(detail).not.toHaveBeenCalled();
    fireEvent.click(retry);
    expect(await screen.findByText("阅读 " + place.id)).toBeVisible();
    expect(list).toHaveBeenCalledTimes(2);
    expect(detail).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: /下一篇.*夏日 14/ }));
    expect(await screen.findByText("阅读 " + page.items[2].id)).toBeVisible();
    expect(screen.queryByText("阅读 " + place.id)).toBeNull();
    expect(detail).toHaveBeenCalledTimes(2);
    expect(list).toHaveBeenCalledTimes(2);
  });
  it("rejects an expired session without displaying neighbouring text", async () => {
    const deny = vi.fn();
    vi.spyOn(library, "getPage").mockRejectedValue(
      new ReadError("login_required", 401),
    );
    const detail = vi.spyOn(client, "detail");
    render(
      <WorkspaceContext.Provider value={{ demo: false, deny }}>
        <CataloguePreview start={place} filters={filters} close={vi.fn()} />
      </WorkspaceContext.Provider>,
    );
    await waitFor(() => expect(deny).toHaveBeenCalledOnce());
    expect(detail).not.toHaveBeenCalled();
    expect(screen.queryByText(/夏日/)).toBeNull();
  });
});

import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  render,
  screen,
  fireEvent,
  within,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeAll, describe, it, expect, vi } from "vitest";
import {
  byScope,
  filterTokens,
  localMatches,
  matchText,
  pageOffset,
  startingFilters,
  uniqueMatches,
} from "@/lib/interaction";
import { clearFilters } from "@/lib/library";
import { blockedBeforeSend } from "@/lib/model";
import { previewTask } from "./ops-samples";
import { project, card, desk } from "./samples";
import { issue } from "./journal-samples";
import { readingPath, readingTrail, pageFor, phoneLink } from "@/phone/route";
import { Find } from "@/components/find";
import { arrive, plan, type Journey } from "@/components/library-journey";
import { Matched, Original } from "@/components/matched";
import { EditionBody } from "@/components/edition";
import { Preview } from "@/components/preview";
import { WorkspaceContext } from "@/components/use-work";
import { ReadError } from "@/lib/client";
import * as library from "@/lib/library";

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
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("subscription preflight", () => {
  const preflight = {
    ...previewTask(),
    state: "fallback" as const,
    error: { code: "unverified" },
  };
  it("distinguishes a refused preflight from an attempted turn", () => {
    expect(blockedBeforeSend(preflight)).toBe(true);
    expect(
      blockedBeforeSend({
        ...preflight,
        usage: { ...preflight.usage, attempted: true },
      }),
    ).toBe(false);
    expect(
      blockedBeforeSend({
        ...preflight,
        error: { code: "timeout" },
      }),
    ).toBe(false);
    expect(blockedBeforeSend({ ...preflight, state: "waiting" })).toBe(false);
    expect(blockedBeforeSend({ ...preflight, provider: "api" })).toBe(false);
  });
});

describe("library navigation", () => {
  const place = {
    id: card.id,
    filters: { ...clearFilters, q: "旧资料", category: "report" as const },
    offset: 12,
    compact: true,
    expanded: false,
    scroll: 822,
  };
  const initial: Journey = { path: "/library", revision: 0 };
  it("passes a keyword only to the intended same-tab list", () => {
    const query = { keyword: "私有关键词" };
    const go = plan({ ...initial, path: "/projects" }, query);
    expect(go.arrival).toBeUndefined();
    expect(arrive(go, "/library").arrival).toEqual(query);
    expect(arrive(arrive(go, "/today"), "/library").arrival).toBeUndefined();
    expect(plan(initial, query)).toMatchObject({ arrival: query, revision: 1 });
  });
  it("restores the exact row, offset, filters and view after the intended details", () => {
    const open = plan(initial, place);
    const detail = arrive(open, "/library/" + place.id);
    expect(detail.arrival).toBeUndefined();
    const back = arrive(detail, "/library");
    expect(back.arrival).toEqual(place);
    expect(back.pending).toBeUndefined();
    expect(arrive(back, "/library")).toBe(back);
    expect(arrive(back, "/projects").arrival).toBeUndefined();
  });
  it.each(["/login", "/sources", "/library/" + "c".repeat(32), "/bookmarks"])(
    "drops the return point on unrelated page %s",
    (path) => {
      const state = arrive(plan(initial, place), path);
      expect(state.pending).toBeUndefined();
      expect(arrive(state, "/library").arrival).toBeUndefined();
    },
  );
});

describe("search and preview", () => {
  it("uses current desk results until the library is available and deduplicates by id", () => {
    const matches = localMatches("220", desk);
    const next = uniqueMatches(matches, [
      card,
      { ...card, id: "d".repeat(32) },
    ]);
    expect(next.filter((r) => "entry" in r)).toHaveLength(2);
    expect(next[0]).toBe(matches[0]);
    expect(localMatches("语音笔记", undefined, [project])[0]).toMatchObject({
      href: "/projects/" + project.id,
    });
  });
  it.each([
    "[abc]",
    "a+b?",
    "(.*)",
    "《春天》",
    "a|b",
    "$&",
    "🙂",
    "^$",
    "\\",
    "{2}",
    "β",
  ])("finds %s literally", (word) => {
    const text = "前" + word + "后";
    expect(matchText(text, word)).toEqual({
      start: "前",
      hit: word,
      end: "后",
    });
  });
  it("keeps original case, skips empty terms and only clips the excerpt", () => {
    expect(matchText("RAG", " rag ")).toEqual({
      start: "",
      hit: "RAG",
      end: "",
    });
    expect(matchText("abc", " ")).toBeNull();
    expect(matchText("abc", "a.c")).toBeNull();
    expect(matchText("甲乙丙丁戊己", "丙", 1)).toEqual({
      start: "…乙",
      hit: "丙",
      end: "丁…",
    });
  });
  it("treats the term as text, including rich-text punctuation", () => {
    const { container } = render(<Matched value={"<b>例子</b>"} term="<b>" />);
    expect(container.querySelector("b")).toBeNull();
    expect(container.querySelector("mark")).toHaveTextContent("<b>");
    expect(container.textContent).toBe("<b>例子</b>");
  });
  it("locates an occurrence deep in a document without loading another body", () => {
    const { container } = render(
      <Original value={"旧记录".repeat(90) + "新数据"} term="新数据" />,
    );
    const mark = container.querySelector("mark")!;
    mark.scrollIntoView = vi.fn();
    fireEvent.click(screen.getByRole("button", { name: /定位正文/ }));
    expect(mark).toHaveFocus();
    expect(mark.scrollIntoView).toHaveBeenCalledOnce();
  });
  it("does not submit intermediate IME text or a blank keyword; closing cancels lookup", async () => {
    vi.useFakeTimers();
    const request = vi
      .spyOn(library, "getPage")
      .mockImplementation(() => new Promise(() => {}));
    const open = vi.fn();
    const result = render(<Find desk={desk} open={open} />);
    const field = screen.getByRole("textbox");
    fireEvent.compositionStart(field);
    fireEvent.change(field, { target: { value: "转写对比" } });
    fireEvent.keyDown(field, { key: "Enter", keyCode: 229 });
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(request).not.toHaveBeenCalled();
    expect(field).not.toHaveAttribute("aria-activedescendant");
    expect(open).not.toHaveBeenCalled();
    fireEvent.compositionEnd(field);
    fireEvent.change(field, { target: { value: "   " } });
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(request).not.toHaveBeenCalled();
    fireEvent.change(field, { target: { value: "核对+" } });
    await act(() => vi.advanceTimersByTimeAsync(240));
    expect(request).toHaveBeenCalledOnce();
    const [path, offset, signal] = request.mock.calls[0];
    expect(decodeURIComponent(path)).toContain("核对+");
    expect(offset).toBe(0);
    result.unmount();
    expect(signal.aborted).toBe(true);
  });
  it("does not show an older response that arrives after the new result", async () => {
    vi.useFakeTimers();
    const complete: ((
      data: Awaited<ReturnType<typeof library.getPage>>,
    ) => void)[] = [];
    const req = vi
      .spyOn(library, "getPage")
      .mockImplementation(
        () => new Promise((resolve) => complete.push(resolve)),
      );
    render(<Find desk={desk} open={vi.fn()} />);
    const field = screen.getByRole("textbox");
    for (const term of ["一月", "三月"]) {
      fireEvent.change(field, { target: { value: term } });
      await act(() => vi.advanceTimersByTimeAsync(250));
      expect(screen.getByRole("status")).toHaveTextContent(/^正在查知识库…$/);
      expect(screen.queryByText(/没有匹配项/)).toBeNull();
    }
    expect(req).toHaveBeenCalledTimes(2);
    expect(req.mock.calls[0][2].aborted).toBe(true);
    const page = { items: [], total: 0, offset: 0, available_tags: [] };
    await act(async () => complete[1](page));
    await act(async () => complete[0]({ ...page, total: 101 }));
    expect(screen.getByRole("status")).toHaveTextContent("知识库没有匹配项");
    expect(screen.queryByText(/101/)).toBeNull();
    expect(location.search).not.toContain("三月");
  });
  it("denies access on an unauthorized lookup instead of treating it as no results", async () => {
    vi.useFakeTimers();
    const deny = vi.fn();
    vi.spyOn(library, "getPage").mockRejectedValue(
      new ReadError("login_required", 401),
    );
    render(
      <WorkspaceContext.Provider value={{ demo: false, deny }}>
        <Find desk={desk} />
      </WorkspaceContext.Provider>,
    );
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "超时" },
    });
    await act(() => vi.advanceTimersByTimeAsync(300));
    expect(deny).toHaveBeenCalledOnce();
  });
  it("clears stale text and aborts a reading when moving to the next entry", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ ...card, body: "仅第一篇可见" }))
      .mockImplementation(() => new Promise(() => {}));
    vi.stubGlobal("fetch", fetcher);
    const ids = [card.id, "6".repeat(32)];
    const props = { ids, select: vi.fn(), back: vi.fn() };
    const view = render(<Preview {...props} id={ids[0]} />);
    await waitFor(() => expect(screen.getByText("仅第一篇可见")).toBeVisible());
    expect(fetcher).toHaveBeenCalledTimes(1);
    view.rerender(<Preview {...props} id={ids[1]} />);
    expect(screen.queryByText("仅第一篇可见")).toBeNull();
    expect(fetcher.mock.calls[1][1].signal.aborted).toBe(false);
    expect(screen.getByRole("button", { name: "下一条资料" })).toBeDisabled();
    view.rerender(<Preview {...props} id={ids[0]} />);
    expect(fetcher.mock.calls[1][1].signal.aborted).toBe(true);
    expect(fetcher).toHaveBeenCalledTimes(3);
    view.unmount();
    expect(fetcher.mock.calls[2][1].signal.aborted).toBe(true);
  });
});

describe("projects and library filters", () => {
  it("uses backend date buckets, including overdue projects and pending beyond the first three", () => {
    const items = [
      project,
      { ...project, pending: 0, bucket: "today" as const },
      { ...project, pending: 0, bucket: "overdue" as const },
      { ...project, pending: 3 },
    ];
    expect(byScope(items, "review")).toEqual([items[0], items[3]]);
    expect(byScope(items, "due")).toEqual([items[1], items[2]]);
    expect(byScope(items, "all")).toBe(items);
  });
  it.each(["0", "-1", "5", "1.1", "1e0", "", "Infinity", " 2"])(
    "rejects invalid page %s",
    (n) => expect(pageOffset(n, 12, 37)).toBeNull(),
  );
  it("supports a partial last page", () =>
    expect(pageOffset("4", 12, 37)).toBe(36));
  it("uses only recognized filters from route parameters", () => {
    expect(
      startingFilters(
        new URLSearchParams(
          "q=private&source=constructor&category=__proto__&favorite=true",
        ),
        "",
      ),
    ).toEqual(clearFilters);
    const criteria = startingFilters(
      new URLSearchParams("source=orca&missing=1&category=report"),
      project.id,
    );
    expect(criteria).toMatchObject({
      category: "question",
      source: "orca",
      missing: true,
      project_id: project.id,
    });
    expect(
      filterTokens(criteria, [project]).find((t) => t.name === "研究问答")
        ?.remove,
    ).toEqual({ category: "", missing: false });
  });
});

describe("reader navigation", () => {
  it("keeps an archive return and never saves a pairing fragment", () => {
    expect(readingPath(pageFor("#pair=invalid"))).toBe("#home");
    const trail = readingTrail(["#home", "#history"], "#issue/10");
    const next = readingTrail(trail, "#live");
    expect(next.at(-2)).toBe("#history");
    expect(readingTrail(next, "#history")).toEqual(["#home", "#history"]);
    expect(readingTrail(next, "#home")).toEqual(["#home"]);
    expect(readingTrail(next, "#live")).toBe(next);
  });
  it("skips removed excerpts, keeps navigation local and drops text when refreshed", () => {
    const note = issue.items[0];
    const data = {
      ...issue,
      total: 3,
      items: [
        note,
        { ...note, state: "withdrawn" as const, title: "撤回" },
        { ...note, title: "仍可读", excerpt: "下一个内容" },
      ],
    };
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    const view = render(<EditionBody data={data} link={phoneLink} />);
    fireEvent.click(screen.getByRole("button", { name: "大字阅读" }));
    expect(screen.getByRole("button", { name: "大字阅读" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    fireEvent.click(
      screen.getAllByRole("button", { name: /查看摘录与出处/ })[0],
    );
    fireEvent.click(screen.getByRole("button", { name: "下一条摘录" }));
    expect(
      within(screen.getByRole("dialog")).getByText("下一个内容"),
    ).toBeVisible();
    view.rerender(<EditionBody data={issue} link={phoneLink} />);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(fetcher).not.toHaveBeenCalled();
  });
});

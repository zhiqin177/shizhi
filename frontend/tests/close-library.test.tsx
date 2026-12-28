import "@testing-library/jest-dom/vitest";
import { useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  Search,
  Sections,
  initialView,
} from "@/components/daily-reading/sections";
import { Dates } from "@/components/daily-reading/feed";
import {
  loadDetail,
  tabNames,
  type Scope,
  type Story,
  type Target,
} from "@/lib/reader-data";

afterEach(cleanup);

const project = "c".repeat(32);
const today = "2026-02-20";
const earlier = "2025-03-09";
const feed = {
  schema_version: "reading.feed.v1",
  today,
  snapshot: "fictional-feed",
};
type Request = Scope & {
  limit?: number;
  before?: string;
  cursor?: string;
  snapshot?: string;
  key?: string;
};
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const click = (name: string | RegExp) => fireEvent.click(button(name));

function entry(scope: Request): Story {
  const id = (scope.cursor ? "b" : "a").repeat(32);
  return {
    id,
    version: 1,
    key: "entry:" + id,
    section: scope.section,
    title: scope.cursor ? "虚构第二页" : "虚构记录",
    summary: "另一段虚构内容",
    summary_kind: "excerpt",
    day: scope.day || today,
    day_end: false,
    today_end: false,
    source: "manual",
    time_info: {
      basis: "record",
      precision: "day",
      datetime: null,
      label: "虚构日期",
    },
    risk: "",
    missing: "",
    topic: "",
    tags: [],
    favorite: false,
    corrected: false,
    project_ids: [project],
  };
}

function library(initial: Scope = { section: "all", q: "" }, failOnce = false) {
  const open = vi.fn<(target: Target) => void>();
  const requests: { path: string; data: Request }[] = [];
  const failed = new Set<string>();
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = url.slice("/api/v1/desk/reading/".length);
    const data: Request = JSON.parse(String(init.body ?? "{}"));
    requests.push({ path, data });
    if (failOnce && path !== "feed" && !failed.has(path)) {
      failed.add(path);
      return Response.json({ error: { code: "offline" } }, { status: 503 });
    }
    if (path === "projects")
      return Response.json({
        schema_version: "reading.projects.v1",
        projects: [
          { id: project, name: "纸风车", following: true },
          { id: "d".repeat(32), name: "未跟进的风筝", following: false },
        ],
      });
    if (path === "feed/days")
      return Response.json({
        ...feed,
        days:
          data.q === "空白"
            ? []
            : [{ day: data.before ? earlier : today, count: 3 }],
        next_before: data.before || data.q === "空白" ? null : today,
      });
    if (path === "feed")
      return Response.json({
        ...feed,
        items: data.q === "空白" ? [] : [entry(data)],
        next_cursor: data.q === "空白" || data.cursor ? null : "second",
      });
    if (path === "feed/detail")
      return Response.json({
        ...feed,
        item: entry({ ...data, cursor: "second" }),
        original_title: "虚构第二页",
        return_key: data.key,
        previous: null,
        next: null,
        entry_evidence: null,
        body: "虚构原文",
        body_kind: "original",
        url: "",
      });
    throw Error("Unexpected mock request");
  });

  function Shelf() {
    const [location, go] = useState({
      ...initialView("library"),
      scope: initial,
    });
    const [calendar, show] = useState(false);
    const [search, find] = useState(false);
    return (
      <>
        <Sections
          location={location}
          go={go}
          open={open}
          search={() => find(true)}
          calendar={() => show(true)}
          day=""
          onDay={vi.fn()}
          reset={vi.fn()}
          revision={0}
          historyVersion={0}
          enterProject={vi.fn()}
          leaveProject={vi.fn()}
        />
        {calendar && (
          <Dates
            scope={location.scope}
            choose={(day) => {
              go({ ...location, scope: { ...location.scope, day } });
              show(false);
            }}
          />
        )}
        {search && (
          <Search
            scope={location.scope}
            open={open}
            close={() => find(false)}
            apply={(scope) => {
              go({ ...location, scope });
              find(false);
            }}
          />
        )}
      </>
    );
  }
  render(<Shelf />);
  const last = (path = "feed") =>
    requests.filter((r) => r.path === path).at(-1)?.data;
  return { open, requests, last };
}

it.each(["news", "tech", "product", "research"] as const)(
  "enters %s and returns to the four categories and management links",
  async (section) => {
    const { last } = library();
    await screen.findByText("虚构记录");
    expect(screen.getAllByText("3 篇以上")).toHaveLength(4);
    click(new RegExp(tabNames[section]));
    await screen.findByText("虚构记录");
    expect(last()).toMatchObject({ section, q: "" });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      tabNames[section],
    );
    expect(screen.queryByText("最近入库")).toBeNull();
    expect(screen.getByRole("searchbox")).toHaveAttribute("maxlength", "140");
    click("返回知识库");
    await screen.findByText("最近入库");
    expect(screen.getByRole("link", { name: /管理知识库/ })).toHaveAttribute(
      "href",
      "/library?manage=1",
    );
    expect(screen.getByRole("link", { name: /收件进度/ })).toHaveAttribute(
      "href",
      "/today?view=settings&panel=sources",
    );
  },
);

it("keeps category, query, followed project, date and snapshot through both pagination paths and opening an article", async () => {
  const { open, last } = library({ section: "tech", q: "" });
  await screen.findByRole("option", { name: "纸风车" });
  expect(screen.queryByText("未跟进的风筝")).toBeNull();
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: project },
  });
  const field = screen.getByRole("searchbox");
  fireEvent.change(field, { target: { value: "  风向  " } });
  fireEvent.submit(screen.getByRole("search"));
  await screen.findByText("更多日期");
  const scope = { section: "tech", q: "风向", project_id: project };
  expect(last("feed/days")).toMatchObject(scope);
  click("更多日期");
  fireEvent.click(await screen.findByText("更早日期"));
  fireEvent.click(
    await screen.findByRole("button", { name: /2025 年 3 月 9 日/ }),
  );
  expect(last("feed/days")).toMatchObject({
    ...scope,
    before: today,
    snapshot: feed.snapshot,
  });
  expect(button("2025 年 3 月 9 日")).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(await screen.findByText("继续阅读更早的文章"));
  fireEvent.click(await screen.findByText("虚构第二页"));
  expect(last()).toMatchObject({
    ...scope,
    day: earlier,
    cursor: "second",
    snapshot: feed.snapshot,
  });
  const target = open.mock.calls[0][0];
  expect(target).toMatchObject({
    scope: { ...scope, day: earlier },
    fromFeed: true,
    snapshot: feed.snapshot,
  });
  await loadDetail(target, new AbortController().signal);
  expect(last("feed/detail")).toMatchObject({
    ...scope,
    day: earlier,
    snapshot: feed.snapshot,
  });
  click("全部日期");
  await waitFor(() => expect(last()).toEqual({ ...scope, limit: 20 }));
});

it("does not query unfinished Chinese input and clears an empty search without leaving its category", async () => {
  const { last, requests } = library({
    section: "product",
    q: "",
    day: today,
    project_id: project,
  });
  const field = screen.getByRole("searchbox");
  await screen.findByText("虚构记录");
  fireEvent.compositionStart(field);
  fireEvent.change(field, { target: { value: "kong" } });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 350));
  });
  expect(requests.some((r) => r.data.q === "kong")).toBe(false);
  fireEvent.change(field, { target: { value: "空白" } });
  fireEvent.compositionEnd(field);
  await screen.findByText("没有找到匹配的文章");
  expect(button("今天")).toHaveAttribute("aria-pressed", "true");
  expect(last()).toMatchObject({
    section: "product",
    q: "空白",
    project_id: project,
    day: today,
  });
  click("清除筛选");
  await screen.findByText("虚构记录");
  expect(last()).toEqual({ section: "product", q: "", limit: 20 });
  expect(field).toHaveValue("");
  expect(screen.getByRole("combobox")).toHaveValue("");
});

it("recovers unavailable date and project filters without widening the result set", async () => {
  const scope = {
    section: "news",
    q: "纸",
    day: today,
    project_id: project,
  } as const;
  const { last } = library(scope, true);
  await screen.findByText("项目读取失败，重试");
  expect(screen.getByRole("combobox")).toHaveValue(project);
  click("项目读取失败，重试");
  click("日期读取失败，重试");
  await screen.findByText("今天");
  await screen.findByRole("option", { name: "纸风车" });
  expect(last()).toMatchObject(scope);
});

it("keeps the limited search in the current room and broadens only when explicitly requested", async () => {
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
  }
  const scope = {
    section: "research",
    q: "风",
    day: today,
    project_id: project,
  } as const;
  const { last } = library(scope);
  await screen.findByText("虚构记录");
  function search(q: string, full: boolean) {
    click("搜索");
    const dialog = within(screen.getByRole("dialog"));
    fireEvent.change(dialog.getByRole("searchbox"), { target: { value: q } });
    if (full) fireEvent.click(dialog.getByText("整个知识库"));
    fireEvent.click(dialog.getByRole("button", { name: "搜索" }));
  }
  search("云", false);
  await screen.findByText("虚构记录");
  expect(last()).toMatchObject({ ...scope, q: "云" });
  expect(screen.getByRole("searchbox")).toHaveValue("云");
  search("潮汐", true);
  await screen.findByText("虚构记录");
  expect(last()).toEqual({ section: "all", q: "潮汐", limit: 20 });
});

it("narrows a library search to a category, applies a quick date and keeps the project when clearing just the term", async () => {
  const { last } = library({ section: "all", q: "林地" });
  await screen.findByText("虚构记录");
  click(/产品方法/);
  await screen.findByText("今天");
  expect(screen.getByRole("searchbox")).toHaveValue("林地");
  click("今天");
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: project },
  });
  await screen.findByText("更多日期");
  const field = screen.getByRole("searchbox");
  fireEvent.change(field, { target: { value: "林地里" } });
  expect(button("更多日期")).toBeDisabled();
  fireEvent.change(field, { target: { value: "" } });
  fireEvent.submit(screen.getByRole("search"));
  await waitFor(() =>
    expect(last()).toMatchObject({
      section: "product",
      day: today,
      project_id: project,
      q: "",
    }),
  );
  expect(last("feed/days")).toEqual({
    section: "product",
    project_id: project,
    q: "",
    limit: 4,
  });
});

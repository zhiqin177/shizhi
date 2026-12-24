import "@testing-library/jest-dom/vitest";
import { afterEach, beforeAll, it, expect, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  EditionBody,
  Shelf,
  ReadingBlock,
  IssueTabs,
  ExternalSource,
} from "@/components/edition";
import { deskLink } from "@/lib/reading-links";
import { phoneLink } from "@/phone/route";
import { EvidenceBody, reviewKind } from "@/components/news-evidence";
import { SaveItem, Forget } from "@/components/save-item";
import { MethodInfo } from "@/components/method-info";
import {
  evening,
  lunch,
  issue,
  live,
  noon,
  evidence,
  other,
  method,
} from "./journal-samples";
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
afterEach(cleanup);
it("shows distinct periods and the archived pending count with no management controls", () => {
  render(<EditionBody data={issue} link={phoneLink} />);
  expect(screen.getByText("迟到收录")).toBeVisible();
  expect(screen.getByText(/1 项变更待电脑核对/)).toBeVisible();
  expect(screen.getByText(/12 月 27 日/)).toBeVisible();
  expect(screen.queryByText(/采纳|设置|切换模型/)).toBeNull();
  expect(screen.getByText("往期简报")).toHaveAttribute("href", "#history");
});
it("shows original and receipt times for a late source, closes back to the trigger", async () => {
  const user = userEvent.setup();
  render(<ReadingBlock note={issue.items[0]} />);
  const b = screen.getByRole("button");
  await user.click(b);
  const modal = screen.getByRole("dialog");
  expect(modal).toHaveTextContent("11:42");
  expect(modal).toHaveTextContent("12:12");
  expect(modal).toHaveTextContent("本机实际收录");
  await user.click(within(modal).getByRole("button", { name: "关闭" }));
  expect(b).toHaveFocus();
});
it("does not infer a publication date from arrival time or turn an individual comment into evidence", async () => {
  const user = userEvent.setup();
  render(<ReadingBlock note={issue.news[0]} />);
  await user.click(screen.getByRole("button"));
  const modal = screen.getByRole("dialog");
  expect(modal).toHaveTextContent("来源未注明");
  expect(modal).toHaveTextContent("个人体验");
  expect(within(modal).queryByRole("link")).toBeNull();
});
it.each(["corrected", "withdrawn"] as const)(
  "hides stale content and source links for %s",
  (state) => {
    const { container } = render(
      <>
        <ReadingBlock note={{ ...issue.items[0], state }} />
        <ReadingBlock note={{ ...issue.news[0], state }} />
      </>,
    );
    expect(container).not.toHaveTextContent("噪声");
    expect(container).not.toHaveTextContent("个人体验");
    expect(container).not.toHaveTextContent("Grok Bot");
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
  },
);
it("retains available earlier issues while generating and shows a data gap separately", () => {
  render(
    <EditionBody
      data={{
        ...issue,
        generating: true,
        incomplete: 2,
        actions: [],
        items: [],
        total: 0,
      }}
      link={deskLink}
    />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("正在准备");
  expect(screen.getByText(/2 项来源未完全同步/)).toBeVisible();
  expect(screen.getByText(/暂无已确认的/)).toBeVisible();
  expect(screen.getByText("语音 2.0")).toBeVisible();
});
it("retains independent news and research offsets across pages", () => {
  render(
    <EditionBody
      data={{
        ...issue,
        offset: 20,
        news_offset: 12,
        total: 53,
        news_total: 27,
      }}
      link={phoneLink}
    />,
  );
  const notes = within(screen.getByRole("navigation", { name: "研究翻页" }));
  expect(notes.getByText("下一页")).toHaveAttribute(
    "href",
    "#issue/" + evening.cutoff + "?offset=40&news_offset=12",
  );
  const press = within(screen.getByRole("navigation", { name: "资讯翻页" }));
  expect(press.getByText("上一页")).toHaveAttribute(
    "href",
    "#issue/" + evening.cutoff + "?offset=20",
  );
});
it("unpublished issues don't link to made-up content", () => {
  render(
    <IssueTabs
      data={{ ...live, latest: lunch, history: [lunch] }}
      link={phoneLink}
    />,
  );
  expect(screen.queryByRole("link", { name: /晚报/ })).toBeNull();
  expect(screen.getByRole("link", { name: /午报/ })).toHaveAttribute(
    "href",
    "#issue/" + noon,
  );
  expect(screen.getByRole("link", { name: /实时/ })).toHaveAttribute(
    "aria-current",
    "page",
  );
});
it("shelf uses the oldest real cutoff, shows a catch-up and includes no guessed headline", () => {
  render(
    <Shelf
      data={{
        ...live,
        history: [evening, { ...lunch, catch_up: true }],
        more_history: true,
      }}
      link={deskLink}
      older={true}
    />,
  );
  expect(screen.getByText("补刊")).toBeVisible();
  expect(screen.getByText("更早的简报")).toHaveAttribute(
    "href",
    "/briefs/history?before=" + noon,
  );
  expect(screen.getByText("回到最新")).toHaveAttribute(
    "href",
    "/briefs/history",
  );
  expect(screen.queryByText(/分钟/)).toBeNull();
});
it("a blank shelf is honest", () => {
  render(
    <Shelf
      data={{ ...live, history: [], latest: null }}
      link={phoneLink}
      older={false}
    />,
  );
  expect(screen.getByText(/还没有简报/)).toBeVisible();
  expect(screen.queryByRole("link")).toBeNull();
});
it("never loads an external article on mount", () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  render(<ExternalSource url="https://example.org/item" />);
  expect(fetch).not.toHaveBeenCalled();
  const link = screen.getByRole("link");
  expect(link).toHaveAttribute("rel", "noreferrer noopener");
  expect(link).toHaveAttribute("referrerpolicy", "no-referrer");
});
it.each([
  ["community", "feedback"],
  ["official", "announcement"],
  ["independent", "benchmark"],
  ["unknown", undefined],
  ["practice", undefined],
] as const)("cannot relabel %s evidence into another type", (channel, kind) => {
  expect(reviewKind({ ...evidence, channel })).toBe(kind);
  expect(reviewKind({ ...evidence, channel, url: "" })).toBeUndefined();
  expect(reviewKind({ ...evidence, channel, archived: true })).toBeUndefined();
});
it("separates previously saved evidence and the updated file", () => {
  render(<EvidenceBody data={{ ...evidence, archived: true }} />);
  expect(screen.getByText("回查更新后的日报")).toHaveAttribute(
    "href",
    "/library/" + other,
  );
  expect(screen.getByText("未测户外")).toBeVisible();
  expect(screen.getByText(/日期未注明/)).toBeVisible();
});
it("copy fallback selects the exact multiline text", async () => {
  const user = userEvent.setup();
  vi.spyOn(navigator.clipboard, "writeText").mockRejectedValueOnce(
    new Error("disabled"),
  );
  render(<MethodInfo item={method} />);
  await user.click(screen.getByText("复制模板"));
  const text = screen.getByLabelText("可复用模板") as HTMLTextAreaElement;
  expect(text.value.slice(text.selectionStart, text.selectionEnd)).toBe(
    method.template,
  );
  expect(screen.getByRole("status")).toHaveTextContent("已选中模板");
});
it("never submits a bookmark before a deliberate confirmation", async () => {
  const user = userEvent.setup();
  const fn = vi.fn(async () =>
    Response.json({ projects: [], today: "2026-12-23", horizon_days: 7 }),
  );
  vi.stubGlobal("fetch", fn);
  const cancel = vi.fn();
  render(<SaveItem plan={{ item: evidence }} done={vi.fn()} close={cancel} />);
  await user.click(await screen.findByText("取消"));
  expect(cancel).toHaveBeenCalledOnce();
  expect(fn).toHaveBeenCalledOnce();
});
it("warns about the user's steps when removing a recipe and does nothing on cancel", async () => {
  const user = userEvent.setup();
  const fn = vi.fn();
  vi.stubGlobal("fetch", fn);
  render(
    <Forget
      item={{
        target: evidence.id,
        title: "个人方法",
        excerpt: "记录",
        kind: "recipe",
        version: 1,
        source: "",
        url: "",
        project_id: null,
        project_name: null,
        evidence,
        method,
        updated_at: noon,
      }}
      close={vi.fn()}
      done={vi.fn()}
    />,
  );
  expect(screen.getByRole("dialog")).toHaveTextContent(
    "方法和模板也会一并删除",
  );
  await user.click(screen.getByText("取消"));
  expect(fn).not.toHaveBeenCalled();
});

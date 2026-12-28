import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Entries } from "@/components/lists";
import { LibraryRows } from "@/components/library";
import { ReadingBlock, NoteDetails } from "@/components/edition";
import { BriefInfo, EntryInfo } from "@/components/reading";
import { client } from "@/lib/client";
import type { Card } from "@/lib/operations";
import { issue } from "./journal-samples";
import { card } from "./samples";

const heading = "湖畔展馆实测";
const title =
  "## **" +
  heading +
  "** | 设备 | 延迟 | | --- | --- | | [青灯](https://fixture.example/data) | 16 ms |";
const excerpt =
  "### 样本 | 设备 | 延迟 | | :--- | ---: | | [青灯](https://fixture.example/data) | **16 ms** | [附件](https://fixture.example/lo…";
const report: Card = {
  ...card,
  category: "report",
  title,
  excerpt,
  sources: [],
  version: 2,
  published_at: card.created_at,
  favorite: false,
  related: [],
  group_id: null,
  tags: [],
};
const note = { ...issue.items[0], title, excerpt };

afterEach(cleanup);
function expectClean(node: HTMLElement) {
  expect(node).not.toHaveTextContent(
    /##|\*\*|---|\||fixture\.example|\[青灯|\[附件/,
  );
  expect(node).toHaveTextContent(heading);
}

it("shows a heading rather than an entire flattened table on Today and keeps the entry id", () => {
  const open = vi.fn();
  render(<Entries cards={[report]} projects={[]} today="" open={open} />);
  const row = screen.getByRole("button");
  expectClean(row);
  expect(row.querySelector("strong")).toHaveTextContent(
    new RegExp("^" + heading + "$"),
  );
  fireEvent.click(row);
  expect(open).toHaveBeenCalledWith("entry:" + report.id);
});

it("uses a readable heading for both library actions and leaves the detail target intact", () => {
  render(
    <LibraryRows
      data={{ items: [report], total: 1, offset: 0, available_tags: [] }}
      group={[]}
      save={vi.fn()}
      refresh={vi.fn()}
      compact={false}
      term="青灯"
    />,
  );
  const link = screen.getByRole("link");
  expectClean(link);
  expect(link).toHaveAttribute("href", "/library/" + report.id);
  expect(link.querySelector("mark")).toHaveTextContent("青灯");
  expect(link).toHaveTextContent("16 ms");
  expect(
    screen.getByRole("button", { name: "预览资料 · " + heading }),
  ).toBeVisible();
  expect(
    screen.getByRole("button", { name: "收藏资料 · " + heading }),
  ).toBeVisible();
});

it("previews a short title while leaving the stored question and plain body intact", async () => {
  const body = "原始段落包含 16 ms 的测量结果。";
  vi.spyOn(client, "detail").mockResolvedValue({ ...report, body });
  render(<EntryInfo id={report.id} authLost={vi.fn()} />);
  expectClean(await screen.findByRole("heading", { level: 3 }));
  expect(screen.getByText(body)).toBeVisible();
  expect(screen.getByRole("link", { name: "在知识库打开" })).toHaveAttribute(
    "href",
    "/library/" + report.id,
  );
  expect(report.title).toBe(title);
});

it("uses the same readable research in a live row, the note dialog, and the compact issue", () => {
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
  }
  const { container, unmount } = render(<ReadingBlock note={note} />);
  expectClean(container);
  expect(screen.getByRole("button").getAttribute("aria-label")).toMatch(
    /查看摘录与出处 · 湖畔展馆实测$/,
  );
  expect(container).toHaveTextContent("16 ms");
  unmount();
  const modal = render(<NoteDetails note={note} close={vi.fn()} />);
  expectClean(screen.getByRole("dialog"));
  expect(screen.getByRole("dialog")).toHaveTextContent("青灯");
  modal.unmount();
  const brief = render(
    <BriefInfo initial={{ ...issue, items: [note] }} authLost={vi.fn()} />,
  );
  expectClean(brief.container);
  expect(brief.container).toHaveTextContent("16 ms");
  expect(note.excerpt).toBe(excerpt);
});

it("preserves a question with no answer even after its card has been shortened", async () => {
  const longQuestion =
    "请比较" +
    "不同地点的录音情况".repeat(8) +
    "，重点关注风噪。 | 地点 | 年份 | | --- | --- | | 湖边 | 2024 | [出处](https://fixture.example/broke";
  vi.spyOn(client, "detail").mockResolvedValue({
    ...report,
    category: "question",
    title: longQuestion,
    missing: "absent",
    body: "",
  });
  const { container } = render(<EntryInfo id={report.id} authLost={vi.fn()} />);
  const show = await screen.findByRole("button", { name: "展开问题" });
  expect(
    screen.getByRole("heading", { level: 3 }).textContent!.length,
  ).toBeLessThanOrEqual(48);
  expect(container).not.toHaveTextContent("fixture.example");
  expect(container).toHaveTextContent("仅问题");
  fireEvent.click(show);
  expect(container).toHaveTextContent("重点关注风噪");
  expect(container).toHaveTextContent("湖边 · 2024");
  expect(container).toHaveTextContent("链接未收全");
  expect(container).not.toHaveTextContent(/fixture\.example|---|\|/);
  expect(container.querySelector("a[href^='https']")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看原始问题" }));
  expect(container.textContent).toContain(longQuestion);
  fireEvent.click(show);
  expect(container).not.toHaveTextContent("fixture.example");
});

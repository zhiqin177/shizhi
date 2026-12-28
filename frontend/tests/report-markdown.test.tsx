import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ReportMarkdown } from "@/components/report-markdown";

afterEach(cleanup);

it("renders the report heading, comparison table and source as readable elements", () => {
  const text = [
    "# 风扇测量",
    "方案 | 延迟 | 参照",
    ":--- | ---: | :---:",
    "甲 | 58 ms | [附件](https://example.org/desk/read_(detail)?n=1&format=zh)",
  ].join("\n");
  render(<ReportMarkdown text={text} />);
  expect(screen.getByRole("heading", { name: "风扇测量" })).toBeVisible();
  expect(screen.getByRole("columnheader", { name: "延迟" })).toBeVisible();
  expect(screen.getByRole("cell", { name: "58 ms" })).toBeVisible();
  expect(screen.getByRole("link", { name: "附件" })).toHaveAttribute(
    "href",
    "https://example.org/desk/read_(detail)?n=1&format=zh",
  );
});

it("keeps literal pipes in code, treats table delimiters as markup, preserves following paragraphs", () => {
  const text = [
    "## 说明",
    "|名称|样本值|",
    "|:--|--:|",
    "|甲\\|乙|`a|b`|",
    "|**对照**|0|",
    "请在室内复核。",
  ].join("\r\n");
  render(<ReportMarkdown text={text} />);
  expect(screen.getByRole("cell", { name: "甲|乙" })).toBeVisible();
  expect(screen.getByRole("cell", { name: "a|b" })).toHaveAttribute(
    "data-align",
    "right",
  );
  expect(screen.getByRole("region", { name: "报告表格" })).toHaveAttribute(
    "tabindex",
    "0",
  );
  expect(screen.getByText("对照").tagName).toBe("STRONG");
  expect(screen.getByText("请在室内复核。")).toBeVisible();
});

it("renders common prose blocks without parsing text in code fences", () => {
  const text = [
    "### 正文",
    "> 下次复查",
    "- 一条",
    "- *二条*",
    "3. 第三项",
    "4. 第四项",
    "---",
    "```ts",
    "**不是加粗** [代码](https://example.org/)",
    "```",
  ].join("\n");
  const { container } = render(<ReportMarkdown text={text} />);
  expect(container.querySelector("blockquote")).toHaveTextContent("下次复查");
  expect(screen.getByText("二条").tagName).toBe("EM");
  expect(screen.getAllByRole("list")).toHaveLength(2);
  expect(container.querySelector("ol")).toHaveAttribute("start", "3");
  expect(screen.getByRole("separator")).toBeVisible();
  expect(container.querySelector("pre code")?.textContent).toBe(
    text.split("\n")[8],
  );
  expect(screen.queryByRole("link")).toBeNull();
});

it("never requests remote images or interprets source HTML", () => {
  const request = vi.fn();
  vi.stubGlobal("fetch", request);
  const { container } = render(
    <ReportMarkdown
      text={
        '# 观测\n![示意图](https://example.org/x.png)\n<img src="https://example.org/i" onerror="x()">\n<script>bad()</script>'
      }
    />,
  );
  expect(
    container.querySelector("img, script, iframe, object, a, style, link"),
  ).toBeNull();
  expect(container).toHaveTextContent("示意图");
  expect(container.textContent).toContain("<script>bad()</script>");
  expect(request).not.toHaveBeenCalled();
});

it.each([
  "javascript:alert(1)",
  "data:text/html,bad",
  "http://example.org",
  "//example.org",
  "/local",
  "https://user:pw@example.org",
  "https://localhost",
  "https://127.0.0.1/",
  "https://[::1]/",
  "https://home.local",
  "https://example.org\\other",
  "https://example.org/clip…",
])("does not turn an unsafe or truncated reference into a link (%s)", (url) => {
  const { container } = render(<ReportMarkdown text={"[资料](" + url + ")"} />);
  expect(container).toHaveTextContent("资料");
  expect(screen.queryByRole("link")).toBeNull();
});

it("preserves full destinations and privacy on long links, without swallowing sentence punctuation", () => {
  const full = "https://example.org/" + "x".repeat(400) + "?n=3&v=2";
  render(
    <ReportMarkdown
      text={`[说明](${full} "报告")\n正文：\u003c${full}\u003e\n参照${full}。`}
    />,
  );
  const links = screen.getAllByRole("link");
  expect(links).toHaveLength(3);
  for (const link of links) {
    expect(link).toHaveAttribute("href", full);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer noopener");
    expect(link).toHaveAttribute("referrerpolicy", "no-referrer");
  }
});

it("retains match location, including after switching between exact source and formatted view", () => {
  const text = "# 观察\r\n" + "记录。".repeat(90) + "\r\n**样方+1**";
  const { container } = render(<ReportMarkdown text={text} term="样方+1" />);
  const target = container.querySelector("mark")!;
  target.scrollIntoView = vi.fn();
  fireEvent.click(screen.getByRole("button", { name: /定位正文/ }));
  expect(target.scrollIntoView).toHaveBeenCalledOnce();
  expect(target).toHaveFocus();
  fireEvent.click(screen.getByRole("button", { name: "查看原始文本" }));
  expect(container.querySelector(".original")?.textContent).toBe(text);
  fireEvent.click(screen.getByRole("button", { name: "返回排版" }));
  expect(container.querySelector("strong mark")).toHaveTextContent("样方+1");
});

it("can locate a query hidden inside a source URL", async () => {
  const text = "[报告](https://example.org/weather/report)";
  const { container } = render(<ReportMarkdown text={text} term="weather" />);
  const scroll = vi.fn();
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
    value: scroll,
    configurable: true,
  });
  try {
    fireEvent.click(screen.getByRole("button", { name: /定位正文/ }));
    await waitFor(() => expect(scroll).toHaveBeenCalledOnce());
    expect(container.querySelector("mark")).toHaveTextContent("weather");
    expect(container.querySelector(".original")?.textContent).toBe(text);
  } finally {
    Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
  }
});

it("leaves plain text unchanged and does not show Markdown controls", () => {
  const text = "<strong>不是 HTML</strong>\n普通文本";
  const { container } = render(<ReportMarkdown text={text} />);
  expect(container.querySelector(".original")?.textContent).toBe(text);
  expect(container.querySelector("strong, button")).toBeNull();
});

it("renders the last line of a report near the upload limit", () => {
  const text = "# 大样本\n" + "测量记录。".repeat(23980) + "\n## 末尾";
  render(<ReportMarkdown text={text} />);
  expect(screen.getByRole("heading", { name: "末尾" })).toBeVisible();
});

it("never guesses a destination at the end of a cut-off preview", () => {
  const { container } = render(
    <ReportMarkdown text={"[说明](https://example.org/unfinished"} />,
  );
  expect(container.querySelector("a")).toBeNull();
});

it("keeps all rows and columns of a near-120k-character table", async () => {
  const { reportBlocks } = await import("@/lib/report-markdown");
  const text = "|类|值|\n|---|---|\n" + "|甲|乙|\n".repeat(19990) + "|丁|末|\n";
  const blocks = reportBlocks(text);
  expect(blocks).toHaveLength(1);
  const table = blocks[0];
  if (table.kind !== "table") throw new Error("wrong report structure");
  expect(table.rows).toHaveLength(19991);
  expect(table.rows.every((row) => row.length === 2)).toBe(true);
  expect(table.rows.at(-1)).toEqual(["丁", "末"]);
});

it("parses tens of thousands of short lines and headings without cutting off the final source", async () => {
  const { reportBlocks } = await import("@/lib/report-markdown");
  const blocks = reportBlocks("段\n".repeat(59980) + "# 结论\n限定条件");
  expect(blocks.map((b) => b.kind)).toEqual([
    "paragraph",
    "heading",
    "paragraph",
  ]);
  expect(blocks[2]).toEqual({ kind: "paragraph", text: "限定条件" });
});

it("moves the viewport to a search hit in formatted and source views", () => {
  const text =
    "# 观察\n" +
    "虚构记录".repeat(1000) +
    "\n|类型|值|\n|---|---|\n|室内|**91ms**|";
  const { container } = render(<ReportMarkdown text={text} term="91ms" />);
  for (const mode of ["formatted", "source"]) {
    if (mode === "source")
      fireEvent.click(screen.getByRole("button", { name: "查看原始文本" }));
    const mark = container.querySelector("mark")!;
    mark.scrollIntoView = vi.fn();
    fireEvent.click(screen.getByRole("button", { name: /定位正文/ }));
    expect(mark).toHaveFocus();
    expect(mark.scrollIntoView).toHaveBeenCalledOnce();
  }
});

it("preserves the destination through thousands of query characters and nested parentheses", () => {
  const target =
    "https://example.org/reports/result_(depot_(route))?fields=" +
    "a".repeat(12000) +
    "&format=open";
  render(<ReportMarkdown text={"[核对详情](" + target + ")"} />);
  expect(screen.getByRole("link", { name: "核对详情" })).toHaveAttribute(
    "href",
    target,
  );
});

it("does not lose a cell in a large table when rendered", async () => {
  const { renderToStaticMarkup } = await import("react-dom/server");
  const text = "列|值\n-|-\n" + "甲|3\n".repeat(29980) + "尾|终";
  const html = renderToStaticMarkup(<ReportMarkdown text={text} />);
  expect(html.match(/<td /g)).toHaveLength(59962);
  expect(html).toContain(">终</td>");
});

it("explains a cut-off link without presenting a broken address as readable prose", () => {
  const text =
    "仅供参考。[附件说明](https://example.org/long-unfinished，如何复测？";
  const { container } = render(<ReportMarkdown text={text} />);
  expect(container).toHaveTextContent("附件说明（链接未收全）");
  expect(container).toHaveTextContent("，如何复测？");
  expect(container).not.toHaveTextContent(/example\.org|\]\(/);
  expect(container.querySelector("a")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看原始文本" }));
  expect(container.textContent).toContain(text);
});

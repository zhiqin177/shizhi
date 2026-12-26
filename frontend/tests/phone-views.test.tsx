import "@testing-library/jest-dom/vitest";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { ProjectList } from "@/phone/projects";
import { defaults, visibleItems } from "@/phone/feed";
import { feedSchema } from "@/phone/projection";
import { card, feed, item, last, projectPage } from "./phone-samples";

beforeEach(() => {
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);
describe("independently approved progress fields", () => {
  for (const next of ["", card.next])
    for (const due of ["", card.due])
      for (const updated of ["", card.updated])
        for (const history of [[], card.history]) {
          it(
            "shows only supplied fields " +
              [next, due, updated, history.length]
                .map(Boolean)
                .map(Number)
                .join(""),
            () => {
              const data = {
                ...projectPage,
                items: [{ ...card, next, due, updated, history }],
              };
              const { container } = render(<ProjectList data={data} />);
              const row = screen.getByRole("article");
              expect(row).toHaveTextContent(card.alias);
              expect(row).toHaveTextContent(card.latest);
              expect(row).not.toHaveTextContent("暂未确定");
              expect(Boolean(screen.queryByText("下一步"))).toBe(Boolean(next));
              expect(row.textContent?.includes(card.next)).toBe(Boolean(next));
              expect(Boolean(row.querySelector("dl"))).toBe(
                Boolean(next || due),
              );
              expect(Boolean(screen.queryByText("未提供"))).toBe(
                !!next && !due,
              );
              expect(
                row.querySelector("dl time")?.getAttribute("datetime") ?? "",
              ).toBe(due);
              expect(
                row
                  .querySelector(".progress-updated")
                  ?.getAttribute("datetime") ?? "",
              ).toBe(updated);
              expect(Boolean(screen.queryByText("查看历程"))).toBe(
                !!history.length,
              );
              expect(row.querySelectorAll("ol li").length).toBe(history.length);
              expect(
                container.querySelector(
                  "input,button,textarea,[contenteditable=true]",
                ),
              ).toBeNull();
            },
          );
        }
  it("removes a previously expanded timeline on an empty response and has no demo fallback", () => {
    const v = render(<ProjectList data={projectPage} />);
    const row = screen.getByRole("article");
    fireEvent.click(within(row).getByText("查看历程"));
    expect(row.querySelector("details")).toHaveAttribute("open");
    v.rerender(<ProjectList data={{ ...projectPage, items: [] }} />);
    expect(screen.getByRole("status")).toHaveTextContent(
      "暂无可查看的项目进度",
    );
    expect(v.container.querySelector("details,time,article")).toBeNull();
    expect(v.container).not.toHaveTextContent(card.alias);
  });
  it("renders approved text as plain text, never as markup", () => {
    const { container } = render(
      <ProjectList
        data={{
          ...projectPage,
          items: [
            {
              ...card,
              alias: "<em>标题</em>",
              latest: "<span>已完成</span>",
              stage: "",
              history: [],
            },
          ],
        }}
      />,
    );
    expect(screen.getByRole("article")).toHaveTextContent("<em>标题</em>");
    expect(
      container.querySelector("article em,.progress-item>p span"),
    ).toBeNull();
  });
});
describe("local phone search", () => {
  it("normalizes input, searches visible content and keeps the authorized order", () => {
    const mixed = {
      ...item,
      story: { ...item.story, title: "AI 编辑器新增资料筛选" },
    };
    const first = { ...feed, items: [mixed, item] };
    expect(
      visibleItems([first, last], { ...defaults, term: "ａｉ　筛选" }),
    ).toEqual([mixed]);
    expect(visibleItems([first, last], { ...defaults, term: "筛选" })).toEqual([
      mixed,
      item,
      last.items[0],
    ]);
    expect(
      visibleItems([first, last], {
        ...defaults,
        term: "筛选",
        section: "product",
      }),
    ).toEqual(last.items);
    expect(visibleItems([feed], { ...defaults, term: "不存在" })).toEqual([]);
  });
  it.each(["corrected", "withdrawn"])(
    "does not display or search %s content",
    (state) => {
      const slot = {
        day: null,
        section: null,
        story: { ...item.story, state },
        time_info: {
          basis: "unknown",
          datetime: null,
          precision: "unknown",
          label: "时间未注明",
        },
      };
      const filtered = feedSchema.parse({ ...feed, items: [slot] });
      expect(filtered.items).toEqual([]);
      expect(visibleItems([filtered], defaults)).toEqual([]);
      expect(
        visibleItems([filtered], { ...defaults, term: item.story.title }),
      ).toEqual([]);
    },
  );
});

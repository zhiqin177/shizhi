import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { ReactNode, Ref } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { NewsPage } from "@/components/news";
import { EntryPage } from "@/components/entry";
import { LibraryJourney } from "@/components/library-journey";
import { card, noon } from "./samples";
import { allowed } from "@/lib/gateway";

vi.mock("next/navigation", () => ({
  usePathname: () => location.pathname,
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ref,
    onNavigate,
  }: {
    href: string;
    children: ReactNode;
    ref?: Ref<HTMLAnchorElement>;
    onNavigate?: (event: { preventDefault: () => void }) => void;
  }) => (
    <a
      ref={ref}
      href={href}
      onClick={(e) => {
        e.preventDefault();
        onNavigate?.(e);
      }}
    >
      {children}
    </a>
  ),
}));

const report = { id: card.id, title: "晚间资讯", version: 3, position: 2 };
const titles = [
  "云舟开放离线转写试用",
  "星槐将语音测试推迟至周四",
  "潮汐",
  "远山",
  "听简",
  "AI 耳机",
  "弦音的首字延迟在静室内低于走廊",
  "回看一份报告前先比对生效日期",
  "弦音-2.1",
];
const groups = titles.map((title, i) => {
  const topic = i === 8 ? title : "";
  const channel = i === 7 ? "practice" : i >= 6 ? "independent" : "unknown";
  const evidence = {
    id: (i + 1).toString().repeat(32),
    version: 1,
    source: "虚构日报",
    title,
    channel,
    topic,
    kind: i === 7 ? "practice" : i === 8 ? "benchmark" : "lead",
    excerpt: "条目摘要 " + i,
    url: i === 8 ? "https://trial.example/test" : "",
    facts: {
      scope: "",
      task: "",
      conditions: "",
      comparison: "",
      result: "",
      limitation: "",
    },
    published_at: noon,
    received_at: noon,
    reviewed: false,
    archived: false,
    stated_date: false,
    origin_ids: [report.id],
    project_id: null,
    saved_version: 0,
  };
  return {
    topic,
    label: title,
    total: 1,
    evidence: [evidence],
    suggestion: "请核对",
    gaps: [],
    references: [],
  };
});

function serve(position = report, multi = false) {
  const extra = {
    ...groups[8].evidence[0],
    id: "b".repeat(32),
    title: "第十七条评测",
  };
  const request = vi.fn(async (path: string, init: RequestInit) => {
    const url = new URL(path, location.origin);
    if (!allowed(url.pathname, init.method ?? "GET", url.searchParams))
      throw new Error("Invalid route");
    const q = url.searchParams.get("q") ?? "";
    const channel = url.searchParams.get("channel");
    const offset = Number(url.searchParams.get("offset"));
    switch (url.pathname.slice("/api/v1/".length)) {
      case "workspace":
        return Response.json({ demonstration: true });
      case "desk/projects":
        return Response.json({
          projects: [],
          today: "2026-12-20",
          horizon_days: 7,
        });
      case "journal/news": {
        const result = groups.filter(
          (g) =>
            g.label.includes(q) &&
            (!channel || g.evidence[0].channel === channel),
        );
        const page = result.slice(offset, offset + 8).map((g) =>
          multi && g.topic
            ? {
                ...g,
                total: 17,
                evidence: Array.from({ length: 16 }, (_, i) =>
                  i === 0
                    ? g.evidence[0]
                    : { ...g.evidence[0], id: String(i).padStart(32, "0") },
                ),
              }
            : g,
        );
        return Response.json({
          groups: page,
          offset,
          total: result.length,
          personalized: false,
        });
      }
      case "journal/news/" + groups[8].evidence[0].id:
        return Response.json({ ...groups[8], total: 17, evidence: [extra] });
      case "desk/library/" + report.id:
        return Response.json({
          ...card,
          ...report,
          category: "report",
          body: "1. 云舟\n2. 星槐",
          tags: [],
          favorite: false,
          group_id: null,
          related: [],
          published_at: noon,
          versions: [],
          sources: [
            {
              source: "grok_daily",
              locator: "晚间",
              observed_at: noon,
              size: 40,
            },
          ],
        });
      case "desk/reading/feed/detail": {
        const { key } = JSON.parse(String(init.body));
        const article =
          key === "article:" + extra.id
            ? extra
            : groups.find((g) => "article:" + g.evidence[0].id === key)!
                .evidence[0];
        return Response.json({
          schema_version: "reading.feed.v1",
          snapshot: "example",
          today: "2026-12-20",
          item: {
            ...article,
            key,
            section: "news",
            summary: "摘录",
            summary_kind: "excerpt",
            time_info: {
              basis: "daily",
              precision: "day",
              datetime: null,
              label: "当天",
            },
            day: "2026-12-20",
            day_end: true,
            today_end: true,
            risk: "",
            missing: "",
            tags: [],
            favorite: false,
            corrected: false,
            daily_original: {
              state: "available",
              text: "本条已核对的完整正文。",
              url: "",
              report: position,
            },
          },
          original_title: article.title,
          body: article.excerpt,
          body_kind: "excerpt",
          url: "",
          article_evidence: article,
          previous: null,
          next: null,
          return_key: key,
          entry_evidence: null,
        });
      }
      default:
        throw new Error("Unexpected path");
    }
  });
  vi.stubGlobal("fetch", request);
  return request;
}
beforeEach(() => {
  history.replaceState({}, "", "/news");
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  vi.stubGlobal("scrollY", 427);
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  vi.spyOn(history, "back").mockImplementation(() => {});
  HTMLElement.prototype.scrollIntoView = vi.fn();
});
afterEach(() => {
  cleanup();
  history.replaceState({}, "", "/");
});

const list = () =>
  within(screen.getByRole("complementary", { name: "观察主题" }));
const news = (
  <LibraryJourney>
    <NewsPage />
  </LibraryJourney>
);
function search(q: string) {
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: q } });
  fireEvent.submit(screen.getByRole("search"));
}
it("shows eight of nine themes on page one, then the ninth, resetting the page on search and filtering", async () => {
  serve();
  render(news);
  await screen.findByText("本页第 1–8 项");
  for (const title of titles.slice(0, 8))
    expect(list().getByText(title)).toBeVisible();
  fireEvent.click(list().getByText("下一页"));
  expect(await screen.findByText("本页第 9 项")).toBeVisible();
  expect(list().getByText(titles[8])).toBeVisible();
  for (const q of ["云舟", "星槐"]) {
    search(q);
    expect(
      await screen.findByRole("heading", { level: 2, name: new RegExp(q) }),
    ).toBeVisible();
    expect(list().getAllByRole("button")).toHaveLength(1);
  }
  fireEvent.click(screen.getByText("清除筛选"));
  fireEvent.change(screen.getByLabelText("按来源找主题"), {
    target: { value: "independent" },
  });
  await screen.findByRole("heading", { level: 2, name: titles[6] });
  expect(list().getByText(titles[8])).toBeVisible();
  fireEvent.change(screen.getByLabelText("按来源找主题"), {
    target: { value: "practice" },
  });
  expect(
    await screen.findByRole("heading", { level: 2, name: titles[7] }),
  ).toBeVisible();
});

it.each(["selection", "search", "pagination"])(
  "restores %s after checking an exact article, without putting search terms in the URL",
  async (mode) => {
    const requests = serve();
    const page = render(news);
    await screen.findByRole("article");
    if (mode === "pagination") fireEvent.click(list().getByText("下一页"));
    else if (mode === "search") {
      search("星槐");
      await screen.findByRole("heading", { level: 2, name: titles[1] });
      fireEvent.change(screen.getByLabelText("按来源找主题"), {
        target: { value: "unknown" },
      });
    } else fireEvent.click(list().getByText(titles[1]));
    const title = titles[mode === "pagination" ? 8 : 1];
    await screen.findByRole("heading", { level: 2, name: title });
    const link = screen.getByRole("link", { name: "回查日报" });
    expect(link).toHaveAttribute("href", "/library/" + report.id);
    fireEvent.click(link);
    history.replaceState({}, "", link.getAttribute("href")!);
    page.rerender(
      <LibraryJourney>
        <EntryPage id={report.id} />
      </LibraryJourney>,
    );
    await screen.findByText("整份日报");
    expect(await screen.findByText(/第 2 条/)).toBeVisible();
    expect(screen.getByText("本条已核对的完整正文。")).toBeVisible();
    fireEvent.click(screen.getByRole("link", { name: /返回 AI 观察/ }));
    expect(history.back).toHaveBeenCalledOnce();
    history.replaceState({}, "", "/news");
    page.rerender(news);
    await screen.findByRole("heading", { level: 2, name: title });
    expect(list().getByText(title).closest("button")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("searchbox")).toHaveValue(
      mode === "search" ? "星槐" : "",
    );
    expect(screen.getByLabelText("按来源找主题")).toHaveValue(
      mode === "search" ? "unknown" : "",
    );
    await waitFor(() =>
      expect(screen.getByRole("link", { name: "回查日报" })).toHaveFocus(),
    );
    expect(window.scrollTo).toHaveBeenCalledWith(0, 427);
    expect(
      requests.mock.calls.filter(([url]) => url.includes("journal/news"))
        .length,
    ).toBeGreaterThan(1);
  },
);

it.each([
  { ...report, version: 4 },
  { ...report, id: "c".repeat(32) },
])("does not quote another report or revision", async (other) => {
  serve(other);
  const page = render(news);
  fireEvent.click(await screen.findByRole("link", { name: "回查日报" }));
  history.replaceState({}, "", "/library/" + report.id);
  page.rerender(
    <LibraryJourney>
      <EntryPage id={report.id} />
    </LibraryJourney>,
  );
  await screen.findByText("整份日报");
  expect(await screen.findByText(/无法核实/)).toBeVisible();
  expect(screen.queryByText(/第 2 条|本条已核对的完整正文/)).toBeNull();
});

it("returns to the seventeenth piece of evidence on page two within a topic", async () => {
  serve(report, true);
  const page = render(news);
  await screen.findByRole("article");
  search("弦音-2.1");
  await screen.findByText("第 1 / 2 页");
  fireEvent.click(screen.getByText("下一页"));
  await screen.findByText("第十七条评测");
  fireEvent.click(screen.getByRole("link", { name: "回查日报" }));
  history.replaceState({}, "", "/library/" + report.id);
  page.rerender(
    <LibraryJourney>
      <EntryPage id={report.id} />
    </LibraryJourney>,
  );
  await screen.findByText("整份日报");
  history.replaceState({}, "", "/news");
  page.rerender(news);
  await screen.findByText("第十七条评测");
  expect(screen.getByText("17")).toBeVisible();
  expect(screen.getByText("第 2 / 2 页")).toBeVisible();
  await waitFor(() =>
    expect(screen.getByRole("link", { name: "回查日报" })).toHaveFocus(),
  );
});

it("does not move focus to the next topic if its predecessor is removed", async () => {
  serve();
  const page = render(news);
  await screen.findByRole("article");
  fireEvent.click(list().getByText(titles[1]));
  await screen.findByRole("heading", { level: 2, name: titles[1] });
  fireEvent.click(screen.getByRole("link", { name: "回查日报" }));
  history.replaceState({}, "", "/library/" + report.id);
  page.rerender(<LibraryJourney>日报</LibraryJourney>);
  const [old] = groups.splice(1, 1);
  try {
    history.replaceState({}, "", "/news");
    page.rerender(news);
    await screen.findByText(/原来的主题已不在本页/);
    await screen.findByRole("article");
    await new Promise(requestAnimationFrame);
    expect(screen.getByRole("link", { name: "回查日报" })).not.toHaveFocus();
    expect(window.scrollTo).not.toHaveBeenCalled();
  } finally {
    groups.splice(1, 0, old);
  }
});

it("checks the same source from a review dialog and protects unsaved changes", async () => {
  serve();
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const page = render(news);
  await screen.findByRole("article");
  search("弦音-2.1");
  fireEvent.click(await screen.findByRole("button", { name: "核对证据" }));
  const dialog = within(screen.getByRole("dialog"));
  fireEvent.change(dialog.getByLabelText("模型与版本"), {
    target: { value: "弦音 2.2" },
  });
  const confirm = vi
    .spyOn(window, "confirm")
    .mockReturnValueOnce(false)
    .mockReturnValueOnce(true);
  const link = dialog.getByRole("link", { name: "回查日报" });
  fireEvent.click(link);
  expect(confirm).toHaveBeenCalledOnce();
  expect(dialog.getByLabelText("模型与版本")).toHaveValue("弦音 2.2");
  fireEvent.click(link);
  expect(confirm).toHaveBeenCalledTimes(2);
  history.replaceState({}, "", "/library/" + report.id);
  page.rerender(
    <LibraryJourney>
      <EntryPage id={report.id} />
    </LibraryJourney>,
  );
  expect(await screen.findByText(/日报第 2 条/)).toBeVisible();
});

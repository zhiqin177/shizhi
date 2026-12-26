import "@testing-library/jest-dom/vitest";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { NewsPage } from "@/components/news";
import { MethodsPage } from "@/components/methods";
import { BookmarksPage } from "@/components/bookmarks";
import { allowed } from "@/lib/gateway";
import { newsSchema } from "@/lib/journal";
import { readCase, hasCases } from "./page-cases";

afterEach(cleanup);

function replay(routes: Record<string, string>) {
  const cases = readCase("news");
  const pages: Record<string, string> = {
    workspace: "workspace",
    "desk/projects": "projects",
    ...routes,
  };
  const requests = vi.fn(async (path: string, init: RequestInit) => {
    const url = new URL(path, location.origin);
    const method = init.method ?? "GET";
    if (!allowed(url.pathname, method, url.searchParams)) throw new Error("Route rejected");
    const resource = url.pathname.slice("/api/v1/".length);
    const q = url.searchParams.get("q");
    const key = pages[resource + (q ? "?" + q : "")];
    if (!key || !(key in cases)) throw new Error("Unrecorded response");
    return Response.json(cases[key], {
      status: key === "rejected" ? 422 : 200,
    });
  });
  vi.stubGlobal("fetch", requests);
  return requests;
}

function search(value: string) {
  const form = screen.getByRole("search");
  fireEvent.change(within(form).getByRole("searchbox"), { target: { value } });
  fireEvent.submit(form);
}

describe.runIf(hasCases)("journal pages using the local desk API", () => {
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

  it("keeps an older test out of the current evidence and explains a rejected review", async () => {
    const lead = newsSchema.parse(readCase("news").lead).groups[0].evidence[0];
    const requests = replay({
      "journal/news": "news",
      "journal/news?星图 2.0": "exact",
      "journal/news?旧版": "lead",
      ["journal/news/" + lead.id + "/evidence"]: "rejected",
    });
    render(<NewsPage />);
    await screen.findByRole("complementary", { name: "观察主题" });
    search("星图 2.0");
    expect(await screen.findByText(/暂无独立评测/)).toBeVisible();
    expect(screen.getByText("官方发布")).toBeVisible();
    expect(screen.queryByText("1.9 毫秒")).toBeNull();
    search("旧版");
    expect(await screen.findByText("待核线索")).toBeVisible();
    expect(screen.getByText(lead.excerpt)).toBeVisible();
    expect(screen.getByText(/暂不作为升级依据/)).toBeVisible();
    expect(screen.queryByRole("link", { name: /查看依据/ })).toBeNull();
    fireEvent.click(screen.getByText("核对证据"));
    const dialog = within(screen.getByRole("dialog"));
    fireEvent.change(dialog.getByLabelText("模型与版本"), { target: { value: lead.title } });
    fireEvent.click(dialog.getByText("确认核对"));
    expect(await dialog.findByRole("alert")).toHaveTextContent("不要混用评测");
    const writes = requests.mock.calls.filter(([, init]) => init.method === "PUT");
    expect(writes).toHaveLength(1);
    expect(JSON.parse(String(writes[0][1].body))).toEqual({
      confirm: true,
      version: lead.version,
      kind: "benchmark",
      topic: lead.title,
      facts: lead.facts,
    });
    expect(screen.queryByText("本人已核对")).toBeNull();
  });

  it("preserves the caveat and original link in the saved lead", async () => {
    replay({ "journal/bookmarks": "savedLead" });
    render(<BookmarksPage />);
    expect(await screen.findByText(/暂不作为升级依据/)).toBeVisible();
    expect(screen.getByText(/只测试了旧版/)).toBeVisible();
    expect(screen.getByText("回查日报")).toHaveAttribute(
      "href",
      expect.stringMatching(/^\/library\//),
    );
    expect(screen.queryByText("本人已核对")).toBeNull();
  });

  it("distinguishes a former review from current verification after a downgrade", async () => {
    replay({
      "journal/news": "legacy",
      "journal/news?旧版": "legacyLead",
      "journal/bookmarks": "legacySaved",
    });
    const news = render(<NewsPage />);
    await screen.findByRole("complementary", { name: "观察主题" });
    search("旧版");
    expect(await screen.findByText("待核线索")).toBeVisible();
    expect(screen.getByText("个人曾经核对的任务")).toBeVisible();
    expect(screen.queryByText("本人已核对")).toBeNull();
    expect(screen.getByText(/曾核对/)).toBeVisible();
    news.unmount();
    render(<BookmarksPage />);
    expect(await screen.findByText("个人曾经核对的任务")).toBeVisible();
    expect(screen.getByText(/暂不作为升级依据/)).toBeVisible();
    expect(screen.queryByText("本人已核对")).toBeNull();
  });

  it.each(["active", "archived", "restored"])(
    "shows the same method source in both pages while %s",
    async (stage) => {
      const stale = stage === "archived";
      replay({
        "journal/methods": stage,
        "journal/methods?旧稿盲评步骤": stage + "Method",
        "journal/bookmarks": stage + "Saved",
        "journal/bookmarks?旧稿盲评步骤": stage + "Mark",
      });
      const method = render(<MethodsPage />);
      await screen.findByRole("complementary", { name: "方法目录" });
      search("旧稿盲评步骤");
      expect(await screen.findByText("个人字幕样本")).toBeVisible();
      const source = stale ? "旧版日报 · 本人整理，仅供回查" : "Grok Bot 日报 · 本人整理";
      expect(screen.getByText(source)).toBeVisible();
      expect(screen.getByLabelText("可复用模板")).toHaveValue("任务、样本、打分、局限");
      method.unmount();
      render(<BookmarksPage />);
      await screen.findByRole("complementary", { name: "收藏列表" });
      search("旧稿盲评步骤");
      expect(await screen.findByText("个人字幕样本")).toBeVisible();
      expect(screen.getByText(source)).toBeVisible();
      expect(Boolean(screen.queryByText(/这是保存时的旧版/))).toBe(stale);
      expect(screen.getByText(stale ? "回查更新后的日报" : "回查日报")).toBeVisible();
    },
  );

  it("retains current verification and shows only its corrected result", async () => {
    replay({ "journal/news": "verified" });
    render(<NewsPage />);
    expect(await screen.findByText("本人已核对")).toBeVisible();
    expect(screen.queryByText(/曾核对/)).toBeNull();
    expect(screen.getByRole("article")).toHaveTextContent("复测为 4.3 毫秒");
    expect(screen.getByRole("article")).not.toHaveTextContent("1.9 毫秒");
  });

  it.each(["news", "bookmarks"])(
    "reads 240 Unicode characters in %s without losing the page",
    async (page) => {
      const news = page === "news";
      replay({ ["journal/" + page]: news ? "boundary" : "boundarySaved" });
      render(news ? <NewsPage /> : <BookmarksPage />);
      expect(await screen.findByText(/对照组🔬$/)).toBeVisible();
      expect(screen.queryByRole("alert")).toBeNull();
    },
  );

  it("rejects 241 characters and embedded control characters in facts", () => {
    const payload = newsSchema.parse(readCase("news").boundary);
    const facts = payload.groups[0].evidence[0].facts;
    facts.conditions += "甲";
    expect(newsSchema.safeParse(payload).success).toBe(false);
    facts.conditions = "甲\n乙";
    expect(newsSchema.safeParse(payload).success).toBe(false);
  });
});

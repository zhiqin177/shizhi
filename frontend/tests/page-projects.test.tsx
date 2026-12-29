import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { EntryPage } from "@/components/entry";
import { LibraryPage, LibraryRows } from "@/components/library";
import { Entries } from "@/components/lists";
import { ProjectPage } from "@/components/project-detail";
import { ProjectsPage } from "@/components/projects";
import { EntryInfo } from "@/components/reading";
import { SourceCard } from "@/components/source-card";
import { allowed } from "@/lib/gateway";
import { libraryMatch } from "@/lib/interaction";
import { entry, library, projectDetail, sources, versionPage } from "@/lib/operations";
import { hasCases, readCase } from "./page-cases";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(location.search),
}));

// The backend already executed these requests against a private temporary database.
// Only replay its responses for allowed paths. The components still use the real client.
function replay(routes: Record<string, unknown>) {
  const requests = vi.fn(async (path: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    const key = method + " " + path.slice("/api/v1/".length);
    const url = new URL(path, location.origin);
    if (!allowed(url.pathname, method, url.searchParams) || !Object.hasOwn(routes, key)) {
      throw new Error("Unexpected page request");
    }
    return Response.json(routes[key]);
  });
  vi.stubGlobal("fetch", requests);
  return requests;
}

describe.runIf(hasCases)("FR1–FR3 in-process API responses in desktop pages", () => {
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
    history.replaceState({}, "", "/");
  });

  it("filters unresolved answers without claiming every item lacks a reply", async () => {
    const c = readCase("projects");
    history.replaceState({}, "", "/library?missing=1");
    replay({
      "GET workspace": c.workspace,
      "GET desk/projects": c.after,
      "GET desk/library?category=question&missing=true&readable_only=true&limit=12&offset=0": c.list,
    });
    render(<LibraryPage />);
    expect(await screen.findByText("回答待核")).toBeVisible();
    const active = screen.getByRole("group", { name: "当前筛选条件" });
    expect(active).toHaveTextContent("暂无可靠回答");
    expect(screen.getByText("只看暂无可靠回答的问题")).toBeInTheDocument();
  });

  it("sends the ninth search term on both pages and resets the offset on change", async () => {
    const c = readCase("search");
    const common = "红岩 草原 草甸 高山 沿海 湖区 台地 盆地 ";
    const route = (last: string, offset: number) =>
      "GET desk/library?" + new URLSearchParams({ q: common + last, readable_only: "true", limit: "12", offset: String(offset) });
    replay({
      "GET workspace": c.workspace,
      "GET desk/projects": c.projects,
      "GET desk/library?readable_only=true&limit=12&offset=0": c.all,
      [route("北坡", 0)]: c.first,
      [route("北坡", 12)]: c.second,
      [route("北岸", 0)]: c.empty,
    });
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    render(<LibraryPage />);
    expect(await screen.findByText("共 14 条资料")).toBeVisible();
    const input = screen.getByLabelText("搜索知识库");
    expect(input).toHaveAttribute("maxlength", "140");
    function search(last: string) {
      fireEvent.change(input, { target: { value: common + last } });
      fireEvent.click(screen.getByRole("button", { name: "搜索" }));
    }
    search("北坡");
    expect(await screen.findByText("匹配 13 条资料")).toBeVisible();
    const results = screen.getByLabelText("检索结果");
    const rows = () => Array.from(results.querySelectorAll("a.library-row"), (a) => a.getAttribute("href"));
    const first = rows();
    expect(first).toHaveLength(12);
    expect(results).not.toHaveTextContent("排除样地");
    fireEvent.click(screen.getByRole("button", { name: "下一页" }));
    expect(await screen.findByText("第 2 / 2 页")).toBeVisible();
    expect(rows()).toHaveLength(1);
    expect(new Set([...first, ...rows()]).size).toBe(13);
    expect(results).not.toHaveTextContent("排除样地");
    search("北岸");
    expect(await screen.findByText("匹配 0 条资料")).toBeVisible();
    expect(rows()).toHaveLength(0);
  });

  it("shows both surviving origins and submits only the refreshed review version", async () => {
    const c = readCase("progress");
    const p = projectDetail.parse(c.legacy);
    const risk = p.changes.find((item) => item.fields.risk)!;
    const review = "desk/changes/" + risk.id + "/review";
    const requests = replay({
      "GET workspace": c.workspace,
      ["GET desk/projects/" + p.id]: c.legacy,
      ["POST " + review]: c.kept,
    });
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    render(<ProjectPage id={p.id} />);
    expect(await screen.findByText("2 项待核对")).toBeVisible();
    const proposal = screen.getByText("等回访").closest("section")!;
    expect(proposal).toHaveTextContent("主进度.md");
    expect(proposal).toHaveTextContent("回访.md");
    expect(screen.getByText("建议的截止日").parentElement).not.toHaveTextContent("回访.md");
    fireEvent.click(within(proposal).getByRole("button", { name: "保留原安排" }));
    expect(await screen.findByText("1 项待核对")).toBeVisible();
    expect(screen.queryByText("等回访")).toBeNull();
    expect(screen.getByText("当前安排").closest("section")).toHaveTextContent("2026 年 8 月 20 日");
    const writes = requests.mock.calls.filter(([, init]) => init.method === "POST");
    expect(writes).toHaveLength(1);
    expect(JSON.parse(String(writes[0][1].body))).toEqual({
      action: "ignore", confirm: true, project_version: p.version, version: risk.version,
    });
  });

  it("keeps conflicting risks separate and shows only the sources for each field", async () => {
    const c = readCase("progress");
    const p = projectDetail.parse(c.conflict);
    replay({ "GET workspace": c.workspace, ["GET desk/projects/" + p.id]: c.conflict });
    render(<ProjectPage id={p.id} />);
    expect(await screen.findByText("3 项待核对")).toBeVisible();
    const due = screen.getByText("建议的截止日").parentElement;
    expect(due).toHaveTextContent("2026 年 8 月 23 日");
    expect(due).toHaveTextContent("主进度.md");
    expect(due).toHaveTextContent("回访.md");
    const risks = screen.getAllByText("建议的风险").map((h) => h.parentElement);
    expect(risks).toHaveLength(2);
    expect(risks[0]).toHaveTextContent("等回访");
    expect(risks[0]).toHaveTextContent("主进度.md");
    expect(risks[0]).not.toHaveTextContent("回访.md");
    expect(risks[1]).toHaveTextContent("场地未定");
    expect(risks[1]).toHaveTextContent("回访.md");
    expect(risks[1]).not.toHaveTextContent("主进度.md");
  });

  it("keeps a candidate out of the followed list and exposes the pending change", async () => {
    const c = readCase("projects");
    const project = projectDetail.parse(c.pending);
    replay({ "GET workspace": c.workspace, "GET desk/projects": c.before });
    render(<ProjectsPage />);
    expect(await screen.findByText(project.name)).toBeVisible();
    expect(screen.getByText(/有 1 项新进度待核对/)).toBeVisible();
    expect(screen.queryByText("候选样本")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /候选/ }));
    expect(screen.getByText("候选样本")).toBeVisible();
  });

  it("shows the original date separately until the undated proposal is accepted", async () => {
    const c = readCase("projects");
    const project = projectDetail.parse(c.pending);
    const change = project.changes[0];
    const review = "desk/changes/" + change.id + "/review";
    const requests = replay({
      "GET workspace": c.workspace,
      ["GET desk/projects/" + project.id]: c.pending,
      ["POST " + review]: c.accepted,
      "GET desk/projects": c.after,
    });
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    render(<ProjectPage id={project.id} />);
    const button = await screen.findByRole("button", { name: "确认改期" });
    const current = screen.getByText("当前安排").closest("section")!;
    const due = () => within(current).getByText("截止日").parentElement!;
    expect(within(due()).getByText("2026 年 12 月 28 日", { selector: "dd" })).toBeVisible();
    expect(screen.getByText("建议的截止日").parentElement).toHaveTextContent("待补充");
    expect(document.body).not.toHaveTextContent("2024 年 1 月 1 日");
    fireEvent.click(button);
    expect(await screen.findByText(/已全部核对/)).toBeVisible();
    // The receipt can be dated the same day as the old deadline. Check
    // both the current value itself and the separate provenance timestamp.
    expect(projectDetail.parse(c.accepted).due).toBeNull();
    expect(within(current).queryByText("2026 年 12 月 28 日", { selector: "dd" })).toBeNull();
    expect(within(due()).getByText("待补充", { selector: "dd" })).toBeVisible();
    expect(due().querySelector(".work-proof")).toHaveTextContent(/进度\.md · \d{4} 年 \d{1,2} 月 \d{1,2} 日 \d{2}:\d{2}/);
    expect(screen.getByText(/截止日 · 2026 年 12 月 28 日 → 待补充/)).toBeInTheDocument();
    const writes = requests.mock.calls.filter(([, init]) => init.method === "POST");
    expect(writes).toHaveLength(1);
    expect(JSON.parse(String(writes[0][1].body))).toEqual({
      action: "accept",
      confirm: true,
      project_version: project.version,
      version: change.version,
    });
  });

  it("labels a tied answer in the catalogue, quick search and recent research", () => {
    const c = readCase("projects");
    const page = library.parse(c.list);
    const source = sources.parse(c.sources).find((s) => s.kind === "orca_export")!;
    render(<SourceCard initial={source} />);
    expect(screen.getByText("有缺口")).toBeVisible();
    render(
      <LibraryRows
        data={page}
        group={[]}
        save={vi.fn()}
        refresh={vi.fn()}
        compact={false}
        term=""
      />,
    );
    expect(screen.queryByText(/缺少同轮回答/)).toBeNull();
    expect(screen.getByText("回答待核")).toBeVisible();
    expect(libraryMatch(page.items[0]).label).toContain("回答待核");
    render(<Entries cards={page.items} projects={[]} today="2026-12-25" open={vi.fn()} />);
    expect(screen.getAllByText("回答待核")).toHaveLength(2);
    expect(document.body).not.toHaveTextContent(/甲砂|乙泥/);
  });

  it("walks bounded history both ways without replacing the current correction", async () => {
    const c = readCase("projects");
    const item = entry.parse(c.history);
    const middle = versionPage.parse(c.middle);
    const oldest = versionPage.parse(c.earliest).versions.at(-1)!;
    const path = "GET desk/library/" + item.id;
    const index = path + "/versions?before=";
    const requests = replay({
      "GET workspace": c.workspace,
      "GET desk/projects": c.after,
      [path]: c.history,
      [index + item.versions.at(-1)!.id]: c.middle,
      [index + middle.versions.at(-1)!.id]: c.earliest,
      [path + "/versions/" + oldest.id]: c.firstBody,
    });
    render(<EntryPage id={item.id} />);
    const directory = () => document.querySelectorAll(".editions button");
    const reads = () => requests.mock.calls.filter(([url]) => url.includes("/versions"));
    const earlier = await screen.findByText("更早记录");
    expect(directory()).toHaveLength(100);
    expect(reads()).toHaveLength(0);
    fireEvent.click(earlier);
    await screen.findByText("第 2 批");
    expect(directory()).toHaveLength(100);
    expect(reads()).toHaveLength(1);
    fireEvent.click(screen.getByText("更早记录"));
    await screen.findByText("第 3 批");
    expect(directory()).toHaveLength(6);
    expect(reads()).toHaveLength(2);
    expect(screen.queryByText("更早记录")).toBeNull();
    expect(document.body).not.toHaveTextContent("离线调研第1次。");
    fireEvent.click(screen.getByText("首次收录"));
    const dialog = screen.getByRole("dialog", { name: "查看历史版本" });
    expect(await within(dialog).findByText(/离线调研第1次/)).toBeVisible();
    expect(within(dialog).queryByText(/恢复|设为当前/)).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: "关闭" }));
    expect(screen.getByText("本人当前修订。")).toBeVisible();
    fireEvent.click(screen.getByText("较新记录"));
    await screen.findByText("第 2 批");
    fireEvent.click(screen.getByText("较新记录"));
    await screen.findByText("第 1 批");
    expect(screen.queryByText("较新记录")).toBeNull();
    expect(reads()).toHaveLength(4);
    expect(requests.mock.calls.every(([, init]) => (init.method ?? "GET") === "GET")).toBe(true);
  });

  it("does not offer an empty next batch at exactly 100 versions", async () => {
    const c = readCase("projects");
    const item = entry.parse(c.hundred);
    replay({
      "GET workspace": c.workspace,
      "GET desk/projects": c.after,
      ["GET desk/library/" + item.id]: c.hundred,
    });
    render(<EntryPage id={item.id} />);
    expect(await screen.findByText("首次收录")).toBeVisible();
    expect(screen.queryByText("更早记录")).toBeNull();
  });

  it("rejects a batch from a changed detail until the user reloads", async () => {
    const c = readCase("projects");
    const item = entry.parse(c.history);
    const path = "GET desk/library/" + item.id;
    const routes = {
      "GET workspace": c.workspace,
      "GET desk/projects": c.after,
      [path]: c.history,
      [path + "/versions?before=" + item.versions.at(-1)!.id]: c.changedPage,
    };
    replay(routes);
    render(<EntryPage id={item.id} />);
    fireEvent.click(await screen.findByText("更早记录"));
    expect(await screen.findByText(/数据已变化/)).toBeVisible();
    expect(document.querySelectorAll(".editions button")).toHaveLength(0);
    routes[path] = c.changed;
    fireEvent.click(screen.getByText("重新读取"));
    expect(await screen.findByRole("heading", { name: "核正后的山茶" })).toBeVisible();
    expect(screen.getByText("第 1 批")).toBeVisible();
  });

  it("keeps the first answer behind an explicit historical-version action", async () => {
    const c = readCase("projects");
    const row = entry.parse(c.tie);
    const old = row.versions.find((v) => v.reason === "import")!;
    const path = "GET desk/library/" + row.id;
    replay({
      "GET workspace": c.workspace,
      "GET desk/projects": c.after,
      [path]: c.tie,
      [path + "/versions/" + old.id]: c.original,
    });
    render(<EntryPage id={row.id} />);
    const open = await screen.findByRole("button", { name: /首次收录/ });
    expect(document.body).not.toHaveTextContent(/甲砂|乙泥/);
    expect(document.body).toHaveTextContent(/同轮回答不一致/);
    fireEvent.click(open);
    const history = screen.getByRole("dialog", { name: "查看历史版本" });
    expect(await within(history).findByText(/甲砂/)).toBeVisible();
  });

  it.each([
    ["tie", /同轮回答不一致/],
    ["unanswered", /仅问题 · 未收录可靠的对应回答/],
    ["newer", /丙石/],
    ["edited", /手改陶土答复/],
  ] as const)("reads %s without exposing either disputed answer", async (key, expected) => {
    const c = readCase("projects");
    const row = entry.parse(c[key]);
    replay({ ["GET library/" + row.id]: c[key] });
    render(<EntryInfo id={row.id} authLost={vi.fn()} />);
    expect(await screen.findByText(expected)).toBeVisible();
    expect(document.body).not.toHaveTextContent(/甲砂|乙泥/);
    if (key !== "newer") expect(document.body).not.toHaveTextContent("丙石");
    if (key === "edited") {
      expect(screen.getByText(/已修订/)).toBeVisible();
      expect(screen.getByText("当前内容")).toBeVisible();
      expect(screen.queryByText("同轮回答")).toBeNull();
    }
  });
});

import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { JobPage } from "@/components/job";
import { ModelsPage } from "@/components/models";
import { PreferencesPage } from "@/components/preferences";
import { SourcesPage } from "@/components/sources";
import { DiscoveryNotice } from "@/components/discovery-notice";
import { workspaceSchema } from "@/lib/contracts";
import { allowed } from "@/lib/gateway";
import { choicesSchema } from "@/lib/journal";
import { task, tasks } from "@/lib/operations";
import { hasCases, readCase } from "./page-cases";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(location.search),
}));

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
  history.replaceState({}, "", "/");
});

function replay(c: Record<string, unknown>, routes: Record<string, unknown>) {
  const requests = vi.fn(async (url: string, init: RequestInit) => {
    const method = init.method || "GET";
    if (!allowed(url, method, new URLSearchParams())) throw Error("unexpected route");
    if (url === "/api/v1/workspace") return Response.json(c.workspace);
    const name = method + " " + url.slice("/api/v1/".length);
    if (!(name in routes)) throw Error("unplanned request");
    return Response.json(routes[name]);
  });
  vi.stubGlobal("fetch", requests);
  return requests;
}

describe.runIf(hasCases)("FR2 and FR7 scan and source permissions", () => {
  it("removes the previous scope from the chooser and home after an unavailable scan", async () => {
    const c = readCase("discovery");
    const requests = replay(c, {
      "GET desk/sources": c.unconnected,
      "GET desk/projects": c.projects,
      "GET desk/discovery": c.discovered,
      "PUT desk/discovery/scan": c.narrowed,
    });
    render(<SourcesPage />);
    expect(await screen.findByText("发现 2 个本机 AI 应用")).toBeVisible();
    const panel = within(screen.getByLabelText("扫描许可"));
    expect(panel.queryByText(/已接入/)).toBeNull();
    fireEvent.click(panel.getByText("调整范围"));
    fireEvent.click(panel.getByText("所有用户的应用程序"));
    fireEvent.click(panel.getByText("保存并扫描"));
    expect(await panel.findByText(/部分位置不可用/)).toBeVisible();
    expect(panel.getByText("暂时无法确认有哪些应用")).toBeVisible();
    expect(panel.queryByText("选择应用")).toBeNull();
    expect(panel.getByText("手动添加")).toBeVisible();
    const home = workspaceSchema.parse(c.home);
    expect(home.discovery_count).toBe(0);
    render(<DiscoveryNotice count={home.discovery_count!} />);
    expect(screen.queryByText(/发现 \d+ 个本机 AI 应用/)).toBeNull();
    const writes = requests.mock.calls.filter(([, init]) => init.method !== "GET");
    expect(writes).toHaveLength(1);
    expect(JSON.parse(String(writes[0][1].body))).toMatchObject({ locations: ["personal"] });
  });

  it("keeps a second file active when the newest one is paused", async () => {
    const c = readCase("discovery");
    replay(c, {
      "GET desk/sources": c.files2,
      "GET desk/projects": c.projects,
      "GET desk/discovery": c.restored,
    });
    render(<SourcesPage />);
    fireEvent.click(await screen.findByRole("button", { name: "选择应用" }));
    expect(screen.getByLabelText("扫描许可")).toHaveTextContent("1 个仅接入文件");
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("button", { name: /Kimi/ })).toHaveTextContent("已添加文件");
    expect(dialog.getByText("核对范围")).toBeDisabled();
  });

  it("shows only the file grant for an app with optional native history, even with scanning off", async () => {
    const c = readCase("discovery");
    replay(c, {
      "GET desk/sources": c.files3,
      "GET desk/projects": c.projects,
      "GET desk/discovery": c.off,
    });
    render(<SourcesPage />);
    const choose = await screen.findByRole("button", { name: "选择应用" });
    expect(screen.getByLabelText("扫描许可")).toHaveTextContent("2 个仅接入文件");
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
    expect(screen.getAllByText("暂停读取")).toHaveLength(2);
    expect(screen.getAllByText("恢复读取")).toHaveLength(1);
    fireEvent.click(choose);
    const codex = within(screen.getByRole("dialog")).getByRole("button", { name: /Codex/ });
    expect(codex).toHaveTextContent("仅接入文件");
    expect(codex).toHaveAttribute("aria-pressed", "false");
  });
});

describe.runIf(hasCases)("FR7 and FR8 pages from temporary FastAPI responses", () => {
  it("keeps saved preferences separate from defaults while paused and removes them on clear", async () => {
    const c = readCase("grants");
    const active = choicesSchema.parse(c.active);
    const paused = choicesSchema.parse(c.paused);
    const requests = replay(c, {
      "GET journal/preferences": active,
      "POST journal/preferences/pause": c.paused,
      "DELETE journal/preferences": c.cleared,
    });
    render(<PreferencesPage />);
    expect(await screen.findByText("正在使用")).toBeVisible();
    fireEvent.click(screen.getByText("暂停使用"));
    fireEvent.click(screen.getByText("确认暂停"));
    expect(await screen.findByText("已暂停")).toBeVisible();
    const summary = within(screen.getByLabelText("当前阅读偏好"));
    expect(summary.getByText("仅到期当天")).toBeVisible();
    expect(summary.getByText("音频字幕")).toBeVisible();
    expect(summary.getByText(/暂停期间/)).toHaveTextContent(
      "临期范围为 " + paused.default_days + " 天",
    );
    fireEvent.click(summary.getByText("清空偏好"));
    fireEvent.click(screen.getByText("确认清空"));
    expect(await screen.findByText("使用默认值")).toBeVisible();
    expect(document.body).not.toHaveTextContent(/音频字幕|图像处理|仅到期当天/);
    expect(
      requests.mock.calls
        .filter(([, init]) => init.body)
        .map(([, init]) => JSON.parse(String(init.body))),
    ).toEqual([
      { version: active.version, paused: true, confirm: true },
      { version: paused.version, confirm: true },
    ]);
  });

  it.each([
    ["expired", "settings", "预览已失效"],
    ["switched", "reset", "预览已失效"],
    ["fallback", "settings", "保留本机摘录"],
  ])("opens %s without a grant or any writes", async (key, cfg, status) => {
    const c = readCase("grants");
    const job = task.parse(c[key]);
    vi.setSystemTime(job.created_at + (key === "expired" ? 1800000 : 0));
    const requests = replay(c, {
      ["GET desk/jobs/" + job.id]: c[key],
      "GET desk/settings": c[cfg],
    });
    render(<JobPage id={job.id} />);
    expect(await screen.findByText(status)).toBeVisible();
    expect(document.body).toHaveTextContent(job.materials[0].text);
    expect(document.body).toHaveTextContent("未发起模型调用");
    expect(screen.queryByText("确认本次发送")).not.toBeInTheDocument();
    expect(requests.mock.calls.every(([, init]) => init.method === "GET")).toBe(true);
  });

  it("retires displayed consent when the final read discovers a service change", async () => {
    const c = readCase("grants");
    const job = task.parse(c.api);
    vi.setSystemTime(job.created_at);
    const path = "GET desk/jobs/" + job.id;
    const routes = { [path]: c.api, "GET desk/settings": c.configured };
    const requests = replay(c, routes);
    render(<JobPage id={job.id} />);
    fireEvent.click(await screen.findByRole("checkbox", { name: /同意本次按量收费/ }));
    routes[path] = c.switched;
    routes["GET desk/settings"] = c.reset;
    await act(async () => {
      fireEvent.click(screen.getByText("确认本次发送"));
    });
    expect(requests.mock.calls.filter(([url]) => url.endsWith(job.id))).toHaveLength(2);
    expect(requests.mock.calls.every(([, init]) => init.method === "GET")).toBe(true);
    expect(document.body).toHaveTextContent("预览已失效");
    expect(document.body).not.toHaveTextContent(/待你确认|同意本次按量收费|确认本次发送/);
  });

  it("removes the open confirmation panel when its preview expires", async () => {
    const c = readCase("grants");
    const job = task.parse(c.waiting);
    vi.useFakeTimers({ toFake: ["Date", "setTimeout", "clearTimeout"] });
    vi.setSystemTime(job.created_at + 1799999);
    const requests = replay(c, {
      ["GET desk/jobs/" + job.id]: c.waiting,
      "GET desk/settings": c.settings,
    });
    await act(async () => {
      render(<JobPage id={job.id} />);
    });
    expect(screen.getByText("确认本次发送")).toBeEnabled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(document.body).toHaveTextContent("预览已失效");
    expect(document.body).not.toHaveTextContent(/待你确认|确认本次发送|核对本次发送|待核对材料/);
    expect(document.body).toHaveTextContent(job.materials[0].text);
    expect(requests.mock.calls.every(([, init]) => init.method === "GET")).toBe(true);
  });

  it("retires the pending badge in task history at the exact expiry time", async () => {
    const c = readCase("grants");
    const job = task.parse(c.waiting);
    history.replaceState({}, "", "/models?tab=history");
    vi.useFakeTimers({ toFake: ["Date", "setTimeout", "clearTimeout"] });
    vi.setSystemTime(job.created_at + 1799999);
    const routes = {
      "GET desk/settings": c.settings,
      "GET desk/jobs": c.history,
      "GET desk/materials": c.materials,
    };
    const requests = replay(c, routes);
    await act(async () => {
      render(<ModelsPage />);
    });
    expect(screen.getByText("待你确认")).toBeVisible();
    routes["GET desk/jobs"] = c.expired_history;
    expect(tasks.parse(c.expired_history).jobs[0].error?.code).toBe("stale_preview");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(requests.mock.calls.every(([, init]) => init.method === "GET")).toBe(true);
    expect(document.body).not.toHaveTextContent("待你确认");
    expect(document.body).toHaveTextContent("预览已失效");
  });

  it("does not reuse the old history after clearing an API configuration", async () => {
    const c = readCase("grants");
    vi.setSystemTime(task.parse(c.api).created_at);
    history.replaceState({}, "", "/models?tab=accounts");
    const routes = {
      "GET desk/settings": c.configured,
      "GET desk/jobs": c.configured_history,
      "GET desk/materials": c.materials,
      "DELETE desk/settings/api": c.reset,
    };
    replay(c, routes);
    const page = render(<ModelsPage />);
    fireEvent.click(await screen.findByText("清空配置"));
    routes["GET desk/settings"] = c.reset;
    routes["GET desk/jobs"] = c.reset_history;
    fireEvent.click(screen.getByText("确认清空"));
    await screen.findByText("未启用");
    history.replaceState({}, "", "/models?tab=history");
    page.rerender(<ModelsPage />);
    const row = (await screen.findByText("虚构项目摘要")).closest("a");
    expect(row).toHaveTextContent("预览已失效");
    expect(row).not.toHaveTextContent("待你确认");
  });
});

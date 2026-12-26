import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { SourcesPage } from "@/components/sources";
import { ScanConsent } from "@/components/scan-consent";
import { allowed } from "@/lib/gateway";
import type { Profile } from "@/lib/profile-contracts";
import { plan } from "./ops-samples";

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
  history.replaceState({}, "", "/");
});

const root = "desk/discovery/profiles";
const row: Profile = {
  id: "f".repeat(32),
  version: 4,
  app: null,
  name: "虚构笔记",
  readable: false,
  collecting: false,
  schema_version: "app.profile.v1",
  scope: "仅对选中的问答文件生效。",
  purpose: "research",
  source_id: null,
  source_version: null,
  project_id: null,
  schedule: { mode: "manual" },
};
const loaded = {
  ...row,
  readable: true,
  collecting: true,
  source_id: "c".repeat(32),
  source_version: 2,
};
const file = {
  id: loaded.source_id,
  version: 2,
  enabled: true,
  automatic: false,
  managed_by_profile: true,
  label: "虚构笔记 · 研究问答",
  kind: "ai_file",
  project_id: null,
  location: "/sample/导出.jsonl",
  last_attempt: null,
  last_success: null,
  recent: null,
};
const discovery = {
  version: 3,
  scan_enabled: false,
  scan_locations: ["personal"],
  partial: false,
  dismissed: false,
  scanned_at: 0,
  apps: [],
};
const initial = {
  workspace: { demonstration: false, discovery_enabled: true },
  "desk/sources": [],
  "desk/projects": {
    projects: [
      plan,
      { ...plan, id: "b".repeat(32), name: "暂停项目", state: "paused" },
    ],
    today: "2026-12-23",
    horizon_days: 5,
  },
  "desk/discovery": discovery,
  [root]: [],
};
const review = {
  schema_version: "app.classification.v1",
  preview_id: "d".repeat(64),
  name: row.name,
  purpose: row.purpose,
  basis: "本人手动添加",
  scope: row.scope,
  impact: "仅保存归类，不打开资料。",
  schedule: row.schedule,
};
type RequestRecord = {
  method: string;
  path: string;
  body: Record<string, unknown>;
};
function serve(
  data: Record<string, unknown> = {},
  submit?: (request: RequestRecord) => Response,
) {
  const reads: Record<string, unknown> = { ...initial, ...data };
  const requests: RequestRecord[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    const path = url.replace(/^\/api\/v1\//, "");
    const req = {
      method,
      path,
      body: init.body ? JSON.parse(String(init.body)) : null,
    };
    requests.push(req);
    if (!allowed(url, method, new URLSearchParams()))
      throw Error("Not permitted");
    if (method === "GET" && path in reads) {
      const value = reads[path];
      return value instanceof Response ? value.clone() : Response.json(value);
    }
    if (method !== "GET" && submit) return submit(req);
    throw Error("Unexpected request");
  });
  return {
    requests,
    reads,
    writes: () => requests.filter((r) => r.method !== "GET"),
  };
}
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const click = (name: string | RegExp) => fireEvent.click(button(name));
const edit = (field: HTMLElement, value: string) =>
  fireEvent.change(field, { target: { value } });
const fail = (code: string, status = 409) =>
  Response.json({ error: { code, message: "后端细节不展示" } }, { status });

it("the home prompt restores the saved subset and skip uses the newest revision", async () => {
  const server = serve({}, (req) =>
    Response.json({
      ...discovery,
      version: req.path === "desk/discovery" ? 5 : 4,
      scan_locations: ["personal", "commands"],
      dismissed: req.path === "desk/discovery",
    }),
  );
  render(<ScanConsent version={3} onRecheck={vi.fn()} />);
  expect(await screen.findByRole("switch")).toHaveAttribute(
    "aria-checked",
    "false",
  );
  expect(button("所有用户的应用程序")).toHaveAttribute("aria-pressed", "false");
  expect(button("常用命令行工具")).toHaveAttribute("aria-pressed", "false");
  expect(button("我的应用程序")).toHaveAttribute("aria-pressed", "true");
  expect(button("保存位置")).toBeDisabled();
  click("常用命令行工具");
  expect(server.writes()).toHaveLength(0);
  click("保存位置");
  await screen.findByText("位置已保存，未开启扫描。");
  click("暂时跳过");
  await waitFor(() => expect(screen.queryByRole("switch")).toBeNull());
  expect(server.writes()).toEqual([
    {
      method: "PUT",
      path: "desk/discovery/locations",
      body: { confirm: true, version: 3, locations: ["personal", "commands"] },
    },
    {
      method: "PATCH",
      path: "desk/discovery",
      body: { confirm: true, version: 4 },
    },
  ]);
});
it.each([
  { scan_enabled: true },
  { scan_locations: ["personal"] },
  { version: 3 },
  { partial: true },
  { scanned_at: 1 },
  { dismissed: true },
])(
  "refuses misleading location saves and reloads without retry %#",
  async (changed) => {
    const server = serve({}, () =>
      Response.json({
        ...discovery,
        version: 4,
        scan_locations: ["personal", "commands"],
        ...changed,
      }),
    );
    const recheck = vi.fn();
    render(<ScanConsent version={3} onRecheck={recheck} />);
    await screen.findByRole("switch");
    click("常用命令行工具");
    click("保存位置");
    await screen.findByRole("alert");
    expect(screen.getByRole("switch")).toBeDisabled();
    expect(button("保存位置")).toBeDisabled();
    expect(screen.queryByText("位置已保存，未开启扫描。")).toBeNull();
    click("查看当前状态");
    expect(recheck).toHaveBeenCalledOnce();
    expect(server.writes()).toHaveLength(1);
  },
);

it("offers no new grant, discovery, private profile or picker in the demo even from an old shortcut", async () => {
  history.replaceState({}, "", "/sources?action=source#discover");
  const server = serve({
    workspace: { demonstration: true, discovery_enabled: true },
  });
  render(<SourcesPage />);
  await screen.findByRole("heading", { name: "资料来源" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(
    screen.queryByRole("button", {
      name: /添加来源|手动添加|允许读取|选择日报位置/,
    }),
  ).toBeNull();
  expect(screen.queryByRole("switch")).toBeNull();
  expect(server.requests.map((r) => r.path).sort()).toEqual([
    "desk/projects",
    "desk/sources",
    "workspace",
  ]);
  expect(server.writes()).toHaveLength(0);
});
it("keeps old sources accessible, masks detached grants and never silently falls back on profile failure", async () => {
  const server = serve({
    [root]: fail("offline", 503),
    "desk/sources": [
      { ...file, enabled: false },
      {
        ...file,
        id: "9".repeat(32),
        kind: "reports",
        label: "旧测试来源",
        managed_by_profile: undefined,
      },
    ],
  });
  render(<SourcesPage />);
  const alert = await screen.findByRole("alert");
  expect(screen.getByText("旧测试来源")).toBeVisible();
  expect(screen.queryByText("恢复读取")).toBeNull();
  await screen.findByText("保存位置");
  click("手动添加");
  const panel = within(screen.getByRole("dialog"));
  expect(panel.getByRole("button", { name: "手动添加" })).toBeDisabled();
  expect(panel.queryByText("确认添加并同步")).toBeNull();
  click("关闭");
  server.reads[root] = [row];
  fireEvent.click(within(alert).getByRole("button", { name: "重新读取" }));
  expect(await screen.findByText(row.name)).toBeVisible();
  expect(server.writes()).toHaveLength(0);
});
it("retains the explicit file connector without scanning, selecting, or reading anything on open", async () => {
  const server = serve();
  render(<SourcesPage />);
  fireEvent.click(await screen.findByText("直接连接导出文件或资料夹"));
  expect(screen.getByRole("dialog")).toHaveTextContent("指定本机资料");
  expect(button("核对范围")).toBeDisabled();
  click("取消");
  click("手动添加");
  expect(screen.getByRole("dialog")).toHaveTextContent("应用归类");
  expect(screen.queryByText("选文件")).toBeNull();
  expect(server.writes()).toHaveLength(0);
});

it("binds manual classification to the final preview and blocks stale double submission", async () => {
  const server = serve({}, (req) =>
    req.path.endsWith("/preview")
      ? Response.json({
          ...review,
          name: req.body.name,
          preview_id:
            req.body.name === row.name ? review.preview_id : "a".repeat(64),
        })
      : fail("stale_version"),
  );
  render(<SourcesPage />);
  fireEvent.click(await screen.findByText("手动添加应用"));
  expect(button("预览影响")).toBeDisabled();
  const name = screen.getByRole("textbox", { name: /应用名称/ });
  edit(screen.getByLabelText("应用用途"), "research");
  edit(name, "/invalid");
  expect(button("预览影响")).toBeDisabled();
  edit(name, "第一版");
  click("预览影响");
  await screen.findByRole("dialog", { name: "核对归类影响" });
  expect(screen.getByText(review.impact)).toBeVisible();
  click("返回修改");
  edit(screen.getByRole("textbox", { name: /应用名称/ }), row.name);
  click("预览影响");
  await screen.findByRole("dialog", { name: "核对归类影响" });
  expect(screen.getByText(review.basis)).toBeVisible();
  const confirm = button("确认归类");
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  const error = await screen.findByRole("alert");
  expect(error).not.toHaveTextContent("后端细节");
  expect(button("确认归类")).toBeDisabled();
  click("重新读取");
  await screen.findByText("手动添加应用");
  expect(server.writes().map((r) => r.body)).toEqual([
    { name: "第一版", purpose: "research" },
    { name: row.name, purpose: "research" },
    {
      name: row.name,
      purpose: "research",
      preview_id: review.preview_id,
      confirm: true,
    },
  ]);
});

it("uses the selected active project's own version, the picker only fills the field", async () => {
  const server = serve({ [root]: [{ ...row, purpose: "progress" }] }, (req) =>
    req.path === "desk/sources/pick"
      ? Response.json({ location: "/sample/进度.md" })
      : fail("not_followed"),
  );
  render(<SourcesPage />);
  fireEvent.click(await screen.findByText("允许读取"));
  click("选择文件");
  await screen.findByDisplayValue("/sample/进度.md");
  expect(button("确认允许读取")).toBeDisabled();
  expect(screen.queryByText("暂停项目")).toBeNull();
  expect(server.writes()).toHaveLength(1);
  edit(screen.getByLabelText("跟进中的项目"), plan.id);
  click("确认允许读取");
  await screen.findByRole("alert");
  expect(server.writes()).toEqual([
    {
      path: "desk/sources/pick",
      method: "POST",
      body: { kind: "progress_file" },
    },
    {
      path: root + "/" + row.id + "/permission",
      method: "PUT",
      body: {
        confirm: true,
        enabled: true,
        version: 4,
        location: "/sample/进度.md",
        project_id: plan.id,
        project_version: plan.version,
      },
    },
  ]);
});
it.each([
  ["暂停收件", "collection"],
  ["撤回读取许可", "permission"],
])(
  "uses only the current profile version for %s and never grants via an old card",
  async (label, field) => {
    const server = serve({ [root]: [loaded], "desk/sources": [file] }, () =>
      fail("stale_version"),
    );
    render(<SourcesPage />);
    fireEvent.click(await screen.findByText(label));
    expect(server.writes()).toHaveLength(0);
    expect(screen.queryByText("暂停读取")).toBeNull();
    click("确认" + label);
    await screen.findByRole("alert");
    expect(server.writes()).toEqual([
      {
        path: root + "/" + row.id + "/" + field,
        method: "PUT",
        body: { version: row.version, enabled: false, confirm: true },
      },
    ]);
    expect(button("确认" + label)).toBeDisabled();
  },
);
it("requires a matching current source before one-off collection and recovers after reloading", async () => {
  const server = serve({
    [root]: [loaded],
    "desk/sources": [{ ...file, version: 9 }],
  });
  render(<SourcesPage />);
  await screen.findByText("待核对");
  expect(screen.queryByText("手动收件")).toBeNull();
  server.reads["desk/sources"] = [file];
  click("重新读取");
  expect(await screen.findByText("手动收件")).toBeVisible();
  expect(server.writes()).toHaveLength(0);
});

it.each(["manual", "interval"] as const)(
  "previews %s schedules before saving and keeps collection off",
  async (mode) => {
    const schedule = mode === "manual" ? { mode } : { mode, hours: 12 };
    const server = serve({ [root]: [row] }, (req) => {
      if (req.path === "desk/collection/preview")
        return Response.json({
          as_of: 1000,
          schedule,
          next_runs: mode === "manual" ? [] : [43201000, 86401000, 129601000],
          timezone: "Asia/Shanghai",
        });
      const changed = { ...row, version: 5, schedule };
      server.reads[root] = [changed];
      return Response.json(changed);
    });
    render(<SourcesPage />);
    fireEvent.click(await screen.findByText("收件计划"));
    edit(screen.getByLabelText("收件频率"), mode);
    if (mode === "interval") {
      edit(screen.getByRole("spinbutton"), "1.5");
      expect(button("预览计划")).toBeDisabled();
      edit(screen.getByRole("spinbutton"), "12");
    }
    click("预览计划");
    await screen.findByRole("button", { name: "确认保存计划" });
    expect(server.writes()).toHaveLength(1);
    click("确认保存计划");
    await screen.findByText(/收件计划已保存/);
    expect(server.writes().map((r) => r.body)).toEqual([
      { schedule },
      { version: 4, confirm: true, schedule },
    ]);
    expect(await screen.findByText("未允许读取")).toBeVisible();
  },
);

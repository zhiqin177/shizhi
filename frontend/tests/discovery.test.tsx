import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  render,
  screen,
  waitFor,
  fireEvent,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, it, expect, vi } from "vitest";
import { AppIcon } from "@/components/app-icon";
import { DiscoveryPanel } from "@/components/discovery";
import { ScanConsent } from "@/components/scan-consent";
import { DiscoveryNotice } from "@/components/discovery-notice";
import {
  type Source,
  discoveryView,
  source,
  connection,
} from "@/lib/operations";
import { bodyLimit } from "@/lib/management";
import { noon } from "./samples";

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
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const apps = [
  {
    key: "codex",
    title: "ChatGPT · Codex",
    native: "codex_history",
    scope: "只读本机 Codex 研究问答。",
  },
  {
    key: "claude",
    title: "Claude Code",
    native: "claude_history",
    scope: "Claude 研究问答",
  },
  {
    key: "grok",
    title: "Grok Bot",
    native: "grok_daily",
    scope: "每天只读本机日报",
  },
  { key: "kimi", title: "Kimi", native: null, scope: "选择导出文件" },
];
const menu = {
  version: 1,
  scanned_at: noon,
  scan_enabled: true,
  scan_locations: ["system", "personal"],
  partial: false,
  dismissed: false,
  apps,
};
const item = source.parse({
  id: "a".repeat(32),
  kind: "codex_history",
  app_key: "codex",
  label: "ChatGPT · Codex",
  location: "",
  project_id: null,
  version: 1,
  enabled: true,
  automatic: true,
  last_success: null,
  last_attempt: null,
  recent: null,
});
type Req = { path: string; method: string; body: unknown };
function mount(
  options: {
    grants?: Source[];
    list?: typeof menu;
    error?: number;
    recovered?: Source[];
    badScope?: boolean;
    staleSwitch?: boolean;
  } = {},
) {
  vi.spyOn(Date, "now").mockReturnValue(noon);
  const requests: Req[] = [];
  const refresh = vi.fn(),
    complete = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const path = url.replace("/api/v1/desk/", "");
      requests.push({
        path,
        method: init.method || "GET",
        body: init.body ? JSON.parse(String(init.body)) : null,
      });
      if (path === "discovery") return Response.json(options.list ?? menu);
      if (path === "discovery/scan") {
        if (options.staleSwitch)
          return Response.json(
            { error: { code: "stale_version", message: "ignored" } },
            { status: 409 },
          );
        const edit = JSON.parse(String(init.body));
        return Response.json({
          ...menu,
          version: edit.version + 1,
          scan_enabled: edit.enabled,
          scan_locations: options.badScope ? ["commands"] : edit.locations,
        });
      }
      if (path === "discovery/rescan")
        return Response.json({ ...menu, version: 2 });
      if (path === "sources/pick")
        return Response.json({ location: "/exports/本机记录.json" });
      if (path === "discovery/connect") {
        if (options.error)
          return Response.json(
            { error: { code: "stale_version", message: "后端细节不展示" } },
            { status: options.error },
          );
        return Response.json(
          {
            version: JSON.parse(String(init.body)).version + 1,
            sources: (options.recovered ?? [item]).map((row) => ({
              ...row,
              automatic: false,
              schedule: { mode: "manual" },
              next_collection_at: null,
              recent: {
                id: "b".repeat(32),
                source_id: row.id,
                state: "queued",
                created_at: noon,
                window: {
                  mode: "last_7_days",
                  start_date: "2026-12-17",
                  end_date: "2026-12-23",
                  timezone: "Asia/Shanghai",
                  as_of: noon,
                  resumed: false,
                  limited_by_grant: false,
                  outside: 0,
                  undated: 0,
                  answers_withheld: 0,
                },
                started_at: null,
                finished_at: null,
                reason: "",
                message: "",
                stats: {
                  checked: 0,
                  added: 0,
                  updated: 0,
                  duplicates: 0,
                  filtered: 0,
                  missing: 0,
                  removed: 0,
                  ignored: 0,
                  failed: 0,
                  issues: [],
                },
              },
            })),
          },
          { status: 201 },
        );
      }
      throw Error("unexpected request");
    }),
  );
  render(
    <DiscoveryPanel
      grants={options.grants ?? []}
      refresh={refresh}
      complete={complete}
    />,
  );
  return { requests, refresh, complete, user: userEvent.setup() };
}
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const open = () => screen.findByRole("button", { name: "选择应用" });

it("only recognises installations until explicit review and confirmation", async () => {
  const { requests, user, complete } = mount();
  await user.click(await open());
  expect(button("核对范围")).toBeDisabled();
  expect(button(/ChatGPT/)).toHaveAttribute("aria-pressed", "false");
  await user.click(button(/ChatGPT/));
  await user.click(button("核对范围"));
  expect(screen.getByRole("dialog")).toHaveTextContent("只读本机 Codex");
  expect(requests).toEqual([{ path: "discovery", method: "GET", body: null }]);
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.getByRole("dialog")).toHaveTextContent("只同步这一次");
  await user.click(button("下一步"));
  expect(screen.getByRole("dialog")).toHaveAccessibleName("选择收录时间");
  expect(button(/近 7 天/)).toHaveAttribute("aria-pressed", "true");
  expect(button(/近 7 天/)).toHaveTextContent("12 月 17 日至 12 月 23 日");
  expect(requests).toEqual([{ path: "discovery", method: "GET", body: null }]);
  const confirm = button("确认收录一次");
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  await waitFor(() => expect(complete).toHaveBeenCalledOnce());
  expect(requests.slice(1)).toEqual([
    {
      path: "discovery/connect",
      method: "POST",
      body: {
        version: 1,
        run_once: true,
        window: { mode: "last_7_days", anchor_date: "2026-12-23" },
        confirm: true,
        choices: [
          { app: "codex", mode: "native", schedule: { mode: "manual" } },
        ],
      },
    },
  ]);
});
it("paused apps stay paused, closing and reopening forgets pending choices", async () => {
  const { requests, user } = mount({
    grants: [{ ...item, enabled: false, automatic: false }],
  });
  await user.click(await open());
  expect(screen.getByRole("dialog")).toHaveTextContent("已暂停");
  expect(screen.queryByRole("button", { name: /ChatGPT/ })).toBeNull();
  await user.click(button(/Claude Code/));
  await user.click(button("核对范围"));
  await user.click(button("关闭"));
  await user.click(await open());
  expect(button("核对范围")).toBeDisabled();
  expect(requests.map((r) => r.method)).toEqual(["GET"]);
});
it("a local file picker is not permission and a changed path must be reconfirmed", async () => {
  const { requests, user } = mount();
  await user.click(await open());
  await user.click(button(/Kimi/));
  await user.click(button("选文件"));
  expect(
    await screen.findByDisplayValue("/exports/本机记录.json"),
  ).toBeVisible();
  await user.click(button("专用文件夹"));
  expect(screen.getByLabelText("文件夹路径")).toHaveValue("");
  expect(button("核对范围")).toBeDisabled();
  await user.type(screen.getByLabelText("文件夹路径"), "/exports/reports");
  await user.click(button("核对范围"));
  expect(screen.getByRole("dialog")).toHaveTextContent("/exports/reports");
  await user.click(button("移除 Kimi"));
  expect(button("核对范围")).toBeDisabled();
  expect(requests.map((r) => r.path)).toEqual(["discovery", "sources/pick"]);
});
it("an unlisted app can be assigned one exact file without a successful scan", async () => {
  const added = {
    ...item,
    kind: "ai_file" as const,
    app_key: "other",
    location: "/exports/turns.json",
  };
  const { requests, user, complete } = mount({
    list: { ...menu, partial: true, apps: [] },
    recovered: [added],
  });
  await user.click(await screen.findByRole("button", { name: "手动添加" }));
  await user.type(screen.getByLabelText("应用名称"), "本地助手");
  await user.type(screen.getByLabelText("文件路径"), added.location);
  await user.click(button("核对范围"));
  expect(screen.getByRole("dialog")).toHaveTextContent("本地助手");
  await user.click(button("下一步"));
  await user.click(button("确认收录一次"));
  expect(complete).toHaveBeenCalledOnce();
  expect(requests[1].body).toEqual({
    confirm: true,
    version: 1,
    run_once: true,
    window: { mode: "last_7_days", anchor_date: "2026-12-23" },
    choices: [
      {
        app: "other",
        name: "本地助手",
        mode: "ai_file",
        location: added.location,
        schedule: { mode: "manual" },
      },
    ],
  });
});
it("rescanning is a separate request and does not add apps, stale submission asks for recheck", async () => {
  const { requests, user, refresh, complete } = mount({ error: 409 });
  await user.click(await screen.findByRole("button", { name: "重新扫描" }));
  expect(await screen.findByText(/已重新扫描/)).toBeVisible();
  await user.click(await open());
  await user.click(button(/ChatGPT/));
  await user.click(button("核对范围"));
  await user.click(button("下一步"));
  await user.click(button("确认收录一次"));
  const alert = await screen.findByRole("alert");
  expect(alert).not.toHaveTextContent("后端细节");
  expect(button("确认收录一次")).toBeDisabled();
  await user.click(within(alert).getByRole("button", { name: "重新读取" }));
  expect(refresh).toHaveBeenCalledOnce();
  expect(complete).not.toHaveBeenCalled();
  expect(requests[1]).toEqual({
    path: "discovery/rescan",
    method: "POST",
    body: { confirm: true, version: 1 },
  });
  expect(requests[2].body).toMatchObject({ version: 2 });
  expect(requests).toHaveLength(3);
});
it("does not claim success for another source returned by the server", async () => {
  const { user, complete } = mount();
  await user.click(await open());
  await user.click(button(/Claude Code/));
  await user.click(button("核对范围"));
  await user.click(button("下一步"));
  await user.click(button("确认收录一次"));
  expect(await screen.findByRole("alert")).toHaveTextContent("核对当前记录");
  expect(complete).not.toHaveBeenCalled();
  expect(button("确认收录一次")).toBeDisabled();
});
it("daily only scope is visible and cannot be mistaken for a general chat grant", async () => {
  const { user, requests } = mount();
  await user.click(await open());
  await user.click(button(/Grok Bot/));
  await user.click(button("核对范围"));
  expect(screen.getByRole("dialog")).toHaveTextContent("不含普通聊天");
  expect(screen.getByRole("dialog")).not.toHaveTextContent("09:00");
  expect(screen.getByRole("dialog")).toHaveTextContent("只同步这一次");
  expect(screen.queryByRole("checkbox")).toBeNull();
  await user.click(button("关闭"));
  expect(requests).toHaveLength(1);
});
it("dismissal only patches the current notice, never connects a source", async () => {
  const user = userEvent.setup();
  const requests: Req[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      requests.push({
        path: url,
        method: init.method!,
        body: init.body ? JSON.parse(String(init.body)) : null,
      });
      return Response.json({ ...menu, dismissed: init.method === "PATCH" });
    }),
  );
  render(<DiscoveryNotice count={4} />);
  expect(screen.getByRole("link", { name: "选择应用" })).toHaveAttribute(
    "href",
    "/sources#discover",
  );
  await user.click(button("关闭发现提示"));
  expect(screen.queryByText(/发现 4 个/)).toBeNull();
  expect(requests.map((r) => r.path)).toEqual([
    "/api/v1/desk/discovery",
    "/api/v1/desk/discovery",
  ]);
  expect(requests[1]).toMatchObject({
    method: "PATCH",
    body: { confirm: true, version: 1 },
  });
});
it("keeps app keys, scope modes and batch sizes bounded", () => {
  expect(discoveryView.safeParse(menu).success).toBe(true);
  for (const app of [
    { key: "../../local" },
    { scope: "" },
    { native: "reports" },
    { native: "grok" },
    { title: "" },
    { key: "a".repeat(49) },
  ]) {
    expect(
      discoveryView.safeParse({ ...menu, apps: [{ ...apps[0], ...app }] })
        .success,
    ).toBe(false);
  }
  expect(
    discoveryView.safeParse({ ...menu, apps: [apps[1], apps[1]] }).success,
  ).toBe(false);
  expect(
    connection.safeParse({ version: 2, sources: Array(13).fill(item) }).success,
  ).toBe(false);
  expect(bodyLimit("discovery/connect", "POST")).toBe(65536);
  expect(bodyLimit("discovery/rescan", "POST")).toBe(8192);
});

it("inline icons fall back to a letter on decoding failure without changing the selection", () => {
  const icon = "iVBORw0KGgoAAAANSUhEUgAAAFAAAABQ" + "A".repeat(120);
  const { container, rerender } = render(
    <AppIcon icon={icon}>
      <span>O</span>
    </AppIcon>,
  );
  const img = container.querySelector("img")!;
  expect(img).toHaveAttribute("src", "data:image/png;base64," + icon);
  expect(img).toHaveAttribute("alt", "");
  expect(img).not.toHaveAttribute("srcset");
  fireEvent.error(img);
  expect(screen.getByText("O")).toBeVisible();
  expect(container.querySelector("img")).toBeNull();
  rerender(
    <AppIcon icon={icon + "AA"}>
      <span>O</span>
    </AppIcon>,
  );
  expect(container.querySelector("img")).toBeVisible();
});
it.each([
  "https://invalid.example/icon.png",
  "file:///tmp/another.png",
  "data:image/svg+xml,example",
  "A".repeat(45001),
  false,
])(
  "malformed or external artwork never disables the application (%#)",
  (bad) => {
    const clean = discoveryView.parse({
      ...menu,
      apps: [{ ...apps[0], icon: bad }],
    }).apps[0];
    expect(clean.icon).toBeNull();
    expect(clean.title).toBe("ChatGPT · Codex");
  },
);
it("icons are local display metadata and absent from a grant", async () => {
  const icon = "iVBORw0KGgoAAAANSUhEUgAAAFAAAABQ" + "A".repeat(120);
  const { requests, user } = mount({
    list: { ...menu, apps: apps.map((a) => ({ ...a, icon })) },
  });
  await user.click(await open());
  expect(screen.getByRole("dialog").querySelectorAll("img")).toHaveLength(4);
  await user.click(button(/ChatGPT/));
  await user.click(button("核对范围"));
  expect(screen.getByRole("dialog").querySelectorAll("img")).toHaveLength(1);
  await user.click(button("下一步"));
  await user.click(button("确认收录一次"));
  expect(requests).toHaveLength(2);
  expect(JSON.stringify(requests[1].body)).not.toContain(icon);
  expect(requests[1].body).toMatchObject({
    choices: [{ app: "codex", mode: "native" }],
  });
});

const unscanned = {
  ...menu,
  scan_enabled: false,
  scan_locations: [],
  scanned_at: 0,
  apps: [],
};
const scanSwitch = () =>
  screen.findByRole("switch", { name: "扫描本机 AI 应用" });

it.each([
  ["a fresh library", unscanned],
  ["a skipped prompt", { ...unscanned, dismissed: true }],
  [
    "an older inventory without a saved scope",
    { ...menu, scan_enabled: false, scan_locations: [] },
  ],
] as const)(
  "preselects three locations for %s and only scans on switch-on",
  async (_, list) => {
    const { user, requests } = mount({ list: { ...list, scan_locations: [] } });
    const toggle = await scanSwitch();
    expect(toggle).toHaveAttribute("aria-checked", "false");
    for (const title of [
      "所有用户的应用程序",
      "我的应用程序",
      "常用命令行工具",
    ]) {
      expect(button(title)).toHaveAttribute("aria-pressed", "true");
    }
    expect(requests).toEqual([
      { path: "discovery", method: "GET", body: null },
    ]);
    await user.click(toggle);
    await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
    expect(requests.slice(1)).toEqual([
      {
        path: "discovery/scan",
        method: "PUT",
        body: {
          version: 1,
          confirm: true,
          enabled: true,
          locations: ["system", "personal", "commands"],
        },
      },
    ]);
  },
);

it("re-enabling a saved range never adds the new default", async () => {
  const { user, requests } = mount({ list: { ...menu, scan_enabled: false } });
  const toggle = await scanSwitch();
  expect(button("常用命令行工具")).toHaveAttribute("aria-pressed", "false");
  await user.click(toggle);
  await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
  expect(requests[1].body).toMatchObject({
    enabled: true,
    locations: ["system", "personal"],
  });
});

it("never scans on rendering, selecting groups or dismissing manual entry", async () => {
  const { user, requests } = mount({ list: unscanned });
  const toggle = await scanSwitch();
  expect(toggle).toHaveAttribute("aria-checked", "false");
  expect(button("常用命令行工具")).toHaveAttribute("aria-pressed", "true");
  await user.click(button("常用命令行工具"));
  await user.click(button("所有用户的应用程序"));
  await user.click(button("我的应用程序"));
  expect(toggle).toBeDisabled();
  await user.click(button("手动添加"));
  expect(screen.getByRole("dialog")).toHaveTextContent("指定本机资料");
  await user.click(button("取消"));
  expect(requests).toEqual([{ path: "discovery", method: "GET", body: null }]);
  await user.click(button("常用命令行工具"));
  expect(toggle).toBeEnabled();
  fireEvent.click(toggle);
  fireEvent.click(toggle);
  expect(await screen.findByRole("dialog")).toHaveTextContent(
    "选择本机 AI 应用",
  );
  expect(button("核对范围")).toBeDisabled();
  expect(requests.slice(1)).toEqual([
    {
      path: "discovery/scan",
      method: "PUT",
      body: {
        confirm: true,
        version: 1,
        enabled: true,
        locations: ["commands"],
      },
    },
  ]);
});
it("a disabled old snapshot does not imply consent and still allows choosing one app", async () => {
  const { user, requests } = mount({
    list: { ...menu, scan_locations: [], scan_enabled: false },
  });
  expect(await scanSwitch()).toHaveAttribute("aria-checked", "false");
  expect(screen.queryByRole("button", { name: "重新扫描" })).toBeNull();
  await user.click(await open());
  expect(button("核对范围")).toBeDisabled();
  await user.click(button("关闭"));
  expect(requests).toHaveLength(1);
});
it("cancelled edits do nothing, closing the switch never widens the allowed locations", async () => {
  const { user, requests } = mount();
  const toggle = await scanSwitch();
  expect(toggle).toHaveAttribute("aria-checked", "true");
  await user.click(button("调整范围"));
  await user.click(button("常用命令行工具"));
  expect(button("重新扫描")).toBeDisabled();
  await user.click(button("取消"));
  expect(requests).toHaveLength(1);
  await user.click(button("调整范围"));
  expect(button("常用命令行工具")).toHaveAttribute("aria-pressed", "false");
  await user.click(button("常用命令行工具"));
  await user.click(toggle);
  await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "false"));
  expect(button("常用命令行工具")).toHaveAttribute("aria-pressed", "false");
  expect(requests[1].body).toEqual({
    version: 1,
    enabled: false,
    confirm: true,
    locations: ["system", "personal"],
  });
  expect(screen.queryByRole("button", { name: "重新扫描" })).toBeNull();
});
it("changes the active groups only when applied and never submits source credentials", async () => {
  const { user, requests } = mount();
  await scanSwitch();
  await user.click(button("调整范围"));
  await user.click(button("所有用户的应用程序"));
  expect(requests).toHaveLength(1);
  await user.click(button("保存并扫描"));
  await screen.findByRole("button", { name: "调整范围" });
  expect(requests[1]).toEqual({
    path: "discovery/scan",
    method: "PUT",
    body: { version: 1, enabled: true, confirm: true, locations: ["personal"] },
  });
  expect(screen.queryByRole("dialog")).toBeNull();
});
it.each([{ badScope: true }, { staleSwitch: true }])(
  "does not accept unexpected ranges or resubmit a stale switch %j",
  async (options) => {
    const { user, requests } = mount({ list: unscanned, ...options });
    const toggle = await scanSwitch();
    await user.click(toggle);
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(toggle).toBeDisabled();
    await user.click(button("查看当前状态"));
    expect(await scanSwitch()).toHaveAttribute("aria-checked", "false");
    expect(requests.map((r) => r.method)).toEqual(["GET", "PUT", "GET"]);
  },
);
it("skipping saves dismissal alone even if locations were selected", async () => {
  const user = userEvent.setup();
  const fetch = vi.fn(async () =>
    Response.json({ ...unscanned, version: 2, dismissed: true }),
  );
  vi.stubGlobal("fetch", fetch);
  render(<ScanConsent version={1} onRecheck={() => {}} />);
  await user.click(button("常用命令行工具"));
  await user.click(button("暂时跳过"));
  await waitFor(() => expect(screen.queryByRole("switch")).toBeNull());
  expect(fetch).toHaveBeenCalledOnce();
  expect(fetch).toHaveBeenCalledWith(
    "/api/v1/desk/discovery",
    expect.objectContaining({
      method: "PATCH",
      body: JSON.stringify({ confirm: true, version: 1 }),
    }),
  );
});
it.each([[], ["bad"], ["system", "system"], ["personal", "~/Downloads"]])(
  "rejects broken scan permissions %j",
  (...groups) => {
    expect(
      discoveryView.safeParse({ ...menu, scan_locations: groups }).success,
    ).toBe(false);
  },
);

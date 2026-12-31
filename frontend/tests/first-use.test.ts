// @vitest-environment node
import { afterEach, expect, it, vi } from "vitest";
import { workspaceSchema } from "@/lib/contracts";
import { allowed } from "@/lib/gateway";
import { discoveryView, source, type Source, type Run } from "@/lib/operations";
import {
  inventory,
  toggleMatches,
  scopeFor,
  onceRequest,
  confirmedSources,
  collectOnce,
  scanApps,
  skipIntro,
  resultText,
  canRetry,
  readReceipt,
  retrySource,
} from "@/lib/first-use";

afterEach(() => vi.unstubAllGlobals());
const apps = [
  ["claude", "Claude Code", "claude_history"],
  ["codex", "Codex", "codex_history"],
  ["deepseek", "DeepSeek Harness", "deepseek_history"],
  ["grok", "Grok Bot", "grok_daily"],
  ["workbuddy", "WorkBuddy", "workbuddy_history"],
  ["qwen", "千问工作台", "qwen_history"],
  ["gemini_cli", "Gemini CLI", "gemini_history"],
  ["orca", "Orca", "orca"],
].map(([key, title, native]) => ({
  key,
  title,
  native,
  scope: key === "grok" ? "默认每天 09:00" : "只读本机研究问答",
}));
const files = [
  "CodeBuddy",
  "OpenCode",
  ...Array.from({ length: 22 }, (_, i) => "网页工具" + i),
].map((title, i) => ({
  key: "web" + i,
  title,
  native: null,
  scope: "选择导出文件",
}));
const view = discoveryView.parse({
  apps: [...apps, ...files],
  version: 2,
  scan_locations: ["system", "personal", "commands"],
  scanned_at: 100,
  partial: false,
  dismissed: false,
  scan_enabled: true,
});
const empty = {
  ...view,
  version: 1,
  apps: [],
  scan_locations: [],
  scanned_at: 0,
  scan_enabled: false,
};
const id = (n: number) => n.toString(16).padStart(32, "0");
const job: Run = {
  id: id(2),
  source_id: id(1),
  created_at: 100,
  state: "queued",
  started_at: null,
  finished_at: null,
  reason: "",
  message: "",
  stats: {
    checked: 0,
    added: 0,
    updated: 0,
    duplicates: 0,
    missing: 0,
    filtered: 0,
    ignored: 0,
    removed: 0,
    failed: 0,
    issues: [],
  },
};
const row = source.parse({
  id: id(1),
  label: "虚构日报",
  app_key: "grok",
  kind: "grok_daily",
  location: "",
  version: 1,
  project_id: null,
  automatic: false,
  enabled: true,
  schedule: { mode: "manual" },
  next_collection_at: null,
  last_attempt: 100,
  last_success: null,
  recent: job,
});
const choice = { app: "grok", mode: "native" as const };
const once = { ...row, recent: job };
function mock(value: unknown) {
  const fetcher = vi.fn<(url: string, opts: RequestInit) => Promise<Response>>(
    async () => Response.json(value),
  );
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}

it("preserves the server decision and never synthesizes a first-use marker", () => {
  expect(
    workspaceSchema.parse({ demonstration: false, discovery_enabled: true }),
  ).not.toHaveProperty("first_use");
  expect(
    workspaceSchema.parse({
      demonstration: false,
      discovery_enabled: true,
      first_use: true,
    }).first_use,
  ).toBe(true);
  expect(
    workspaceSchema.safeParse({ demonstration: false, first_use: 1 }).success,
  ).toBe(false);
});

it("partitions large, compact, empty, partial and file-only inventories without guessing intent", () => {
  expect(inventory(view, []).available).toHaveLength(8);
  expect(inventory(view, []).files).toHaveLength(24);
  expect(inventory(view, []).large).toBe(true);
  expect(inventory({ ...view, apps: view.apps.slice(0, 6) }, []).large).toBe(
    false,
  );
  expect(
    inventory({ ...view, apps: view.apps.slice(8) }, []).available,
  ).toEqual([]);
  expect(inventory({ ...view, scan_enabled: false }, []).files).toEqual([]);
  expect(inventory(empty, []).available).toEqual([]);
  expect(
    inventory({ ...view, partial: true }, [{ ...row, enabled: false }])
      .existing,
  ).toBe(1);
  expect(inventory(view, [row]).available.some((a) => a.key === "grok")).toBe(
    false,
  );
  expect(scopeFor(view.apps[3])).not.toContain("09:00");
  expect(scopeFor(view.apps[3])).toContain("不含普通聊天");
});

it("all 256 selection states keep out-of-search items and exclude file imports", () => {
  const hits = inventory(view, [], "   cOde ");
  expect(hits.visible.map((c) => c.key)).toEqual(["claude", "codex"]);
  expect(hits.imports.map((c) => c.title)).toEqual(["CodeBuddy", "OpenCode"]);
  expect(toggleMatches(["deepseek"], hits.visible)).toEqual([
    "deepseek",
    "claude",
    "codex",
  ]);
  for (let mask = 0; mask < 256; mask++) {
    const previous = apps
      .filter((_, idx) => mask & (1 << idx))
      .map((a) => a.key);
    const after = toggleMatches(previous, [...hits.visible, ...hits.imports]);
    expect(after.filter((a) => !["codex", "claude"].includes(a))).toEqual(
      previous.filter((a) => !["codex", "claude"].includes(a)),
    );
    expect(after.filter((a) => ["codex", "claude"].includes(a))).toHaveLength(
      (mask & 3) === 3 ? 0 : 2,
    );
    expect(toggleMatches(previous, [])).toEqual(previous);
    if (!mask) continue;
    const data = onceRequest(
      view,
      previous.map((app) => ({ app, mode: "native" })),
    );
    expect(data).toEqual({
      version: 2,
      confirm: true,
      run_once: true,
      choices: previous.map((app) => ({
        app,
        mode: "native",
        schedule: { mode: "manual" },
      })),
    });
  }
});

it("cannot turn a stale listing, export or empty set into local history access", () => {
  for (const choices of [
    [],
    [choice, choice],
    [{ ...choice, app: "web0" }],
    [{ ...choice, app: "unknown" }],
  ]) {
    expect(() => onceRequest(view, choices)).toThrow();
  }
  expect(() =>
    onceRequest({ ...view, scan_enabled: false }, [choice]),
  ).toThrow();
  expect(
    onceRequest(empty, [
      {
        mode: "ai_file",
        app: "other",
        name: "导出文件",
        location: "/fiction/a.json",
      },
    ]).choices[0].schedule.mode,
  ).toBe("manual");
});

it("validates discovery scope, refuses a widened receipt and only rescans previously allowed locations", async () => {
  const f = mock(view);
  await expect(scanApps(empty, ["personal"])).rejects.toMatchObject({
    code: "stale",
  });
  expect(f.mock.calls[0][0]).toBe("/api/v1/desk/discovery/scan");
  expect(JSON.parse(String(f.mock.calls[0][1].body))).toEqual({
    version: 1,
    confirm: true,
    enabled: true,
    locations: ["personal"],
  });
  const r = mock({ ...view, version: 3 });
  await scanApps(view, view.scan_locations);
  expect(r.mock.calls[0][0]).toBe("/api/v1/desk/discovery/rescan");
  expect(JSON.parse(String(r.mock.calls[0][1].body))).toEqual({
    version: 2,
    confirm: true,
  });
  const skipped = mock({ ...empty, dismissed: true, version: 2 });
  await skipIntro(empty);
  expect(skipped).toHaveBeenCalledTimes(1);
  expect(skipped.mock.calls[0][1].method).toBe("PATCH");
});

it("posts one validated batch and never falls back to an automatic connection", async () => {
  const f = mock({ sources: [row], version: 3 });
  await expect(collectOnce(view, [choice])).resolves.toEqual([row]);
  expect(f).toHaveBeenCalledTimes(1);
  expect(f.mock.calls[0][0]).toBe("/api/v1/desk/discovery/connect");
  expect(JSON.parse(String(f.mock.calls[0][1].body))).toEqual(
    onceRequest(view, [choice]),
  );
  const stale = mock({ sources: [{ ...row, recent: null }], version: 3 });
  await expect(collectOnce(view, [choice])).rejects.toMatchObject({
    code: "stale",
  });
  expect(stale).toHaveBeenCalledTimes(1);
});

it("rejects unconfirmed frequency, identity, duplicate and version changes", () => {
  const wrong: Partial<Source>[] = [
    { automatic: true },
    { enabled: false },
    { kind: "ai_file" },
    { app_key: "orca" },
    { recent: null },
    { next_collection_at: 200 },
    { schedule: null },
    { recent: { ...job, source_id: id(51) } },
  ];
  for (const diff of wrong)
    expect(() =>
      confirmedSources(view, [choice], {
        sources: [{ ...row, ...diff }],
        version: 3,
      }),
    ).toThrow();
  expect(() =>
    confirmedSources(view, [choice], { sources: [row], version: 4 }),
  ).toThrow();
  expect(() =>
    confirmedSources(view, [choice], { sources: [row, row], version: 3 }),
  ).toThrow();
});

it("keeps successful, missing, partial, empty and paused outcomes distinct", () => {
  const done = { ...job, state: "done" as const };
  expect(resultText(job)).toBe("等待收录");
  expect(resultText(done)).toBe("未发现新资料");
  expect(
    resultText({
      ...done,
      state: "failed",
      stats: { ...job.stats, issues: ["missing_history"] },
    }),
  ).toContain("没有找到可读记录");
  expect(
    resultText({
      ...done,
      state: "partial",
      stats: { ...job.stats, added: 4 },
    }),
  ).toBe("新增 4 条，部分待核对");
  expect(resultText({ ...done, stats: { ...job.stats, updated: 3 } })).toBe(
    "更新 3 条",
  );
  expect(canRetry(done)).toBe(false);
  expect(canRetry({ ...job, state: "paused" })).toBe(false);
});

it("read and retry requests are scoped to the original job and grant", async () => {
  const f = mock({ ...job, source_id: id(789) });
  await expect(
    readReceipt(once, new AbortController().signal),
  ).rejects.toThrow();
  expect(f.mock.calls[0][0]).toBe("/api/v1/desk/sync-runs/" + job.id);
  const retry = mock({ ...job, id: id(78) });
  await expect(retrySource(once)).rejects.toThrow();
  const updated = await retrySource({
    ...once,
    recent: { ...job, state: "failed" },
  });
  expect(updated.recent.id).toBe(id(78));
  expect(retry).toHaveBeenCalledTimes(1);
  expect(retry.mock.calls[0][0]).toBe(
    "/api/v1/desk/sources/" + once.id + "/sync",
  );
  expect(JSON.parse(String(retry.mock.calls[0][1].body))).toEqual({
    version: 1,
    confirm: true,
  });
});

it("remains on the local desktop route table", () => {
  for (const [method, path] of [
    ["GET", "discovery"],
    ["PATCH", "discovery"],
    ["PUT", "discovery/scan"],
    ["POST", "discovery/connect"],
    ["GET", "sync-runs/" + job.id],
    ["POST", "sources/" + row.id + "/sync"],
  ]) {
    expect(allowed("/api/v1/desk/" + path, method, new URLSearchParams())).toBe(
      true,
    );
    expect(
      allowed("/api/v1/phone/" + path, method, new URLSearchParams()),
    ).toBe(false);
  }
});

it("checks the actual local file against the reviewed choice", () => {
  const pick = {
    app: "other",
    mode: "ai_file" as const,
    name: "手动添加",
    location: "/example/a.md",
  };
  const saved = {
    ...row,
    kind: pick.mode,
    app_key: "other",
    location: pick.location,
  };
  expect(
    confirmedSources(view, [pick], { sources: [saved], version: 3 }),
  ).toHaveLength(1);
  expect(() =>
    confirmedSources(view, [pick], {
      sources: [{ ...saved, location: "/example/b.md" }],
      version: 3,
    }),
  ).toThrow();
});

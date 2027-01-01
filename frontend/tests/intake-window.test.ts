// @vitest-environment node
// Request/receipt contracts only. Synthetic IDs, no file picker, clock change or live services.
import { afterEach, expect, it, vi } from "vitest";
import { iso } from "@/lib/calendar";
import {
  adjacentMonth,
  bounds,
  chooseDay,
  firstWeek,
  intakeChoice,
  intakeReceipt,
  matchesWindow,
  monthDays,
  rangeText,
  receiptNotes,
  receiptText,
  retryWindow,
  sameWindow,
  type IntakeChoice,
} from "@/lib/intake-window";
import {
  canBackfill,
  collectOnce,
  confirmedSources,
  onceRequest,
  readReceipt,
  retrySource,
  syncSource,
  type Choice,
} from "@/lib/first-use";
import { discoveryView, run, source, type Source } from "@/lib/operations";
import { allowed } from "@/lib/gateway";

const stamp = Date.parse("2026-12-31T09:00:00+08:00");
const today = "2026-12-31";
const week = firstWeek(today);
const month = { mode: "last_30_days", anchor_date: today } as const;
const all = { mode: "all", anchor_date: today } as const;
const single = {
  mode: "custom",
  anchor_date: today,
  start_date: "2026-11-30",
  end_date: "2026-11-30",
} as const;
const view = discoveryView.parse({
  version: 2,
  scanned_at: stamp,
  scan_enabled: true,
  scan_locations: ["system"],
  partial: false,
  dismissed: false,
  apps: [
    { key: "grok", title: "虚构应用", native: "grok_daily", scope: "只读日报" },
    { key: "kimi", title: "虚构导出", native: null, scope: "仅所选文件" },
  ],
});
const choices: Choice[] = [
  { app: "grok", mode: "native" },
  { app: "kimi", mode: "ai_file", location: "/sample/示例.json" },
];
function receipt(choice: IntakeChoice) {
  const { from, to } = bounds(choice);
  return intakeReceipt.parse({
    mode: choice.mode,
    start_date: from,
    end_date: to,
    as_of: stamp,
    timezone: "Asia/Shanghai",
    limited_by_grant: false,
    resumed: false,
    outside: 0,
    undated: 0,
    answers_withheld: 0,
  });
}
function row(choice: IntakeChoice = week, index = 0) {
  const id = (index + 1).toString().repeat(32);
  const recent = run.parse({
    state: "queued",
    id: (index + 3).toString().repeat(32),
    source_id: id,
    reason: "",
    message: "",
    created_at: stamp,
    started_at: null,
    finished_at: null,
    window: receipt(choice),
    stats: {
      checked: 0,
      added: 0,
      updated: 0,
      duplicates: 0,
      filtered: 0,
      missing: 0,
      ignored: 0,
      removed: 0,
      failed: 0,
      issues: [],
    },
  });
  const item = source.parse({
    id,
    label: "样本",
    kind: index ? "ai_file" : "grok_daily",
    app_key: index ? "kimi" : "grok",
    project_id: null,
    version: 1,
    enabled: true,
    automatic: false,
    location: index ? "/sample/示例.json" : "",
    next_collection_at: null,
    last_attempt: stamp,
    last_success: null,
    schedule: { mode: "manual" },
    recent,
  });
  return { ...item, recent };
}
function reply(value: unknown, status = 200) {
  const f = vi.fn<(url: string, options: RequestInit) => Promise<Response>>(
    async () => Response.json(value, { status }),
  );
  vi.stubGlobal("fetch", f);
  vi.stubGlobal("location", { pathname: "/today" });
  return f;
}
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("anchors the default to Shanghai midnight and includes both endpoints", () => {
  expect(iso(Date.parse("2026-12-31T15:59:59.999Z"))).toBe(today);
  expect(iso(Date.parse("2026-12-31T16:00:00Z"))).toBe("2027-01-01");
  expect(week).toEqual({ mode: "last_7_days", anchor_date: today });
  expect(bounds(week)).toEqual({ from: "2026-12-25", to: today });
  expect(bounds(month)).toEqual({ from: "2026-12-02", to: today });
  expect(bounds(all)).toEqual({ from: null, to: today });
  expect(bounds(firstWeek("2027-01-02")).from).toBe("2026-12-27");
  expect(bounds({ ...month, anchor_date: "2024-03-01" }).from).toBe(
    "2024-02-01",
  );
  expect(rangeText("2026-12-30", "2027-01-03")).toBe(
    "2026 年 12 月 30 日至 2027 年 1 月 3 日",
  );
});

it("supports Monday-first leap and six-row months and year changes", () => {
  expect(monthDays("2024-02").filter(Boolean)).toHaveLength(29);
  expect(monthDays("2025-02").at(-1)).toBe("2025-02-28");
  expect(monthDays("2026-12").slice(0, 3)).toEqual([
    "",
    "2026-12-01",
    "2026-12-02",
  ]);
  expect(monthDays("2026-11")).toHaveLength(36);
  expect(adjacentMonth("2027-01", -1)).toBe("2026-12");
  expect(adjacentMonth("2026-12", 1)).toBe("2027-01");
});

it("requires both dates, accepts the same day twice and orders reverse picks across months", () => {
  const dates = [...monthDays("2026-11"), ...monthDays("2026-12")].filter(
    Boolean,
  );
  for (const a of dates) {
    const start = chooseDay(week, a);
    expect(intakeChoice.safeParse(start).success).toBe(false);
    for (const b of dates) {
      const both = chooseDay(start, b);
      if (
        both.start_date !== (a < b ? a : b) ||
        both.end_date !== (a < b ? b : a) ||
        !intakeChoice.safeParse(both).success
      )
        throw Error("invalid dates " + a + " " + b);
    }
  }
  expect(chooseDay(single, "2026-12-20")).toEqual({
    anchor_date: today,
    mode: "custom",
    start_date: "2026-12-20",
  });
  expect(chooseDay(week, "2027-01-01")).toBe(week);
});

it.each([
  { ...week, start_date: "2026-12-25" },
  { ...single, start_date: "2026-11-31" },
  { ...single, end_date: "2026-11-20" },
  { ...single, end_date: "2027-01-01" },
  { ...single, end_date: undefined },
  { ...all, anchor_date: undefined },
  { ...week, mode: "weekly" },
  { ...single, anchor_date: "2026-12-31T00:00:00Z" },
])("never posts or widens an invalid range %#", async (value) => {
  const f = reply(null);
  await expect(
    collectOnce(view, choices, value as IntakeChoice),
  ).rejects.toThrow();
  expect(f).not.toHaveBeenCalled();
});

it.each([week, month, all, single])(
  "sends $mode once per batch and checks the real receipt order and scope",
  async (choice) => {
    const rows = [row(choice), row(choice, 1)];
    const f = reply({ version: 3, sources: [...rows].reverse() }, 201);
    expect(await collectOnce(view, choices, choice)).toEqual(rows);
    expect(f).toHaveBeenCalledTimes(1);
    const [url, init] = f.mock.calls[0];
    expect(allowed(url, "POST", new URLSearchParams())).toBe(true);
    expect(url).toBe("/api/v1/desk/discovery/connect");
    expect(JSON.parse(String(init.body))).toEqual({
      confirm: true,
      run_once: true,
      version: 2,
      window: choice,
      choices: choices.map((c) => ({ ...c, schedule: { mode: "manual" } })),
    });
  },
);

it("allows an explicit file, folder or export without granting a local app", () => {
  for (const mode of ["ai_file", "ai_folder"] as const) {
    const requested = onceRequest(
      { ...view, apps: [], scan_enabled: false, scanned_at: 0 },
      [{ app: "other", mode, name: "样本", location: "/sample/x" }],
      month,
    );
    expect(requested.window).toEqual(month);
    expect(requested.choices).toEqual([
      {
        app: "other",
        mode,
        name: "样本",
        location: "/sample/x",
        schedule: { mode: "manual" },
      },
    ]);
  }
});
it("rejects a missing, wider, resumed, truncated, or inconsistent initial receipt without fallback", async () => {
  const first = row(),
    second = row(week, 1);
  for (const bad of [
    null,
    undefined,
    receipt(all),
    { ...receipt(week), start_date: "2026-12-24" },
    { ...receipt(week), end_date: "2026-12-30" },
    { ...receipt(week), resumed: true },
    { ...receipt(week), limited_by_grant: true, start_date: "2026-12-29" },
  ]) {
    const wrong = { ...first, recent: { ...first.recent, window: bad } };
    const f = reply({ sources: [wrong, second], version: 3 });
    await expect(collectOnce(view, choices, week)).rejects.toMatchObject({
      code: "stale",
    });
    expect(f).toHaveBeenCalledTimes(1);
  }
  const later = {
    ...second,
    recent: {
      ...second.recent,
      created_at: stamp + 5,
      window: { ...receipt(week), as_of: stamp + 5 },
    },
  };
  expect(() =>
    confirmedSources(
      view,
      choices,
      { version: 3, sources: [first, later] },
      week,
    ),
  ).toThrow();
});
it("validates the returned task, cutoff and scope while allowing new counters", async () => {
  const item = row(),
    older = receipt(week);
  const counted = { ...older, outside: 4, undated: 2, answers_withheld: 1 };
  expect(sameWindow(older, counted)).toBe(true);
  expect(receiptNotes(counted)).toContain("4 条不在");
  expect(receiptNotes(counted)).toContain("2 条日期不明");
  expect(receiptNotes(counted)).toContain("1 条回答");
  const signal = new AbortController().signal;
  reply({ ...item.recent, window: counted });
  expect((await readReceipt(item, signal)).recent.window).toEqual(counted);
  for (const fields of [
    { window: null },
    { window: { ...older, as_of: stamp - 1 } },
    { window: receipt(all) },
    { source_id: "e".repeat(32) },
    { id: "a".repeat(32) },
    { created_at: stamp + 1 },
  ]) {
    reply({ ...item.recent, ...fields });
    await expect(readReceipt(item, signal)).rejects.toMatchObject({
      code: "stale",
    });
  }
});
it("only an existing grant can shorten the requested period, and says so", () => {
  const limited = {
    ...receipt(all),
    limited_by_grant: true,
    start_date: "2026-12-29",
  };
  const j = { created_at: stamp, window: limited };
  expect(matchesWindow(all, j, false)).toBe(true);
  expect(matchesWindow(all, j, true)).toBe(false);
  expect(receiptText(limited)).toContain("已按授权范围缩短");
  expect(
    matchesWindow(
      week,
      {
        ...j,
        window: { ...limited, mode: week.mode, start_date: "2026-12-01" },
      },
      false,
    ),
  ).toBe(false);
  expect(intakeReceipt.safeParse({ ...limited, timezone: "UTC" }).success).toBe(
    false,
  );
  expect(intakeReceipt.safeParse({ ...limited, undated: -1 }).success).toBe(
    false,
  );
});
it("never treats active, paused, revoked, chat cache or progress grants as dated reads", async () => {
  const paused = { ...row(), recent: null };
  const f = reply(null);
  for (const input of [
    row(),
    { ...paused, enabled: false },
    { ...paused, profile_access: "revoked" as const },
    ...(["grok", "progress_file", "progress_drop"] as const).map((kind) => ({
      ...paused,
      kind,
    })),
  ]) {
    expect(canBackfill(input)).toBe(false);
    await expect(syncSource(input, month)).rejects.toThrow();
  }
  expect(f).not.toHaveBeenCalled();
  for (const kind of [
    "orca",
    "grok_daily",
    "grok_folder",
    "grok_file",
    "reports",
    "ai_folder",
    "ai_file",
    "codex_history",
  ] as const) {
    expect(canBackfill({ ...paused, kind })).toBe(true);
  }
});

it("keeps an existing source's regular sync independent of backfill including running plans", async () => {
  const item: Source = {
    ...row(),
    automatic: true,
    schedule: { mode: "interval", hours: 4 },
    recent: null,
  };
  const dated = reply(row(month).recent);
  await syncSource(item, month);
  expect(dated.mock.calls[0][0]).toBe(
    "/api/v1/desk/sources/" + item.id + "/sync",
  );
  expect(JSON.parse(String(dated.mock.calls[0][1].body))).toEqual({
    version: 1,
    confirm: true,
    window: month,
  });
  const normal = reply({ ...row().recent, window: undefined });
  await syncSource(item);
  expect(JSON.parse(String(normal.mock.calls[0][1].body))).toEqual({
    version: 1,
    confirm: true,
  });
  expect(item.schedule).toEqual({ mode: "interval", hours: 4 });
});
it("retries one source with exactly its original dates, even across midnight", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(stamp);
  const item = row();
  const failed = {
    ...item,
    recent: { ...item.recent, state: "failed" as const },
  };
  const resumed = { ...receipt(week), resumed: true };
  const f = reply({
    ...item.recent,
    id: "6".repeat(32),
    created_at: stamp + 1,
    window: resumed,
  });
  expect((await retrySource(failed)).recent.window?.resumed).toBe(true);
  expect(JSON.parse(String(f.mock.calls[0][1].body))).toEqual({
    version: 1,
    confirm: true,
    window: week,
  });
  const next = stamp + 86400000;
  vi.setSystemTime(next);
  const fixed = {
    mode: "custom",
    start_date: "2026-12-25",
    end_date: today,
    anchor_date: "2027-01-01",
  };
  const g = reply({
    ...item.recent,
    id: "7".repeat(32),
    created_at: next,
    window: { ...receipt(week), mode: "custom", as_of: next },
  });
  await retrySource(failed);
  expect(JSON.parse(String(g.mock.calls[0][1].body)).window).toEqual(fixed);
  expect(retryWindow(receipt(all), fixed.anchor_date)).toBeNull();
  await expect(
    retrySource({
      ...failed,
      recent: { ...failed.recent, window: receipt(all) },
    }),
  ).rejects.toMatchObject({ code: "date_changed" });
  expect(g).toHaveBeenCalledTimes(1);
});
it.each([
  ["date_changed", 409],
  ["outside_grant", 409],
  ["invalid_date", 422],
])("shows %s without unscoped retries", async (code, status) => {
  const f = reply({ error: { code, message: "测试消息不应直接展示" } }, status);
  await expect(collectOnce(view, choices, week)).rejects.toMatchObject({
    code,
    status,
    explicitCode: true,
  });
  expect(f).toHaveBeenCalledTimes(1);
});

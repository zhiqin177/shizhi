import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SourceGroup } from "@/components/settings/sources";
import { allowed, gateway } from "@/lib/gateway";
import { bodyLimit } from "@/lib/management";
import { source, type Source } from "@/lib/operations";
import type { NamedPlan } from "@/lib/project-daily";
import type { Tool, Plan } from "@/lib/tool-access";
import {
  dailyPlan,
  sourceTarget,
  projectTarget,
  type Target,
} from "@/lib/settings-schedules";
import {
  category,
  currentPlan,
  grouped,
  previewGroup,
  saveGroup,
  selectionKey,
} from "@/lib/settings-schedules-group";

const page = vi.hoisted(() => ({
  sources: [] as Target[],
  roots: [] as NamedPlan[],
  remind: "on",
}));
vi.mock("@/components/use-work", () => ({
  useAction: () => ({ busy: false, disabled: false }),
  useRead: (key: string) => ({
    data: key === "settings:schedules" ? page.sources : { roots: page.roots },
  }),
}));
vi.mock("@/lib/history-visibility", () => ({
  useReadingOption: () => page.remind,
}));
vi.mock("@/components/project-start", () => ({ ProjectSetup: () => null }));
vi.mock("@/components/work", () => ({ ReadState: () => null }));

const id = (n: number) => n.toString(16).padStart(32, "0");
const fixed = dailyPlan(["09:00"]);
const manual: Plan = { mode: "manual" };
const path = "settings/source-schedules";
const projects = "reading/project-index/daily/group";
const wire = "source.schedules.v1";
const stamp = Date.parse("2026-12-31T22:39:00+08:00");

function grant(n: number, changes: Partial<Source> = {}): Source {
  return source.parse({
    id: id(n),
    label: "虚构来源" + n,
    kind: "orca",
    version: 7,
    enabled: true,
    automatic: false,
    location: "仅模拟",
    profile_access: null,
    project_id: null,
    last_success: null,
    last_attempt: null,
    recent: null,
    ...changes,
  });
}
const recent = (n: number, missing: number) => ({
  id: id(50 + n),
  source_id: id(n),
  state: missing > 10 ? ("partial" as const) : ("done" as const),
  created_at: stamp - 1000,
  started_at: stamp - 500,
  finished_at: stamp,
  stats: {
    checked: 20,
    added: 1,
    updated: 0,
    duplicates: 0,
    filtered: 0,
    missing,
    removed: 0,
    ignored: 0,
    failed: 0,
    issues: [],
  },
  reason: "",
  message: "",
});
const six = [
  "codex_history",
  "deepseek_history",
  "workbuddy_history",
  "claude_history",
  "qwen_history",
  "orca",
] as const;
const example = six.map((kind, n) =>
  sourceTarget(
    grant(n, { kind, recent: recent(n, [13, 15, 0, 8, 0, 225][n]) }),
  ),
);
const workspace = (n: number): NamedPlan => ({
  id: id(n),
  version: 2,
  name: "临时工作区" + n,
  overlap: false,
  at: null,
  mode: "manual",
  next_check: null,
  checked_at: stamp,
  attempted_at: stamp,
  issue: null,
  pending_count: 1,
  activities: [],
});
function html() {
  const noop = () => {};
  return renderToStaticMarkup(
    <SourceGroup
      manage={noop}
      access={noop}
      add={noop}
      manual={noop}
      report={noop}
    />,
  );
}
afterEach(() => {
  vi.unstubAllGlobals();
  page.sources = [];
  page.roots = [];
  page.remind = "on";
});

describe("Same-type schedules · production settings markup", () => {
  it("renders one plan per content type and keeps missing answers separate from news", () => {
    page.sources = [
      ...example,
      sourceTarget(grant(8, { kind: "grok_daily", recent: recent(8, 3) })),
    ];
    const output = html();
    expect(output.match(/研究问答同步计划/g)).toHaveLength(1);
    expect(output).toContain("6 个来源");
    expect(output).toContain("待补回答 261 条");
    expect(output).toContain("每日资讯同步计划");
    expect(output.match(/研究问答 · 来源明细/g)).toHaveLength(1);
    expect(output.match(/每日资讯 · 来源明细/g)).toHaveLength(1);
    expect(output).toContain("缺段 3 条");
    expect(output).toContain("添加项目");
    expect(output).not.toContain("虚构来源0");
    page.remind = "off";
    expect(html()).not.toMatch(/待补回答|缺段/);
  });
  it("keeps reports, project files and project checks distinct, even with dozens of sources", () => {
    const types = [
      "orca_export",
      "grok_export",
      "ai_file",
      "ai_folder",
      "gemini_history",
      "reports",
      "grok_folder",
      "grok_file",
      "progress_drop",
      "progress_file",
    ] as const;
    page.sources = Array.from({ length: 70 }, (_, i) =>
      sourceTarget(grant(i, { kind: types[i % types.length] })),
    );
    page.roots = [workspace(90), workspace(91)];
    expect(
      grouped(page.sources).map((rows) => [category(rows[0]), rows.length]),
    ).toEqual([
      ["questions", 35],
      ["news", 14],
      ["reports", 7],
      ["progress", 14],
    ]);
    const output = html();
    expect(output.match(/同步计划/g)).toHaveLength(5);
    expect(output).toContain("2 个工作区");
    expect(output).toContain("2 个新项目待确认");
    expect(output).not.toContain("添加项目");
  });
  it("never changes a plan while displaying mixed schedules, revoked grants or in-flight jobs", () => {
    const send = vi.fn();
    vi.stubGlobal("fetch", send);
    const legacy = sourceTarget(grant(6, { automatic: true }));
    const paused = sourceTarget(grant(4, { enabled: false }));
    const revoked = sourceTarget(
      grant(5, { enabled: false, profile_access: "revoked" }),
    );
    page.sources = [legacy, paused, revoked, example[0]];
    expect(html()).toContain("频率不一");
    expect(html()).toContain("2 个未参与");
    expect(currentPlan([legacy, paused])).toMatchObject({
      label: "原有自动计划",
      plan: null,
    });
    expect(currentPlan([example[0], revoked]).label).toBe("手动");
    page.sources = [
      ...example,
      sourceTarget(
        grant(9, {
          recent: { ...recent(9, 0), state: "running", finished_at: null },
        }),
      ),
    ];
    expect(html()).toContain("正在同步 · 刷新");
    expect(send).not.toHaveBeenCalled();
  });
});

const ack = (n: number, plan: Plan = fixed, version = 8) => ({
  id: id(n),
  version,
  schedule: plan,
  next_collection_at: plan.mode === "manual" ? null : stamp + 60_000,
  profile_version: null,
});
const group = (rows: Target[]) => rows.map((row) => ({ row, plan: fixed }));
const reply = (items: unknown[]) => ({
  schema_version: wire,
  category: "questions",
  items,
});

describe("One bounded schedule request for the exact grants, one checked receipt", () => {
  it("writes a single request for six sources, preserves identity and supports undo by saved version", async () => {
    const requests: unknown[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      expect(url).toBe("/api/v1/desk/" + path);
      expect(init.method).toBe("POST");
      requests.push(JSON.parse(String(init.body)));
      return Response.json(
        reply(
          example.map((_, n) =>
            requests.length === 1 ? ack(n) : ack(n, manual, 9),
          ),
        ),
      );
    });
    const saved = await saveGroup(group(example), false);
    expect(requests).toEqual([
      {
        schema_version: wire,
        category: "questions",
        confirm: true,
        items: six.map((_, n) => ({ id: id(n), version: 7, schedule: fixed })),
      },
    ]);
    expect(currentPlan(saved).label).toBe("每天 09:00");
    expect(selectionKey(saved)).not.toEqual(selectionKey(example));
    const undone = await saveGroup(
      saved.map((row, n) => ({ row, plan: example[n].plan })),
      false,
    );
    expect(currentPlan(undone).label).toBe("手动");
    expect(requests).toHaveLength(2);
  });

  it.each(
    [
      [ack(0)],
      [ack(1), ack(0)],
      [ack(0), ack(0)],
      [ack(0), ack(1, manual)],
      [ack(0), ack(1, fixed, 7)],
      [ack(0), { ...ack(1), next_collection_at: null }],
      [ack(0), { ...ack(1), profile_version: 4 }],
    ].map((items) => ({ items })),
  )(
    "rejects incomplete, swapped, mismatched or stale receipts ($#)",
    async ({ items }) => {
      vi.stubGlobal("fetch", async () => Response.json(reply(items)));
      await expect(
        saveGroup(group(example.slice(0, 2)), false),
      ).rejects.toMatchObject({ code: "stale" });
    },
  );

  it("cannot reschedule paused, detached, busy, mixed or duplicate sources", async () => {
    const send = vi.fn();
    vi.stubGlobal("fetch", send);
    for (const other of [
      example[0],
      sourceTarget(grant(7, { enabled: false })),
      sourceTarget(grant(8, { profile_access: "revoked", enabled: false })),
      sourceTarget(grant(9, { profile_access: "granted", schedule: manual })),
      sourceTarget(grant(10, { kind: "grok_daily" })),
      sourceTarget(
        grant(11, { recent: { ...recent(11, 0), state: "queued" } }),
      ),
    ]) {
      await expect(
        saveGroup(group([example[0], other]), false),
      ).rejects.toMatchObject({ code: "stale" });
    }
    expect(send).not.toHaveBeenCalled();
  });

  it("requires the correct access preview for each changed profile and never writes grants or paths", async () => {
    const tool: Tool = {
      schema_version: "app.profile.v1",
      id: id(40),
      version: 4,
      app: null,
      name: "临时工具",
      scope: "限虚构文件",
      purpose: "research",
      schedule: manual,
      readable: true,
      collecting: true,
      source_id: id(4),
      source_version: 7,
      project_id: null,
    };
    const profile = sourceTarget(
      grant(4, {
        kind: "ai_file",
        schedule: manual,
        profile_access: "granted",
      }),
      tool,
    );
    const input = group([example[0], profile]);
    const proof = {
      profile_id: tool.id,
      version: 4,
      preview_id: "5".repeat(64),
    };
    const send = vi.fn(async (url: string, init: RequestInit) => {
      if (url.endsWith("/access/preview"))
        return Response.json({
          ...proof,
          schema_version: "app.access.v1",
          name: tool.name,
          purpose: tool.purpose,
          scope: tool.scope,
          schedule: fixed,
          action: "schedule",
          target: "虚构文件",
          project: null,
          impact: "核对计划",
        });
      expect(JSON.parse(String(init.body)).items).toEqual([
        { id: id(0), version: 7, schedule: fixed },
        { id: id(4), version: 7, schedule: fixed, proof },
      ]);
      return Response.json(reply([ack(0), { ...ack(4), profile_version: 5 }]));
    });
    vi.stubGlobal("fetch", send);
    await expect(saveGroup(input, false)).rejects.toMatchObject({
      code: "stale",
    });
    const checked = await previewGroup(input);
    expect(send).toHaveBeenCalledTimes(1);
    const saved = await saveGroup(checked, false);
    expect(send).toHaveBeenCalledTimes(2);
    expect(saved[1]).toMatchObject({
      tool: { version: 5, source_version: 8, schedule: fixed },
      entry: { version: 8, schedule: fixed },
      blocked: undefined,
    });
  });

  it("joins workspace receipts by ID and restores only the matching old mode", async () => {
    const w1 = workspace(10);
    const w2 = {
      ...workspace(11),
      mode: "interval" as const,
      next_check: stamp + 1,
    };
    const roots = [w1, w2].map(projectTarget);
    const after = [w1, w2].map((r) => ({
      ...r,
      version: 3,
      mode: "daily",
      at: "09:00",
      next_check: stamp + 10,
    }));
    const paths: string[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      paths.push(url);
      const { items } = JSON.parse(String(init.body));
      expect(items.map((x: { at: string | null }) => x.at)).toEqual(
        paths.length === 1 ? ["09:00", "09:00"] : [null, "interval"],
      );
      const next =
        paths.length === 1
          ? after
          : [w1, w2].map((r) => ({ ...r, version: 4 }));
      return Response.json({
        roots: next
          .slice()
          .reverse()
          .map(({ name, overlap, ...r }) => {
            expect(name).toBeTruthy();
            expect(overlap).toBe(false);
            return r;
          }),
        new_entry_ids: [],
      });
    });
    const saved = await saveGroup(group(roots), false);
    expect(currentPlan(saved).label).toBe("每天 09:00");
    const restored = await saveGroup(
      saved.map((row, i) => ({ row, plan: roots[i].plan })),
      false,
    );
    expect(currentPlan(restored).label).toBe("频率不一");
    expect(paths).toEqual(Array(2).fill("/api/v1/desk/" + projects));
  });

  it.each([path, projects])(
    "only allows the exact desktop group POST at %s",
    async (name) => {
      const route = "/api/v1/desk/" + name;
      const q = new URLSearchParams();
      expect(allowed(route, "POST", q)).toBe(true);
      expect(
        allowed(route, "POST", new URLSearchParams("owner_id=foreign")),
      ).toBe(false);
      for (const method of ["GET", "PATCH", "PUT", "DELETE"])
        expect(allowed(route, method, q)).toBe(false);
      for (const namespace of ["journal/", "phone/", ""])
        expect(allowed("/api/v1/" + namespace + name, "POST", q)).toBe(false);
      expect(bodyLimit(name, "POST")).toBe(name === path ? 65_536 : 8192);
      const host = "127.0.0.1:46123",
        origin = "http://" + host;
      for (const flags of [
        { demo: true },
        { demo: false, development: true },
      ]) {
        const response = await gateway(
          new Request(origin + route, {
            method: "POST",
            headers: { host, origin },
          }),
          flags,
        );
        expect(response.status).toBe(403);
      }
    },
  );
});

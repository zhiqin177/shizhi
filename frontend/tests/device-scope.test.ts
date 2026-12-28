// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import {
  approvalsSchema,
  confirmCard,
  getDeviceScope,
  previewCard,
  progressCard,
  progressPreview,
  saveOptions,
  scopeSchema,
  summaryPreview,
  withdraw,
  type DeviceScope,
  type ProgressCard,
} from "@/lib/device-scope";
import { allowed } from "@/lib/gateway";
import { portfolio, timeline } from "@/lib/project-reading";
import { library } from "@/lib/operations";

const deviceId = "a".repeat(32);
const id = "b".repeat(32);
const other = "c".repeat(32);
const slot = "d".repeat(32);
const preview_id = "e".repeat(64);
const version = 4;
const root = "/api/v1/journal/phones/" + deviceId + "/scope";
const scope = {
  schema_version: "phone.scope.v1" as const,
  public_news: true,
  research: true,
  projects: true,
  legacy: false,
  version,
  summaries: [],
};
const current: DeviceScope = { ...scope, deviceId, items: [] };
const selected = {
  kind: "projects" as const,
  id,
  version: 2,
  intro_version: 5,
  scope_versions: { progress: "2".repeat(64), due: "3".repeat(64) },
};
const card: ProgressCard = {
  alias: "试读小组",
  stage: "",
  latest: "已完成第一轮核对。",
  due: "",
  updated: "",
  next: "",
  history: [],
};
const place = {
  id: slot,
  source_id: id,
  source_version: 2,
  intro_version: 5,
  progress: card,
};
const list = { schema_version: "phone.progress.v1", version, items: [place] };
const proof = {
  schema_version: "phone.progress.preview.v1",
  progress: card,
  preview_id,
  replaces: false,
};
const summary = "需要重新核对样本。";
const review = {
  schema_version: "phone.summary.preview.v1",
  title: "研究摘要",
  preview_id,
  replaces: false,
  summary,
};
const shared = {
  id: slot,
  source_id: id,
  source_version: 2,
  kind: "research" as const,
  summary,
};
const reference = { id, version: 2, kind: "research" as const };

function reply(...queue: unknown[]) {
  const calls: { method: string; path: string; body?: unknown }[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit) => {
    const method = init.method || "GET";
    const url = new URL(path, location.origin);
    if (!allowed(url.pathname, method, url.searchParams))
      throw new Error("route rejected");
    calls.push({
      method,
      path,
      body: init.body ? JSON.parse(String(init.body)) : undefined,
    });
    if (!queue.length) throw new Error("extra request");
    return Response.json(queue.shift());
  });
  return calls;
}
afterEach(() => vi.unstubAllGlobals());

describe("one device at a time", () => {
  it("refuses an invalid device before reading", async () => {
    const requests = reply();
    await expect(getDeviceScope("device")).rejects.toMatchObject({
      code: "stale",
    });
    expect(requests).toHaveLength(0);
  });
  it.each([{ legacy: true }, { projects: false }])(
    "cannot infer structured progress from legacy or disabled grants %j",
    async (flags) => {
      const calls = reply({ ...scope, ...flags });
      expect((await getDeviceScope(deviceId)).items).toEqual([]);
      expect(calls).toEqual([{ method: "GET", path: root }]);
    },
  );
  it("never mixes permission and progress revisions", async () => {
    const calls = reply(scope, { ...list, version: 5 });
    await expect(getDeviceScope(deviceId)).rejects.toMatchObject({
      code: "stale",
    });
    expect(calls).toHaveLength(2);
  });
  it.each([
    { summaries: [shared], research: false },
    { summaries: [shared], legacy: true },
    { summaries: [shared, shared] },
    { summaries: [shared], schema_version: "phone.scope.v2" },
    { summaries: [{ ...shared, source_body: "full article" }] },
    { summaries: [], private_data: {} },
  ])("does not render an invalid scope", async (value) => {
    reply({ ...scope, ...value }, { ...list, items: [] });
    await expect(getDeviceScope(deviceId)).rejects.toMatchObject({
      code: "stale",
    });
  });
  it("rejects two grants for the same project across response types", async () => {
    reply(
      { ...scope, summaries: [{ ...shared, id: other, kind: "projects" }] },
      list,
    );
    await expect(getDeviceScope(deviceId)).rejects.toMatchObject({
      code: "stale",
    });
  });
  it("rejects more than 20 items across both response types", async () => {
    const items = Array.from({ length: 20 }, (_, i) => ({
      ...shared,
      id: i.toString(16).padStart(32, "0"),
      source_id: i.toString(16).padStart(32, "0"),
    }));
    reply({ ...scope, summaries: items }, list);
    await expect(getDeviceScope(deviceId)).rejects.toMatchObject({
      code: "stale",
    });
  });
  it("retiring a legacy grant requires every new category to be off", async () => {
    const off = { public_news: false, research: false, projects: false };
    const calls = reply({ ...scope, version: 5, ...off });
    const old = { ...current, legacy: true };
    for (const key of ["public_news", "research", "projects"]) {
      await expect(
        saveOptions(old, { ...off, [key]: true }),
      ).rejects.toMatchObject({ code: "stale" });
    }
    expect(calls).toHaveLength(0);
    await saveOptions(old, off);
    expect(calls).toEqual([
      {
        method: "PUT",
        path: root + "/setting",
        body: { version, confirm: true, setting: "upgrade", enabled: false },
      },
    ]);
  });
  it("rejects batch changes and sends exactly one category for a current grant", async () => {
    const calls = reply({ ...scope, version: 5, projects: false });
    await expect(
      saveOptions(current, { ...current, projects: false, research: false }),
    ).rejects.toMatchObject({ code: "stale" });
    expect(calls).toHaveLength(0);
    await saveOptions(current, { ...current, projects: false });
    expect(calls).toEqual([
      {
        method: "PUT",
        path: root + "/setting",
        body: { version, confirm: true, setting: "projects", enabled: false },
      },
    ]);
  });
  it("does not withdraw another device's row", async () => {
    const requests = reply();
    await expect(withdraw(current, slot)).rejects.toMatchObject({
      code: "stale",
    });
    expect(requests).toHaveLength(0);
  });
  it("removes an approved progress item by its grant ID, not the source ID", async () => {
    const calls = reply({ ...scope, version: 5 });
    await withdraw({ ...current, items: [place] }, slot);
    expect(calls).toEqual([
      {
        method: "DELETE",
        path: root + "/summaries/" + slot,
        body: { version, confirm: true },
      },
    ]);
  });
});

describe("approval snapshot", () => {
  it("only sends an edited abstract, not research originals", async () => {
    const calls = reply(review, { ...scope, version: 5, summaries: [shared] });
    const research = {
      ...reference,
      title: "原文名",
      body: "原件",
      due: "2040-01-01",
    };
    const p = await previewCard(current, research, "  " + summary + " ");
    expect(calls).toHaveLength(1);
    await confirmCard(current, p, false);
    const draft = {
      kind: "research",
      summary,
      version,
      source_id: id,
      source_version: 2,
      intro_version: 0,
    };
    expect(calls).toEqual([
      { method: "POST", path: root + "/summaries/preview", body: draft },
      {
        method: "POST",
        path: root + "/summaries/confirm",
        body: { ...draft, confirm: true, preview_id },
      },
    ]);
  });
  it("includes the project introduction version in a plain summary", async () => {
    const calls = reply({ ...review, title: "项目摘要" });
    await previewCard(current, selected, summary);
    expect(calls[0].body).toEqual({
      kind: "projects",
      summary,
      version,
      source_id: id,
      source_version: 2,
      intro_version: 5,
    });
  });
  it.each([{ legacy: true }, { research: false }])(
    "requires an enabled scope before preview %j",
    async (flags) => {
      const calls = reply();
      await expect(
        previewCard({ ...current, ...flags }, reference, summary),
      ).rejects.toMatchObject({ code: "stale" });
      expect(calls).toHaveLength(0);
    },
  );
  it.each([
    { title: "项目摘要" },
    { summary: "changed" },
    { replaces: true },
    { preview_id: "wrong" },
  ])("does not accept a changed summary response %j", async (override) => {
    reply({ ...review, ...override });
    await expect(
      previewCard(current, reference, summary),
    ).rejects.toMatchObject({ code: "stale" });
  });
  it("requires fresh review after switching devices, versions or categories", async () => {
    const calls = reply(review);
    const p = await previewCard(current, reference, summary);
    for (const patch of [
      { deviceId: other },
      { version: 5 },
      { research: false },
      { legacy: true },
    ]) {
      await expect(
        confirmCard({ ...current, ...patch }, p, false),
      ).rejects.toMatchObject({ code: "stale" });
    }
    expect(calls).toHaveLength(1);
  });
  it("does not pass a raw project into the progress body or infer a hidden date", async () => {
    const calls = reply(proof, { ...list, version: 5 });
    const project = {
      ...selected,
      name: "原项目",
      due: "2031-02-26",
      intro: "简介",
      risk: "风险",
    };
    const t = await previewCard(current, project, card);
    await confirmCard(current, t, false);
    const draft = {
      version,
      source_id: id,
      source_version: 2,
      intro_version: 5,
      scope_versions: selected.scope_versions,
      progress: card,
    };
    expect(calls).toEqual([
      { method: "POST", path: root + "/progress/preview", body: draft },
      {
        method: "POST",
        path: root + "/progress",
        body: { ...draft, confirm: true, preview_id },
      },
    ]);
  });
  it("requires a second decision on the displayed deadline and accepts a due-only plan", async () => {
    const progress = { ...card, due: "2028-02-29" };
    const calls = reply(
      { ...proof, progress },
      { ...list, version: 5, items: [{ ...place, progress }] },
    );
    const p = await previewCard(current, selected, progress);
    await expect(confirmCard(current, p, false)).rejects.toMatchObject({
      code: "stale",
    });
    expect(calls).toHaveLength(1);
    await confirmCard(current, p, true);
    expect(calls).toHaveLength(2);
  });
  it.each([
    { alias: "另一个" },
    { latest: "改写" },
    { due: "2031-01-02" },
    { updated: "2026-01-01T13:30" },
    { next: "额外下一步" },
    { history: [["12 月 1 日", "补内容"]] },
    { stage: "新阶段" },
    { extra: "原文" },
  ])("rejects a different progress preview %j", async (override) => {
    reply({ ...proof, progress: { ...card, ...override } });
    await expect(previewCard(current, selected, card)).rejects.toMatchObject({
      code: "stale",
    });
  });
  it("does not claim success if the confirmation came back for a different project", async () => {
    const calls = reply(proof, {
      ...list,
      version: 5,
      items: [{ ...place, source_id: other }],
    });
    const t = await previewCard(current, selected, card);
    await expect(confirmCard(current, t, false)).rejects.toMatchObject({
      code: "stale",
    });
    expect(calls).toHaveLength(2);
  });
  it("rejects a duplicate without calling confirmation twice", async () => {
    const calls = reply(review, { ...scope, summaries: [shared] });
    const t = await previewCard(current, reference, summary);
    await expect(confirmCard(current, t, false)).rejects.toMatchObject({
      code: "stale",
    });
    expect(calls).toHaveLength(2);
  });
});

describe("published progress fields", () => {
  it.each([
    { alias: " " },
    { latest: "" },
    { updated: "2026-02-29T14:30" },
    { updated: "2026-12-25T24:00" },
    { updated: "2026-12-25T23:59Z" },
    { due: "2027-02-29" },
    { history: [["2 月 30 日", "无效"]] },
    { history: Array(6).fill(["2026-12-26", "一条记录"]) },
    { glyph: "download" },
    { name: "原名称" },
  ])("rejects invalid or additional values %j", (patch) => {
    expect(progressCard.safeParse({ ...card, ...patch }).success).toBe(false);
  });
  it("counts Unicode code points for valid full-length responses", () => {
    const value = {
      ...card,
      latest: "🍃".repeat(140),
      history: [["2 月 29 日", "核实记录"]],
    };
    expect(progressCard.parse(value)).toEqual(value);
  });
});

const example = process.env.SHIZHI_DEVICE_FIXTURE;
it.runIf(example)(
  "validates the API, portfolio, timeline and the paired projection in the same test instance",
  async () => {
    const real = JSON.parse(readFileSync(example!, "utf8"));
    const requests = reply(real.scope, real.progress);
    const saved = await getDeviceScope(real.deviceId);
    expect(requests).toHaveLength(2);
    expect(saved.summaries).toHaveLength(2);
    expect(saved.items.map((x) => x.progress)).toEqual(
      expect.arrayContaining(real.phoneProjects.items),
    );
    expect(saved.items).toHaveLength(2);
    expect(real.emptyProjects.items).toEqual([]);
    for (const row of [
      ...real.scopeMatrix,
      real.initialScope,
      real.legacyScope,
      real.convertedScope,
      real.revokedScope,
      real.reopenedScope,
    ])
      scopeSchema.parse(row);
    const projects = portfolio.parse(real.portfolio);
    for (const snapshot of [real.timeline, real.secondTimeline]) {
      const record = timeline.parse(snapshot);
      expect(projects.projects.find((p) => p.id === record.project.id)).toEqual(
        record.project,
      );
    }
    expect(approvalsSchema.parse(real.progress).items).toEqual(saved.items);
    for (const value of [real.projectPreview, real.researchPreview])
      summaryPreview.parse(value);
    expect(progressPreview.parse(real.progressPreview).replaces).toBe(false);
    expect(progressPreview.parse(real.replacementPreview).replaces).toBe(true);
    expect(library.parse(real.library).items.map((row) => row.id)).toContain(
      real.research.id,
    );
  },
);

// @vitest-environment node
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { followedGroups, type Summary } from "@/lib/project-reading";
import {
  getIndex,
  chooseDirectory,
  changeDirectory,
  projectIndex,
  reviewCandidate,
  unbound,
  type Candidate,
  type Directory,
} from "@/lib/project-index";
import {
  previewPurpose,
  confirmPurpose,
  readPurpose,
  cancelPurpose,
  type PurposePlan,
} from "@/lib/project-purpose";
import { plan as sample } from "./ops-samples";

const local: Summary = {
  ...sample,
  id: "3".repeat(32),
  name: "虚构日历",
  folder_check: { state: "verified", verified_at: 9 },
  intro: "不外发的手填简介",
  intro_version: 2,
  recorded_status: null,
  following: true,
};
const row: Candidate = {
  id: "e".repeat(32),
  name: "虚构文件夹",
  strength: "strong",
  signals: ["多个源文件"],
  source_count: 5,
  latest_at: 1000,
  state: "pending",
  project_id: null,
  possible_ids: [],
};
const root: Directory = {
  id: "f".repeat(32),
  name: "虚构开发目录",
  version: 3,
  automatic: true,
  checked_at: 2000,
  issue: null,
  entries: [row],
};
const index = { roots: [root] };
const response = (entry: Partial<Candidate>) => ({
  roots: [{ ...root, version: 4, entries: [{ ...row, ...entry }] }],
});
const linked = response({ project_id: local.id, state: "linked" });
const weak = {
  ...root,
  entries: [{ ...row, strength: "weak" as const, possible_ids: [local.id] }],
};
const scope = {
  project_id: local.id,
  project_version: local.version,
  brief: "一条自填的公开说明",
};
const plan: PurposePlan = {
  ...scope,
  name: local.name,
  id: "a".repeat(32),
  provider: "chatgpt",
  metered: false,
  model: "虚构模型",
  target: "虚构订阅",
  expires_at: Date.now() + 600000,
};
function preview() {
  const { id, name, provider, metered, model, target, brief, expires_at } =
    plan;
  return { id, name, provider, metered, model, target, brief, expires_at };
}
const pending = { id: plan.id, status: "pending", intro: null };
const done = { ...pending, status: "done", intro: "一条虚构草稿" };
const calls: { path: string; method: string; body?: unknown }[] = [];
const replies: unknown[] = [];
beforeEach(() => {
  calls.length = 0;
  replies.length = 0;
  vi.stubGlobal("location", { pathname: "/today" });
  vi.stubGlobal("fetch", async (path: string, init: RequestInit) => {
    calls.push({
      path,
      method: init.method!,
      body: init.body ? JSON.parse(String(init.body)) : undefined,
    });
    const value = replies.shift();
    return value instanceof Response ? value : Response.json(value);
  });
});
afterEach(() => vi.unstubAllGlobals());
const prefix = "/api/v1/desk/reading/";
const path = prefix + "project-index";
const url = path + "/" + root.id;
const purpose = prefix + "project-purpose/";
const confirmed = { version: root.version, confirm: true };
const review = { ...confirmed, entry_id: row.id };
const post = (path: string, body: object) => ({ path, method: "POST", body });

it("only sends native consent and versioned directory controls", async () => {
  replies.push(
    index,
    index,
    index,
    { roots: [{ ...root, automatic: false, version: 4 }] },
    { roots: [] },
  );
  await getIndex();
  await chooseDirectory(true);
  await changeDirectory(root, { action: "refresh" });
  await changeDirectory(root, { action: "schedule", automatic: false });
  await changeDirectory(root, { action: "revoke" });
  expect(calls).toEqual([
    { path, method: "GET" },
    post(path + "/choose", { confirm: true, automatic: true }),
    post(url + "/refresh", confirmed),
    post(url + "/schedule", { ...confirmed, automatic: false }),
    post(url + "/revoke", confirmed),
  ]);
});

it("keeps ignore and restore separate; refuses to restore a pending row", async () => {
  replies.push(response({ state: "ignored" }), response({ state: "pending" }));
  await reviewCandidate(root, row.id, { action: "ignore" });
  await reviewCandidate(
    { ...root, entries: [{ ...row, state: "ignored" }] },
    row.id,
    { action: "restore" },
  );
  await expect(
    reviewCandidate(root, row.id, { action: "restore" }),
  ).rejects.toMatchObject({ code: "stale" });
  expect(calls).toEqual(
    ["ignore", "restore"].map((action) =>
      post(url + "/review", { ...review, action }),
    ),
  );
});

it("requires a weak acknowledgement, no automatic binding, and an explicit independent add for a possible copy", async () => {
  for (const request of [
    { action: "bind", project: local, weakConfirmed: false } as const,
    { action: "add", weakConfirmed: false, separate: true } as const,
    { action: "add", weakConfirmed: true, separate: false } as const,
  ])
    await expect(reviewCandidate(weak, row.id, request)).rejects.toThrow();
  expect(calls).toHaveLength(0);
  replies.push(linked, linked, linked);
  await reviewCandidate(weak, row.id, {
    action: "bind",
    project: local,
    weakConfirmed: true,
  });
  await reviewCandidate(weak, row.id, {
    action: "add",
    weakConfirmed: true,
    separate: true,
  });
  await reviewCandidate(root, row.id, {
    action: "add",
    weakConfirmed: false,
    separate: false,
  });
  expect(calls).toEqual([
    post(url + "/review", {
      ...review,
      action: "bind",
      weak_confirmed: true,
      project_id: local.id,
      project_version: local.version,
    }),
    post(url + "/review", {
      ...review,
      action: "add",
      separate: true,
      weak_confirmed: true,
    }),
    post(url + "/review", { ...review, action: "add" }),
  ]);
});

it("omits weak confirmation for ignoring, restoring, and binding strong evidence", async () => {
  replies.push(
    response({ state: "ignored" }),
    response({ state: "pending" }),
    linked,
  );
  await reviewCandidate(weak, row.id, { action: "ignore" });
  await reviewCandidate(
    { ...weak, entries: [{ ...weak.entries[0], state: "ignored" }] },
    row.id,
    { action: "restore" },
  );
  await reviewCandidate(root, row.id, {
    action: "bind",
    project: local,
    weakConfirmed: true,
  });
  expect(
    calls.every(
      (call) => !Object.hasOwn(call.body as object, "weak_confirmed"),
    ),
  ).toBe(true);
});

it("rejects a mismatched binding, stale root version or unchanged revocation receipt", async () => {
  replies.push(
    response({ project_id: "1".repeat(32), state: "linked" }),
    index,
    index,
  );
  await expect(
    reviewCandidate(root, row.id, {
      action: "bind",
      project: local,
      weakConfirmed: false,
    }),
  ).rejects.toMatchObject({ code: "stale" });
  await expect(
    reviewCandidate(root, row.id, { action: "ignore" }),
  ).rejects.toMatchObject({ code: "stale" });
  await expect(
    changeDirectory(root, { action: "revoke" }),
  ).rejects.toMatchObject({ code: "stale" });
});

it("preserves identity after a disappeared folder and accepts a previously unverified legacy project", () => {
  const stale = response({
    state: "missing",
    project_id: local.id,
    latest_at: null,
  });
  const legacy = {
    ...local,
    id: "1".repeat(32),
    folder_check: { state: "legacy" as const, verified_at: null },
  };
  expect(unbound(projectIndex.parse(stale), [legacy, local])).toEqual([legacy]);
});

it.each([
  { ...index, path: "不应返回的路径" },
  { roots: [root, root] },
  { roots: [{ ...root, entries: [row, row] }] },
  response({ state: "linked" }),
  response({ project_id: local.id }),
  response({ source_count: -1 }),
  response({ latest_at: -1 }),
  response({ id: "bad" }),
  response({ possible_ids: ["bad"] }),
])("fails closed on invalid directory data %#", (data) => {
  expect(projectIndex.safeParse(data).success).toBe(false);
});

it("retains followed completed projects separately from active, settled, and unconfirmed records", () => {
  const finished = {
    ...local,
    recorded_status: "finished" as const,
    state: "completed" as const,
  };
  const settled = { ...local, recorded_status: "settled" as const };
  const candidate = { ...local, following: false, state: "candidate" as const };
  expect(
    followedGroups([finished, local, settled, candidate]).map(
      (group) => group.items,
    ),
  ).toEqual([[local, settled], [finished]]);
  expect(followedGroups([candidate])).toEqual([]);
});

it.each([
  "project_weak",
  "project_duplicate",
  "project_root_changed",
  "project_scan_revoked",
  "project_bound",
  "project_scan_limit",
  "project_no_source",
])("explains %s without showing upstream data", async (code) => {
  replies.push(
    Response.json(
      { error: { code, message: "上游敏感内容" } },
      { status: 409 },
    ),
  );
  const error = await getIndex().catch((e) => e);
  expect(error.code).toEqual(code);
  expect(error.message).not.toContain("上游敏感内容");
});

it("never attaches prior text, folder information, or project state to a purpose request", async () => {
  replies.push(preview(), Response.json(pending, { status: 202 }), done, {
    ...pending,
    status: "cancelled",
  });
  const p = await previewPurpose(local, scope.brief);
  expect(p).toEqual(plan);
  await confirmPurpose(local, p, true, false);
  expect(await readPurpose(local, p)).toEqual(done);
  await cancelPurpose(p);
  expect(calls).toEqual([
    post(purpose + "preview", scope),
    post(purpose + "confirm", {
      ...scope,
      id: plan.id,
      confirm: true,
      public_only: true,
      accept_metered: false,
    }),
    post(purpose + "result", { ...scope, id: plan.id }),
    post(purpose + "cancel", { id: plan.id, confirm: true }),
  ]);
});

it("refuses unverified, empty, multiline, and oversized briefs before a request", async () => {
  await expect(
    previewPurpose({ ...local, folder_check: undefined }, scope.brief),
  ).rejects.toMatchObject({ code: "project_unverified" });
  for (const input of ["", "   ", "不能\n多行", "多".repeat(301)])
    await expect(previewPurpose(local, input)).rejects.toThrow();
  expect(calls).toHaveLength(0);
});

it("binds every confirmation to an exact live preview, project and cost", async () => {
  const paid = { ...plan, provider: "api" as const, metered: true };
  for (const req of [
    confirmPurpose(local, plan, false, false),
    confirmPurpose(local, plan, true, true),
    confirmPurpose(local, paid, true, false),
    confirmPurpose(local, paid, false, true),
    confirmPurpose({ ...local, version: local.version + 1 }, plan, true, false),
    confirmPurpose({ ...local, name: "另一项目" }, plan, true, false),
    confirmPurpose(local, { ...plan, expires_at: 1 }, true, false),
  ])
    await expect(req).rejects.toMatchObject({ code: "stale_preview" });
  expect(calls).toHaveLength(0);
  replies.push(pending);
  await confirmPurpose(local, paid, true, true);
  expect(calls[0]).toEqual(
    post(purpose + "confirm", {
      ...scope,
      id: plan.id,
      confirm: true,
      public_only: true,
      accept_metered: true,
    }),
  );
});

it.each([
  { brief: "被改写" },
  { name: "被替换" },
  { expires_at: 2 },
  { target: "" },
  { metered: true },
  { path: "不可见" },
])("rejects changed preview %#", async (delta) => {
  replies.push({ ...preview(), ...delta });
  await expect(previewPurpose(local, scope.brief)).rejects.toThrow();
  expect(calls).toHaveLength(1);
});

it.each([
  { intro: "两\n行" },
  { id: "b".repeat(32) },
  { intro: "字".repeat(501) },
  { intro: null },
  { status: "failed" },
  { status: "pending" },
])("rejects unsupported result %#", async (delta) => {
  replies.push({ ...done, ...delta });
  await expect(readPurpose(local, plan)).rejects.toMatchObject({
    code: "stale",
  });
  expect(calls).toHaveLength(1);
});

it("does not retry or substitute a provider after an ambiguous send", async () => {
  replies.push(Response.json({ error: { code: "offline" } }, { status: 503 }));
  await expect(confirmPurpose(local, plan, true, false)).rejects.toThrow();
  expect(calls.map((r) => r.path)).toEqual([purpose + "confirm"]);
});

it("keeps both project entries wired and the AI introduction separate from saving", () => {
  const read = (p: string) => readFileSync("components/" + p + ".tsx", "utf-8");
  expect(read("daily-reading/sections")).toMatch(
    /<ProjectDiscovery[^>]*enter=\{enterProject\}/,
  );
  expect(read("projects")).toContain("<ProjectDiscovery changed={reload}");
  expect(read("project-decision")).toContain(
    "<ProjectPurpose project={p} disabled={locked} fill={setText}",
  );
  expect(read("project-purpose")).not.toMatch(
    /saveIntro|project\.intro|project\.stage|project\.next_step|localStorage|sessionStorage/,
  );
  expect(read("project-discovery") + read("project-directory")).not.toMatch(
    /decideProject|verifyFolder|localStorage|sessionStorage/,
  );
});

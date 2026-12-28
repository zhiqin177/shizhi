// @vitest-environment node
// Data contracts only. No rendering, host discovery, network, browser or filesystem.
import { describe, expect, it, vi } from "vitest";
import * as client from "@/lib/client";
import { allowed } from "@/lib/gateway";
import { readAccess } from "@/lib/reading-access";
import {
  previewAddition,
  previewOperation,
  profile,
  runTool,
  saveAddition,
  saveOperation,
  type Tool,
} from "@/lib/tool-access";

const root = "discovery/profiles/";
const id = "a".repeat(32);
const src = "b".repeat(32);
const accepted = "c".repeat(64);
const description = {
  name: "虚构小站",
  purpose: "research",
  scope: "仅指定导出文件",
  schedule: { mode: "manual" },
} as const;
const unbound: Tool = {
  schema_version: "app.profile.v1",
  ...description,
  id,
  app: null,
  version: 1,
  readable: false,
  collecting: false,
  source_id: null,
  source_version: null,
  project_id: null,
};
const bound = {
  ...unbound,
  version: 2,
  readable: true,
  source_id: src,
  source_version: 7,
};
const enabled = { ...bound, version: 3, collecting: true, source_version: 8 };
const preview = {
  schema_version: "app.access.v1",
  ...description,
  profile_id: id,
  version: 2,
  action: "start",
  target: "fixture.json",
  project: null,
  impact: "仅手动同步",
  preview_id: accepted,
};
const permission = {
  schema_version: "reading.space.v1",
  allowed: [{ key: "source." + src, label: "虚构问答", scope: "手动收件" }],
  blocked: [],
};
const source = {
  id: src,
  kind: "ai_file",
  version: 8,
  profile_access: "granted",
  project_id: null,
  enabled: true,
  schedule: { mode: "manual" },
  recent: null,
  location: "/fictional/fixture.json",
};
const job = {
  id: "e".repeat(32),
  source_id: src,
  state: "queued",
  created_at: 123,
  started_at: null,
  finished_at: null,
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
  reason: "",
  message: "",
};

function responses(...replies: unknown[]) {
  const calls: { path: string; method: string; data?: object }[] = [];
  vi.spyOn(client, "call").mockImplementation(
    async (path, schema, _signal, method = "GET", data) => {
      calls.push({ path, method, data });
      return schema.parse(replies.shift());
    },
  );
  return calls;
}

describe("desktop tool access contracts", () => {
  it.each(["preview", "confirm", "access/preview", "access/confirm"])(
    "only accepts exact desk POST for %s",
    (suffix) => {
      const path = "/api/v1/desk/" + root + suffix;
      expect(allowed(path, "POST", new URLSearchParams())).toBe(true);
      for (const method of ["GET", "PUT", "PATCH", "DELETE"])
        expect(allowed(path, method, new URLSearchParams())).toBe(false);
      for (const prefix of ["", "phone/", "journal/"])
        expect(
          allowed(
            "/api/v1/" + prefix + root + suffix,
            "POST",
            new URLSearchParams(),
          ),
        ).toBe(false);
      expect(allowed(path + "/", "POST", new URLSearchParams())).toBe(false);
      expect(allowed(path, "POST", new URLSearchParams("force=1"))).toBe(false);
    },
  );
  it("keeps raw changes and generic actions outside the gateway", () => {
    for (const raw of [
      id + "/permission",
      id + "/collection",
      id + "/schedule",
      "access/run",
      "access/exec",
      "access/preview/confirm",
    ]) {
      for (const method of ["POST", "PUT", "GET"])
        expect(
          allowed("/api/v1/desk/" + root + raw, method, new URLSearchParams()),
        ).toBe(false);
    }
  });
  it("does not scan, keep paths, or mutate permissions when listing saved tools", async () => {
    const calls = responses(permission, [enabled], [source]);
    const snapshot = await readAccess(new AbortController().signal);
    expect(snapshot.tools).toEqual([{ tool: enabled, recent: null }]);
    expect(JSON.stringify(snapshot)).not.toContain(source.location);
    expect(calls.map((c) => [c.method, c.path])).toEqual([
      ["GET", "desk/reading/space/permissions"],
      ["GET", "desk/discovery/profiles"],
      ["GET", "desk/sources"],
    ]);
  });
  it.each([
    { version: 9 },
    { profile_access: "revoked" },
    { enabled: false },
    { kind: "reports" },
    { project_id: id },
    { schedule: { mode: "interval", hours: 1 } },
    { recent: { ...job, source_id: id } },
  ])("refuses a mismatched source snapshot %j", async (change) => {
    responses(permission, [enabled], [{ ...source, ...change }]);
    await expect(
      readAccess(new AbortController().signal),
    ).rejects.toMatchObject({ status: 409 });
  });
  it.each([
    { readable: false },
    { source_id: null },
    { source_version: null },
    { project_id: id },
    { purpose: "progress" },
    { schema_version: "app.profile.v2" },
    { exec: true },
  ])("rejects an inconsistent profile %j", (change) => {
    expect(profile.safeParse({ ...enabled, ...change }).success).toBe(false);
  });
  it("classification sends no scope expansion or collection switch", async () => {
    const calls = responses(
      {
        ...description,
        schema_version: "app.classification.v1",
        basis: "手动添加",
        impact: "暂不读取",
        preview_id: accepted,
      },
      unbound,
    );
    const input = { name: description.name, purpose: description.purpose };
    const review = await previewAddition(input);
    expect(calls).toEqual([
      { path: "desk/" + root + "preview", method: "POST", data: input },
    ]);
    expect(await saveAddition(review)).toEqual(unbound);
    expect(calls[1]).toEqual({
      path: "desk/" + root + "confirm",
      method: "POST",
      data: { ...input, preview_id: accepted, confirm: true },
    });
  });
  it("requires the same profile, purpose and current version for confirmation", async () => {
    const calls = responses(preview, enabled);
    const review = await previewOperation(bound, { action: "start" });
    const payload = {
      profile_id: id,
      version: bound.version,
      operation: { action: "start" },
    };
    expect(calls[0]).toEqual({
      path: "desk/" + root + "access/preview",
      method: "POST",
      data: payload,
    });
    await expect(saveOperation(enabled, review)).rejects.toMatchObject({
      status: 409,
    });
    expect(calls).toHaveLength(1);
    expect(await saveOperation(bound, review)).toEqual(enabled);
    expect(calls[1]).toEqual({
      path: "desk/" + root + "access/confirm",
      method: "POST",
      data: { ...payload, preview_id: accepted, confirm: true },
    });
  });
  it.each([
    { profile_id: src },
    { version: 1 },
    { action: "pause" },
    { purpose: "reports" },
    { scope: "其他位置" },
    { schedule: { mode: "interval", hours: 6 } },
  ])("refuses mismatched previews %j", async (change) => {
    const calls = responses({ ...preview, ...change });
    await expect(
      previewOperation(bound, { action: "start" }),
    ).rejects.toMatchObject({ status: 409 });
    expect(calls).toHaveLength(1);
  });
  it("synchronizes only an enabled tool using the bound source and revision", async () => {
    const calls = responses(job, { ...job, source_id: id });
    for (const row of [unbound, bound])
      await expect(runTool(row)).rejects.toMatchObject({ status: 409 });
    expect(calls).toHaveLength(0);
    expect(await runTool(enabled)).toEqual(job);
    expect(calls).toEqual([
      {
        path: "desk/sources/" + src + "/sync",
        method: "POST",
        data: { version: 8, confirm: true },
      },
    ]);
    await expect(runTool(enabled)).rejects.toMatchObject({ status: 409 });
  });
});

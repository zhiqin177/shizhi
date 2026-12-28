// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { allowed } from "@/lib/gateway";
import { bodyLimit } from "@/lib/management";
import { profileAllowed } from "@/lib/profile-routes";
import {
  changeProfile,
  collectOnce,
  confirmClassification,
  displayDays,
  fixedPlan,
  matchesProfile,
  planText,
  previewClassification,
  previewSchedule,
  profile,
  profileList,
  scheduleSchema,
  type Profile,
} from "@/lib/profile-contracts";
import { source } from "@/lib/operations";

const key = "a".repeat(32);
const root = "discovery/profiles";
const manual = { mode: "manual" } as const;
const sunday = { mode: "fixed", days: [7], times: ["09:00"] } as const;
const app: Profile = {
  schema_version: "app.profile.v1",
  id: key,
  name: "云杉笔记",
  version: 7,
  app: null,
  scope: "仅所选文件。",
  purpose: "research",
  readable: false,
  collecting: false,
  schedule: manual,
  source_id: null,
  source_version: null,
  project_id: null,
};
const reading = {
  ...app,
  readable: true,
  source_id: "b".repeat(32),
  source_version: 2,
};
const file = source.parse({
  id: reading.source_id,
  version: 2,
  enabled: false,
  automatic: false,
  kind: "ai_file",
  label: "虚构问答",
  location: "/sample/turns.json",
  managed_by_profile: true,
  project_id: null,
  last_attempt: null,
  last_success: null,
  recent: null,
});
const info = {
  schema_version: "app.classification.v1",
  preview_id: "d".repeat(64),
  name: app.name,
  purpose: app.purpose,
  basis: "手动添加",
  scope: app.scope,
  impact: "不读取资料",
  schedule: manual,
};

describe("desktop profile operations", () => {
  it.each([
    ["GET", root],
    ["POST", root + "/preview"],
    ["POST", root + "/confirm"],
    ["POST", root + "/access/preview"],
    ["POST", root + "/access/confirm"],
  ])(
    "limits %s %s to its exact path, verb and desktop session",
    (method, name) => {
      const empty = new URLSearchParams();
      expect(profileAllowed(name, method, empty)).toBe(true);
      expect(allowed("/api/v1/desk/" + name, method, empty)).toBe(true);
      expect(allowed("/api/v1/" + name, method, empty)).toBe(false);
      expect(
        profileAllowed(name, method, new URLSearchParams("force=true")),
      ).toBe(false);
      expect(profileAllowed(name + "/", method, empty)).toBe(false);
      for (const other of [
        "HEAD",
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
        "GET",
        "constructor",
      ]) {
        if (method !== other)
          expect(profileAllowed(name, other, empty)).toBe(false);
      }
    },
  );
  it("keeps location selection separate from profiles, scanning and device access", () => {
    const name = "discovery/locations";
    const empty = new URLSearchParams();
    for (const verb of ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"]) {
      expect(profileAllowed(name, verb, empty)).toBe(false);
      for (const prefix of ["desk/", "journal/", "phone/", ""]) {
        const path = "/api/v1/" + prefix + name;
        expect(allowed(path, verb, empty)).toBe(prefix === "desk/" && verb === "PUT");
        expect(allowed(path, verb, new URLSearchParams("scan=1"))).toBe(false);
        expect(allowed(path + "/enable", verb, empty)).toBe(false);
      }
    }
  });
  it.each([
    ["POST", "collection/preview"],
    ...["permission", "schedule", "collection"].map((field) => [
      "PUT",
      root + "/" + key + "/" + field,
    ]),
  ])(
    "keeps former backend operation %s %s out of the public gateway",
    (method, name) => {
      const empty = new URLSearchParams();
      expect(profileAllowed(name, method, empty)).toBe(false);
      for (const verb of ["GET", "POST", "PUT", "PATCH", "DELETE"]) {
        for (const prefix of ["desk/", "journal/", "phone/", ""]) {
          expect(allowed("/api/v1/" + prefix + name, verb, empty)).toBe(false);
        }
      }
    },
  );
  it("does not widen legacy operations, other IDs, targets or body limits", () => {
    for (const path of [
      "discovery",
      "discovery/scan",
      "discovery/connect",
      "sources",
      root + "/" + key + "/sync",
      root + "/" + key.toUpperCase() + "/permission",
      root + "/" + key + "/../permission",
      root + "/%2F" + key + "/schedule",
      root + "/" + key + "f/collection",
      root + "/constructor",
    ])
      for (const verb of ["GET", "POST", "PUT", "PATCH"]) {
        expect(profileAllowed(path, verb, new URLSearchParams())).toBe(false);
      }
    expect(bodyLimit("collection/preview", "POST")).toBe(65536);
    expect(bodyLimit(root + "/" + key + "/schedule", "PUT")).toBe(8192);
    expect(bodyLimit(root + "/" + key + "/permission", "PUT")).toBe(8192);
    expect(bodyLimit(root + "/" + key + "/schedule", "POST")).toBe(8192);
  });
});

it("maps Sunday both ways and keeps the API weekday and time order", () => {
  const plan = fixedPlan([0, 6, 1], "18:30、09:00");
  expect(plan).toEqual({
    mode: "fixed",
    days: [1, 6, 7],
    times: ["09:00", "18:30"],
  });
  expect(displayDays(plan!)).toEqual([1, 6, 0]);
  expect(planText(plan!)).toContain("周一、周六、周日");
  expect(fixedPlan([0], "09:00")).toEqual(sunday);
  for (const days of [[], [0, 0], [-1], [7], [1.2]])
    expect(fixedPlan(days, "09:00")).toBeUndefined();
  for (const time of ["", "9:00", "25:00", "09:60", "09:00 09:00"])
    expect(fixedPlan([0], time)).toBeUndefined();
  const slots = Array.from(
    { length: 1440 },
    (_, n) =>
      String(Math.floor(n / 60)).padStart(2, "0") +
      ":" +
      String(n % 60).padStart(2, "0"),
  );
  expect(fixedPlan([0], slots.join(","))).toMatchObject({ times: slots });
});
it.each([
  { ...sunday, days: [0] },
  { ...sunday, days: [1, 1] },
  { ...sunday, times: ["10:00", "10:00"] },
  { mode: "interval", hours: 0 },
  { mode: "interval", hours: 10000 },
  { mode: "interval", hours: 1.5 },
  { mode: "manual", hours: 1 },
])("rejects invalid wire schedules %#", (value) => {
  expect(scheduleSchema.safeParse(value).success).toBe(false);
});
it.each([
  { ...app, collecting: true },
  { ...app, readable: true },
  { ...reading, source_version: null },
  { ...reading, source_id: null },
  { ...reading, purpose: "progress" },
  { ...reading, project_id: key },
  { ...reading, schema_version: "app.profile.v2" },
  { ...app, app: "../x" },
  { ...app, name: "x\ny" },
])("rejects inconsistent grants %#", (value) => {
  expect(profile.safeParse(value).success).toBe(false);
});
it("keeps application, source and schedule identity separate", async () => {
  expect(profileList.safeParse([app, app]).success).toBe(false);
  expect(
    profileList.safeParse([reading, { ...reading, id: "c".repeat(32) }])
      .success,
  ).toBe(false);
  expect(matchesProfile(reading, file)).toBe(true);
  expect(
    matchesProfile(reading, { ...file, managed_by_profile: undefined }),
  ).toBe(true);
  for (const fields of [
    { version: 3 },
    { id: key },
    { enabled: true },
    { kind: "reports" as const },
    { managed_by_profile: false },
    { project_id: key },
  ])
    expect(matchesProfile(reading, { ...file, ...fields })).toBe(false);
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  await expect(collectOnce(reading, file)).rejects.toMatchObject({
    code: "stale",
  });
  await expect(
    changeProfile(app, { field: "collection", enabled: true }),
  ).rejects.toMatchObject({ code: "stale" });
  await expect(
    changeProfile(
      { ...app, purpose: "progress" },
      { field: "permission", enabled: true, location: "/sample/x.md" },
    ),
  ).rejects.toMatchObject({ code: "stale" });
  expect(fetcher).not.toHaveBeenCalled();
});

it("rejects unrelated previews, mismatched confirmations and extra permissions", async () => {
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  const target = { kind: "manual" } as const;
  fetcher.mockResolvedValueOnce(Response.json({ ...info, name: "另一项" }));
  await expect(
    previewClassification(target, app.name, app.purpose),
  ).rejects.toMatchObject({ code: "stale" });
  fetcher.mockResolvedValueOnce(Response.json(info));
  const review = await previewClassification(target, app.name, app.purpose);
  fetcher.mockResolvedValueOnce(Response.json(reading));
  await expect(confirmClassification(review)).rejects.toMatchObject({
    code: "stale",
  });
  for (const result of [
    { ...reading, version: 8, collecting: true },
    { ...reading, version: 8, id: "f".repeat(32) },
    reading,
  ]) {
    fetcher.mockResolvedValueOnce(Response.json(result));
    await expect(
      changeProfile(app, {
        field: "permission",
        enabled: true,
        location: file.location,
      }),
    ).rejects.toMatchObject({ code: "stale" });
  }
});
it("accepts only future, ordered previews for the selected schedule and Shanghai time", async () => {
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  const base = {
    as_of: 1000,
    timezone: "Asia/Shanghai",
    schedule: sunday,
    next_runs: [2000, 3000, 4000],
  };
  for (const change of [
    { timezone: "UTC" },
    { next_runs: [1, 2, 3] },
    { next_runs: [2000, 2000, 3000] },
    { schedule: { ...sunday, days: [6] } },
    { next_runs: [] },
  ]) {
    fetcher.mockResolvedValueOnce(Response.json({ ...base, ...change }));
    await expect(
      previewSchedule(fixedPlan([0], "09:00")!),
    ).rejects.toMatchObject({ code: "stale" });
  }
});

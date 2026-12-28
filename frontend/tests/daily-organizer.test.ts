// @vitest-environment node
import { expect, it, vi } from "vitest";
import { allowed } from "@/lib/gateway";
import { bodyLimit } from "@/lib/management";
import { homeAllowed } from "@/lib/organize-routes";
import {
  confirmDaily,
  dailyFeed,
  latestDaily,
  previewDaily,
  rereadDaily,
  runSchema,
  saveToProject,
  type Run,
} from "@/components/daily-reading/organizer-data";

const root = "home/organizer/";
const desk = "/api/v1/desk/" + root;
const id = "a".repeat(32),
  job = "b".repeat(32),
  revision = "c".repeat(32);
const key = "article:" + id;
const item = { id, key, version: 3, corrected: false, private: "虚构私有项目" };
const material = {
  ref: "N1",
  category: "public",
  text: "弦音正在测试首字延迟。",
} as const;
const waiting: Run = {
  schema_version: "home.organizer.v1",
  id: job,
  revision,
  target: "ChatGPT · Codex",
  model: "fixture",
  provider: "chatgpt",
  state: "waiting",
  created_at: 10,
  approved_at: null,
  finished_at: null,
  sources: [
    { source: "article", ref: "N1", id, version: 3, title: "弦音实测" },
  ],
  materials: [material],
  summary: null,
  error: null,
  can_confirm: true,
  usage: { attempted: false, structure: "unchecked" },
};
const queued: Run = {
  ...waiting,
  state: "queued",
  can_confirm: false,
  approved_at: 15,
};
const note = {
  ref: "N1",
  lens: "lead",
  theme: "延迟",
  headline: "弦音实测",
  summary: "正在测试。",
  why: "可作为复测线索。",
  check: "核对环境。",
  quote: "测试首字延迟",
} as const;
const done: Run = {
  ...queued,
  state: "done",
  summary: { items: [note] },
  finished_at: 23,
  usage: { attempted: true, structure: "valid" },
};

it("allows only exact public desktop paths, methods and no extra arguments", () => {
  for (const [method, name] of [
    ["POST", "preview"],
    ["GET", "latest"],
    ["GET", job],
    ["POST", job + "/confirm"],
  ]) {
    const query = new URLSearchParams();
    expect(allowed(desk + name, method, query)).toBe(true);
    for (const prefix of ["/api/v1/", "/api/v1/journal/", "/api/v1/phone/"])
      expect(allowed(prefix + root + name, method, query)).toBe(false);
    expect(allowed("/api/v1/desk/organizer/" + name, method, query)).toBe(
      false,
    );
    for (const other of [
      "PUT",
      "DELETE",
      "PATCH",
      method === "GET" ? "POST" : "GET",
    ])
      expect(homeAllowed(root + name, other, query)).toBe(false);
    for (const suffix of ["/", "/force", "%2F", "\n"])
      expect(homeAllowed(root + name + suffix, method, query)).toBe(false);
    expect(
      homeAllowed(root + name, method, new URLSearchParams("force=1")),
    ).toBe(false);
    expect(bodyLimit(root + name, method)).toBe(8192);
  }
  for (const name of [
    "home",
    "home/check",
    root + "research",
    root + job.slice(1),
    root + job.toUpperCase(),
  ])
    expect(homeAllowed(name, "GET", new URLSearchParams())).toBe(false);
});

it("posts only identities and the approved revision, then reads without replay", async () => {
  const calls: unknown[] = [];
  const results = [waiting, queued, done, { latest: done }];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push([url, init.method, init.body && JSON.parse(String(init.body))]);
    return Response.json(results.shift());
  });
  const first = await previewDaily([item]);
  const approved = await confirmDaily(first);
  expect(await rereadDaily(approved)).toEqual(done);
  expect(await latestDaily()).toEqual(done);
  await expect(confirmDaily(done)).rejects.toMatchObject({
    code: "stale_preview",
  });
  expect(calls).toEqual([
    [
      desk + "preview",
      "POST",
      { items: [{ source: "article", id, version: 3 }] },
    ],
    [desk + job + "/confirm", "POST", { revision, confirm: true }],
    [desk + job, "GET", undefined],
    [desk + "latest", "GET", undefined],
  ]);
});

it("refuses local notes, duplicate items, invalid quotes, mixed batches and mismatched identities", async () => {
  const send = vi.fn(async () => Response.json(waiting));
  vi.stubGlobal("fetch", send);
  for (const selection of [
    [],
    [item, item],
    [{ ...item, corrected: true }],
    [{ ...item, key: "entry:" + id }],
  ])
    await expect(previewDaily(selection)).rejects.toMatchObject({
      status: 422,
    });
  expect(send).not.toHaveBeenCalled();
  await expect(previewDaily([{ ...item, version: 2 }])).rejects.toMatchObject({
    status: 409,
  });
  for (const mismatch of [
    { ...done, provider: "api" },
    { ...done, materials: [{ ...material, category: "research" }] },
    { ...done, summary: { items: [{ ...note, quote: "虚构的数据" }] } },
    { ...done, summary: { items: [{ ...note, ref: "N2" }] } },
    { ...done, can_confirm: true },
    { ...waiting, approved_at: 11 },
    { ...waiting, sources: [] },
    { ...waiting, error: { code: "x", message: "y" } },
  ])
    expect(runSchema.safeParse(mismatch).success).toBe(false);
  for (const mismatch of [
    { ...queued, revision: id },
    { ...queued, id },
    { ...queued, model: "changed" },
    { ...queued, materials: [{ ...material, text: "已换成其他资料。" }] },
  ]) {
    send.mockResolvedValueOnce(Response.json(mismatch));
    await expect(rereadDaily(waiting)).rejects.toMatchObject({ status: 409 });
  }
});

it("keeps the existing bookmark contract and never overwrites a linked project", async () => {
  const row = {
    ...item,
    title: "弦音实测",
    section: "news",
    summary: material.text,
    summary_kind: "excerpt",
    time_info: {
      basis: "daily",
      precision: "day",
      datetime: null,
      label: "今天",
    },
    day: "2026-11-02",
    day_end: true,
    today_end: true,
    source: "公开日报",
    risk: "",
    missing: "",
    topic: "",
    tags: [],
    project_ids: [],
    favorite: false,
  };
  const hint = {
    project_id: job,
    name: "虚构项目",
    basis: "stage",
    term: "延迟",
    saved_version: 0,
  } as const;
  const page = {
    schema_version: "reading.feed.v1",
    snapshot: "fake.1",
    today: row.day,
    items: [row],
    next_cursor: null,
  };
  expect(dailyFeed.safeParse(page).success).toBe(true);
  expect(
    dailyFeed.safeParse({ ...page, project_signals: { other: hint } }).success,
  ).toBe(false);
  const [story] = dailyFeed.parse({
    ...page,
    project_signals: { [key]: hint },
  }).items;
  const sent: unknown[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    sent.push([url, init.method, JSON.parse(String(init.body))]);
    return Response.json({
      target: id,
      version: 1,
      title: row.title,
      excerpt: row.summary,
      source: row.source,
      url: "",
      kind: "article",
      project_id: job,
      project_name: hint.name,
      method: null,
      updated_at: 23,
      evidence: {
        ...row,
        channel: "independent",
        kind: "benchmark",
        url: "",
        excerpt: row.summary,
        facts: {
          scope: "",
          task: "",
          conditions: "",
          comparison: "",
          result: "",
          limitation: "",
        },
        reviewed: false,
        archived: false,
        published_at: 12,
        received_at: 20,
        stated_date: true,
        origin_ids: [revision],
        saved_version: 1,
        project_id: job,
      },
    });
  });
  await saveToProject(story, hint);
  await expect(
    saveToProject({ ...story, project_ids: [id] }, hint),
  ).rejects.toMatchObject({ status: 409 });
  expect(sent).toEqual([
    [
      "/api/v1/journal/bookmarks/" + id,
      "PUT",
      { version: 0, article_version: 3, project_id: job, confirm: true },
    ],
  ]);
});

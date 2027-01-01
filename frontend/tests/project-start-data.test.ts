// @vitest-environment node
import { beforeEach, afterEach, it, expect, vi } from "vitest";
import { source, discoveryView } from "@/lib/operations";
import { collectOnce } from "@/lib/first-use";
import { firstWeek } from "@/lib/intake-window";
import { type ChoiceRoot } from "@/lib/project-choices";
import {
  hintReceipt,
  checkedHints,
  groupSelection,
  filterHints,
  toggleBatch,
  collectAndRecognize,
  recognizeGrants,
  matchSelected,
} from "@/lib/project-hints";
import {
  dailyStatus,
  inspectWorkspace,
  readChecks,
  joinChecks,
  followProjects,
  setDaily,
  grantProgress,
  saveCandidate,
  chooseManualFolder,
  confirmManualFolder,
  forgetManualFolder,
  isProjectEmpty,
} from "@/lib/project-daily";
import { type Summary } from "@/lib/project-reading";
import { contentsOf, importSelected, joined } from "@/lib/project-import";
import { bodyLimit } from "@/lib/management";

const fetcher = vi.fn<typeof fetch>();
const id = (i: number) => i.toString(16).padStart(32, "0");
const token = (i: number) => String(i).padStart(43, "x");
const path = "/api/v1/desk/reading/project-index";
const now = Date.parse("2026-12-31T01:00:00Z");
const range = firstWeek("2026-12-31");
const view = discoveryView.parse({
  version: 5,
  scanned_at: now,
  partial: false,
  dismissed: false,
  scan_enabled: true,
  scan_locations: ["system"],
  apps: [
    {
      key: "codex",
      native: "codex_history",
      title: "Codex",
      scope: "仅本机研究问答",
    },
  ],
});
const choice = { mode: "native" as const, app: "codex" };
const primary = source.parse({
  id: id(1),
  app_key: "codex",
  version: 2,
  kind: "codex_history",
  enabled: true,
  automatic: false,
  label: "Codex",
  location: "",
  schedule: { mode: "manual" },
  project_id: null,
  next_collection_at: null,
  last_attempt: null,
  last_success: null,
  recent: null,
});
const secondary = source.parse({
  ...primary,
  id: id(2),
  app_key: "claude",
  label: "Claude Code",
  kind: "claude_history",
});
const job = {
  id: id(3),
  source_id: primary.id,
  created_at: now,
  state: "queued",
  started_at: null,
  finished_at: null,
  message: "",
  reason: "",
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
  window: {
    mode: range.mode,
    timezone: "Asia/Shanghai",
    as_of: now,
    start_date: "2026-12-25",
    end_date: "2026-12-31",
    limited_by_grant: false,
    resumed: false,
    outside: 0,
    undated: 0,
    answers_withheld: 0,
  },
};
const receipt = {
  version: view.version + 1,
  sources: [{ ...primary, recent: job }],
};
const grants = [primary, secondary];
const providers = grants.map((s) => ({
  app: s.app_key!,
  source_id: s.id,
  label: s.label,
  version: s.version,
  status: "found" as const,
}));
const hint = (n: number, idx: number, name = "虚构星海", time = now) => {
  const { source_id, version, label, app } = providers[idx];
  return {
    id: token(n),
    app,
    source_id,
    version,
    app_label: label,
    label: name + " · " + label,
    evidence: "workspace" as const,
    latest_at: time,
  };
};
const a = hint(1, 0),
  b = hint(2, 1, "虚构星海", now - 2000);
const c = { ...hint(3, 1, "虚构山谷", now - 1000), label: "虚构山谷" };
const hints = hintReceipt.parse({
  schema_version: "project.hints.v1",
  providers,
  groups: [
    { name: "虚构星海", latest_at: now, items: [a, b] },
    { name: c.label, latest_at: c.latest_at, items: [c] },
  ],
  matched_count: 3,
  omitted_count: 0,
  selection_limit: 128,
  partial: false,
});
const entry = {
  id: id(17),
  name: "虚构星海",
  strength: "strong" as const,
  signals: ["虚构证据"],
  source_count: 2,
  latest_at: now,
  state: "pending" as const,
  project_id: null,
  possible_ids: [],
};
const root: ChoiceRoot = {
  id: id(16),
  version: 2,
  name: "虚构工作区",
  automatic: false,
  checked_at: now,
  issue: null,
  entries: [{ ...entry, parent_name: "虚构工作区", batch_block: null }],
};
const plan = {
  id: root.id,
  version: root.version,
  mode: "manual" as const,
  at: null,
  checked_at: now,
  attempted_at: now,
  next_check: null,
  issue: null,
  pending_count: 1,
  activities: [],
};
const matching = {
  root_id: root.id,
  version: root.version,
  matches: [{ entry_id: entry.id, hint_ids: [a.id, b.id], review: "eligible" }],
  unmatched: [],
};
const linked = {
  ...root,
  entries: [{ ...entry, project_id: id(18), state: "linked" }],
  automatic: true,
  version: root.version + 2,
};
const requestBody = (idx = 0) =>
  JSON.parse(fetcher.mock.calls[idx][1]?.body as string);
const result = (value: unknown, status = 200) =>
  fetcher.mockResolvedValueOnce(Response.json(value, { status }));
beforeEach(() => {
  fetcher.mockReset();
  vi.stubGlobal("fetch", fetcher);
  vi.stubGlobal("location", { pathname: "/today" });
});
afterEach(() => vi.unstubAllGlobals());

it("separates survey dates and explicit one-time project consent, including a reply without the capability", async () => {
  result(receipt);
  const data = await collectAndRecognize(view, [choice], range);
  expect(data.rows[0].recent.id).toBe(job.id);
  expect(data.projects).toBeUndefined();
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(requestBody()).toMatchObject({
    window: range,
    recognize_projects: true,
    choices: [{ ...choice, schedule: { mode: "manual" } }],
  });
  result(receipt);
  await collectOnce(view, [choice], range);
  expect(requestBody(1)).not.toHaveProperty("recognize_projects");
});
it("does not re-import when the project receipt names an unselected application", async () => {
  result({ ...receipt, projects: hints });
  await expect(
    collectAndRecognize(view, [choice], range),
  ).rejects.toMatchObject({ code: "stale" });
  expect(fetcher).toHaveBeenCalledTimes(1);
});
it("never consults histories for a file-only receipt or inactive grants", async () => {
  await expect(
    collectAndRecognize(
      view,
      [{ app: "other", mode: "ai_file", location: "/fictional/file.txt" }],
      range,
    ),
  ).rejects.toThrow();
  for (const grant of [
    { ...primary, enabled: false },
    { ...primary, project_id: id(4) },
    { ...primary, location: "/fictional" },
    { ...primary, app_key: null },
    { ...primary, kind: "ai_file" as const },
  ]) {
    await expect(recognizeGrants([grant])).rejects.toMatchObject({
      code: "stale",
    });
  }
  expect(fetcher).not.toHaveBeenCalled();
});
it("sends only the selected source references, no paths, searches or project names", async () => {
  result(hints);
  expect(await recognizeGrants(grants)).toEqual(hints);
  expect(requestBody()).toEqual({
    confirm: true,
    scope: "selected_projects_once",
    sources: providers.map(({ source_id, version }) => ({
      source_id,
      version,
    })),
  });
  expect(() =>
    checkedHints(hints, [primary, { ...secondary, version: 3 }]),
  ).toThrow();
  expect(() => checkedHints(hints, [primary, primary])).toThrow();
});
it("retains recent-first groups across apps and selects only filtered rows", () => {
  expect(filterHints(hints, "").flatMap((g) => g.items)).toEqual([a, b, c]);
  expect(filterHints(hints, "ＣＯＤＥＸ").flatMap((g) => g.items)).toEqual([a]);
  expect(filterHints(hints, "星海").flatMap((g) => g.items)).toEqual([a, b]);
  expect(toggleBatch([c.id], [a.id, b.id])).toEqual([c.id, a.id, b.id]);
  expect(toggleBatch([a.id, b.id, c.id], [a.id, b.id])).toEqual([c.id]);
  expect(
    toggleBatch(
      [],
      Array.from({ length: 180 }, (_, i) => token(i)),
    ),
  ).toHaveLength(128);
});
it("imports only checked app references in one call, without a workspace, location or automatic grant", async () => {
  const rows = [
    { hint_ids: [a.id, b.id], status: "added", project_id: id(6) },
    { hint_ids: [c.id], status: "missing", project_id: null },
  ];
  result({ schema_version: "project.import.v1", results: rows });
  const saved = await importSelected(hints, [a.id, b.id, c.id]);
  expect(saved).toEqual(rows);
  expect(saved.filter(joined)).toHaveLength(1);
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(fetcher.mock.calls[0][0]).toBe(path + "/import");
  expect(requestBody()).toEqual({
    scope: "follow_selected_once",
    confirm: true,
    selected: groupSelection(hints, [a.id, b.id, c.id]),
  });
  expect(JSON.stringify(requestBody())).not.toMatch(
    /虚构|Codex|Claude|root_id|location|automatic/,
  );
});

it("requires one decision per exception and never upgrades a registration to a verified project", async () => {
  const onlyName = hintReceipt.parse({
    ...hints,
    groups: [
      {
        name: "虚构星海",
        latest_at: now,
        items: [{ ...a, evidence: "registered" }],
      },
    ],
    matched_count: 1,
  });
  const sample = { hint_ids: [a.id], status: "added", project_id: id(10) };
  const emit = (item: object) =>
    result({ schema_version: "project.import.v1", results: [item] });
  await expect(
    importSelected(hints, [a.id, b.id], "follow_separately_once"),
  ).rejects.toThrow();
  await expect(importSelected(hints, [token(91)])).rejects.toThrow();
  await expect(importSelected(hints, [])).rejects.toThrow();
  expect(fetcher).not.toHaveBeenCalled();
  emit(sample);
  await expect(importSelected(onlyName, [a.id])).rejects.toMatchObject({
    code: "stale",
  });
  emit({ ...sample, status: "registered", project_id: null });
  const [name] = await importSelected(onlyName, [a.id]);
  expect(joined(name)).toBe(false);
  emit({ ...sample, status: "candidate" });
  const [weak] = await importSelected(hints, [a.id], "save_candidate_once");
  expect(weak.status).toBe("candidate");
  expect(joined(weak)).toBe(false);
  expect(requestBody(2).scope).toBe("save_candidate_once");
  emit(sample);
  await importSelected(hints, [a.id], "follow_separately_once");
  expect(requestBody(3).scope).toBe("follow_separately_once");
});

it("fails closed on partial, duplicate, malformed or substituted receipts and never falls back to the picker", async () => {
  const sample = {
    hint_ids: [a.id, b.id],
    status: "added",
    project_id: id(12),
  };
  const replies = [
    [{ ...sample, hint_ids: [a.id] }],
    [{ ...sample, hint_ids: [a.id, c.id] }],
    [{ ...sample, hint_ids: [b.id, b.id] }],
    [
      { ...sample, hint_ids: [a.id] },
      { ...sample, hint_ids: [b.id] },
    ],
    [{ ...sample, project_id: null }],
    [{ ...sample, status: "ignored" }],
    [{ ...sample, status: "candidate" }],
    [{ ...sample, status: "registered", project_id: null }],
    [{ ...sample, location: "/fictional" }],
    [{ ...sample, status: "unrecognized" }],
  ];
  for (const rows of replies) {
    result({ schema_version: "project.import.v1", results: rows });
    await expect(importSelected(hints, [a.id, b.id])).rejects.toMatchObject({
      code: "stale",
    });
  }
  for (const [status, code] of [
    [409, "project_list_stale"],
    [404, "not_found"],
  ] as const) {
    result({ error: { code, message: "模拟" } }, status);
    await expect(importSelected(hints, [a.id])).rejects.toMatchObject({ code });
  }
  expect(fetcher).toHaveBeenCalledTimes(replies.length + 2);
  expect(fetcher.mock.calls.every(([url]) => url === path + "/import")).toBe(
    true,
  );
});

it("expands an offered position only, binding the new selection to its application and version", async () => {
  const child = hint(100, 0, "虚构子项目");
  const nested = {
    ...hints,
    providers: [providers[0]],
    groups: [{ name: "虚构子项目", latest_at: now, items: [child] }],
    matched_count: 1,
  };
  result(nested);
  expect(await contentsOf(hints, a.id)).toEqual(nested);
  expect(fetcher.mock.calls[0][0]).toBe(path + "/contents");
  expect(requestBody()).toEqual({
    confirm: true,
    scope: "inspect_contents_once",
    selected: groupSelection(hints, [a.id]),
  });
  await expect(contentsOf(hints, token(99))).rejects.toThrow();
  expect(fetcher).toHaveBeenCalledTimes(1);
  for (const bad of [
    hints,
    { ...nested, providers: [providers[1]] },
    { ...nested, groups: [{ ...nested.groups[0], items: [a] }] },
    {
      ...nested,
      groups: [
        { ...nested.groups[0], items: [{ ...child, evidence: "registered" }] },
      ],
    },
    { ...nested, partial: true },
  ]) {
    result(bad);
    await expect(contentsOf(hints, a.id)).rejects.toMatchObject({
      code: "stale",
    });
  }
});

it("fits a full batch under the existing gateway cap and omits all raw identities", () => {
  const items = Array.from({ length: 128 }, (_, n) => hint(n, n % 2));
  const pool = hintReceipt.parse({
    ...hints,
    groups: [{ name: "虚构组合", items, latest_at: now }],
    matched_count: 128,
  });
  const selected = groupSelection(
    pool,
    items.map((i) => i.id),
  );
  expect(selected.map((s) => s.ids.length)).toEqual([64, 64]);
  const body = JSON.stringify({ confirm: true, version: 1, selected });
  expect(Buffer.byteLength(body)).toBeLessThanOrEqual(
    bodyLimit("reading/project-index/" + root.id + "/match", "POST"),
  );
  const direct = JSON.stringify({
    confirm: true,
    scope: "follow_selected_once",
    selected,
  });
  expect(Buffer.byteLength(direct)).toBeLessThanOrEqual(
    bodyLimit("reading/project-index/import", "POST"),
  );
  expect(body).not.toMatch(/虚构|Codex|Claude/);
  expect(() => groupSelection(hints, [a.id, a.id])).toThrow();
  expect(() => groupSelection(hints, [token(19)])).toThrow();
});
it("rejects inconsistent counts, secret paths, duplicate handles, mismatched providers and concealed partial results", () => {
  for (const invalid of [
    { ...hints, matched_count: 4 },
    { ...hints, matched_count: 4, omitted_count: 1 },
    { ...hints, providers: [providers[0]] },
    {
      ...hints,
      providers: providers.map((p) => ({ ...p, status: "unavailable" })),
    },
    ...[
      a,
      { ...b, version: 9 },
      { ...b, label: "/fictional/x" },
      { ...b, path: "/unknown" },
      { ...b, app_label: "其他" },
    ].map((row) => ({
      ...hints,
      groups: [{ name: "虚构星海", latest_at: now, items: [a, row, c] }],
    })),
  ])
    expect(hintReceipt.safeParse(invalid).success).toBe(false);
});
it("uses one exact folder for two references, never guesses an unmatched name", async () => {
  result(matching);
  const selected = await matchSelected(root, hints, [a.id, b.id]);
  expect(selected.matches).toHaveLength(1);
  expect(requestBody()).toEqual({
    confirm: true,
    version: root.version,
    selected: groupSelection(hints, [a.id, b.id]),
  });
  result({ ...matching, matches: [], unmatched: [b.id, a.id] });
  expect((await matchSelected(root, hints, [a.id, b.id])).matches).toEqual([]);
  expect(fetcher).toHaveBeenCalledTimes(2);
});
it("refuses a name-only registration as location proof and repeated source hits", async () => {
  const namesOnly = hintReceipt.parse({
    ...hints,
    groups: [
      { ...hints.groups[0], items: [a, { ...b, evidence: "registered" }] },
      hints.groups[1],
    ],
  });
  result(matching);
  await expect(
    matchSelected(root, namesOnly, [a.id, b.id]),
  ).rejects.toMatchObject({ code: "stale" });
  const one = {
    ...matching,
    matches: [{ ...matching.matches[0], hint_ids: [a.id] }],
    unmatched: [b.id],
  };
  result(one);
  expect(await matchSelected(root, namesOnly, [a.id, b.id])).toEqual(one);
  result({
    ...matching,
    matches: [{ ...matching.matches[0], hint_ids: [b.id, c.id] }],
  });
  await expect(matchSelected(root, hints, [b.id, c.id])).rejects.toMatchObject({
    code: "stale",
  });
  const weak: ChoiceRoot = {
    ...root,
    entries: [{ ...root.entries[0], strength: "weak", batch_block: "weak" }],
  };
  for (const review of ["eligible", "unavailable", "individual"]) {
    const reply = {
      ...matching,
      matches: [{ ...matching.matches[0], review }],
    };
    result(reply);
    if (review === "individual")
      expect(await matchSelected(weak, hints, [a.id, b.id])).toEqual(reply);
    else
      await expect(
        matchSelected(weak, hints, [a.id, b.id]),
      ).rejects.toMatchObject({ code: "stale" });
  }
});
it("selects by the new workspace identity even when names, times and display order tie", async () => {
  const existing = { ...root, id: id(7), entries: [] };
  const selected = { ...root, entries: [entry] };
  result({ roots: [existing, selected] });
  result({ roots: [root, existing] });
  expect((await inspectWorkspace([existing])).root).toEqual(root);
  expect(requestBody()).toEqual({ confirm: true, automatic: false });
  expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
    path + "/choose",
    path + "/choices",
  ]);
  result({ roots: [existing, selected, { ...existing, id: id(21) }] });
  await expect(inspectWorkspace([existing])).rejects.toMatchObject({
    code: "stale",
  });
  expect(fetcher).toHaveBeenCalledTimes(3);
});
it("stops on changed plans, stale refresh receipts and revoked workspaces before matching", async () => {
  const current = { ...root, version: root.version - 1 };
  const selected = { ...root, entries: [entry] };
  result({ roots: [{ ...selected, version: current.version }] });
  await expect(inspectWorkspace([current], current)).rejects.toMatchObject({
    code: "stale",
  });
  for (const roots of [
    [],
    [{ ...root, automatic: true }],
    [{ ...root, checked_at: now + 1 }],
    [{ ...root, version: root.version + 1 }],
  ]) {
    result({ roots: [selected] });
    result({ roots });
    await expect(inspectWorkspace([current], current)).rejects.toMatchObject({
      code: "stale",
    });
  }
  result({ roots: [selected] });
  result({ roots: [root] });
  expect((await inspectWorkspace([current], current)).root).toEqual(root);
  expect(
    fetcher.mock.calls.every(
      ([url]) =>
        String(url).endsWith("/refresh") || String(url).endsWith("/choices"),
    ),
  ).toBe(true);
});
it("stops on omitted, substituted or stale matches, including a grant revoked between steps", async () => {
  for (const r of [
    { ...matching, version: 1 },
    { ...matching, matches: [], unmatched: [a.id] },
    { ...matching, unmatched: [c.id] },
    { ...matching, matches: [{ ...matching.matches[0], entry_id: id(102) }] },
  ]) {
    result(r);
    await expect(
      matchSelected(root, hints, [a.id, b.id]),
    ).rejects.toMatchObject({ code: "stale" });
  }
  result(
    { error: { code: "project_source_unavailable", message: "已撤销" } },
    409,
  );
  await expect(matchSelected(root, hints, [a.id])).rejects.toMatchObject({
    code: "project_source_unavailable",
  });
  expect(
    fetcher.mock.calls.every(([url]) => String(url).endsWith("/match")),
  ).toBe(true);
});
it("requires exact eligibility before following and validates every linked folder in the receipt", async () => {
  for (const block of [
    "weak",
    "unavailable",
    "handled",
    "overlap",
    "similar",
  ] as const) {
    await expect(
      followProjects(
        { ...root, entries: [{ ...root.entries[0], batch_block: block }] },
        [entry.id],
        null,
      ),
    ).rejects.toThrow();
  }
  for (const invalid of [[], [id(34)], [entry.id, entry.id]])
    await expect(followProjects(root, invalid, null)).rejects.toThrow();
  await expect(followProjects(root, [entry.id], "25:00")).rejects.toThrow();
  expect(fetcher).not.toHaveBeenCalled();
  result({ roots: [linked] });
  expect(await followProjects(root, [entry.id], "09:00")).toEqual([id(18)]);
  expect(requestBody()).toEqual({
    confirm: true,
    version: root.version,
    entry_ids: [entry.id],
    follow: true,
    daily_at: "09:00",
  });
  result({ roots: [{ ...linked, entries: [] }] });
  await expect(followProjects(root, [entry.id], "09:00")).rejects.toMatchObject(
    { code: "stale" },
  );
});
it("preserves a prior plan for a later arrival and needs explicit null to pause", async () => {
  result({ roots: [{ ...linked, version: root.version + 1 }] });
  expect(
    await followProjects({ ...root, automatic: true }, [entry.id], null),
  ).toEqual([id(18)]);
  expect(requestBody().daily_at).toBeNull();
  const daily = {
    ...plan,
    mode: "daily" as const,
    at: "09:00",
    next_check: now + 86400000,
  };
  result({
    roots: [{ ...plan, version: plan.version + 1 }],
    new_entry_ids: [],
  });
  await setDaily(daily, null);
  expect(requestBody(1)).toEqual({
    confirm: true,
    version: plan.version,
    at: null,
  });
  expect(
    dailyStatus.safeParse({
      roots: [{ ...daily, at: null }],
      new_entry_ids: [],
    }).success,
  ).toBe(false);
});
it("joins only a coherent schedule and identifies new items separately from initial unchecked items", async () => {
  const before = { roots: [plan], new_entry_ids: [] };
  const after = { roots: [plan], new_entry_ids: [entry.id] };
  result(before);
  result({ roots: [root] });
  expect((await readChecks(new AbortController().signal)).earlier).toEqual([
    entry.id,
  ]);
  expect(fetcher.mock.calls.map(([url, req]) => [url, req?.method])).toEqual([
    [path + "/daily", "GET"],
    [path + "/choices", "GET"],
  ]);
  expect(joinChecks(after, [root]).arrivals).toEqual([
    { id: entry.id, name: entry.name },
  ]);
  expect(joinChecks(after, [root]).earlier).toEqual([]);
  for (const mismatch of [
    [],
    [{ ...root, version: 1 }],
    [{ ...root, automatic: true }],
    [{ ...root, entries: [] }],
  ]) {
    expect(() => joinChecks(after, mismatch)).toThrow();
  }
  expect(() =>
    joinChecks({ ...after, new_entry_ids: [id(88)] }, [root]),
  ).toThrow();
});
it("never guesses an empty list while loading or when a followed project exists", () => {
  expect(isProjectEmpty(undefined)).toBe(false);
  expect(isProjectEmpty([])).toBe(true);
  expect(isProjectEmpty([{ following: false }])).toBe(true);
  expect(isProjectEmpty([{ following: true }, { following: false }])).toBe(
    false,
  );
});
it("requires a fresh manual folder preview and transmits no raw folder or source stats", async () => {
  const folder = {
    schema_version: "project.folder.v1" as const,
    id: id(64),
    name: "虚构手动",
    folder: "虚构目录",
    source_count: 12,
    strength: "strong" as const,
  };
  result(folder);
  const preview = await chooseManualFolder(" 虚构手动 ");
  expect(preview).toEqual(folder);
  expect(requestBody()).toEqual({ name: folder.name, confirm: true });
  expect(fetcher).toHaveBeenCalledTimes(1);
  await expect(
    confirmManualFolder({ ...preview, strength: "weak" }),
  ).rejects.toMatchObject({ code: "stale" });
  expect(fetcher).toHaveBeenCalledTimes(1);
  result({ error: { code: "project_selection_stale", message: "过期" } }, 409);
  await expect(confirmManualFolder(preview)).rejects.toMatchObject({
    code: "project_selection_stale",
  });
  expect(requestBody(1)).toEqual({
    name: folder.name,
    id: folder.id,
    confirm: true,
  });
  result({ discarded: false });
  expect(await forgetManualFolder(preview.id)).toEqual({ discarded: false });
  expect(requestBody(2)).toEqual({ id: folder.id, confirm: true });
  expect(fetcher.mock.calls.map(([url]) => url)).toEqual(
    ["preview", "confirm", "cancel"].map((part) => path + "/manual/" + part),
  );
  for (const invalid of [
    { ...folder, folder: "/tmp/file" },
    { ...folder, source_count: 0 },
    { ...folder, name: "其他" },
    { ...folder, location: "/tmp" },
  ]) {
    result(invalid);
    await expect(chooseManualFolder(folder.name)).rejects.toMatchObject({
      code: "stale",
    });
  }
});
it("does not create an unnamed project or attach a file to an unfollowed project", async () => {
  await expect(saveCandidate(" ")).rejects.toMatchObject({
    code: "invalid_input",
  });
  await expect(chooseManualFolder(" ")).rejects.toMatchObject({
    code: "invalid_input",
  });
  await expect(
    grantProgress(
      { id: id(32), following: false } as Summary,
      "/fictional/进度.md",
      "09:00",
    ),
  ).rejects.toThrow();
  expect(fetcher).not.toHaveBeenCalled();
});

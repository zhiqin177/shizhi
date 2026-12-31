// @vitest-environment node
import { beforeEach, expect, it, vi } from "vitest";
import {
  addCandidates,
  choices,
  eligible,
  filterChoices,
  getChoices,
  getPending,
  type Choice,
  type ChoiceRoot,
} from "@/lib/project-choices";

const id = (n: number) => n.toString(16).padStart(32, "0");
const entry = (i: number, changes: Partial<Choice> = {}): Choice => ({
  id: id(i),
  name: "虚构项目" + i,
  strength: "strong",
  source_count: 2,
  signals: ["虚构证据"],
  latest_at: 10_000 - i,
  parent_name: i < 45 ? "虚构甲组" : "虚构乙组",
  batch_block: null,
  state: "pending",
  project_id: null,
  possible_ids: [],
  ...changes,
});
const root: ChoiceRoot = {
  id: id(123),
  version: 4,
  checked_at: 5,
  automatic: false,
  issue: null,
  name: "虚构工作区",
  entries: Array.from({ length: 60 }, (_, i) => entry(i)),
};
const path = "/api/v1/desk/reading/project-index";
const request = vi.fn<typeof fetch>();
beforeEach(() => {
  request.mockReset();
  vi.stubGlobal("location", { pathname: "/today" });
  vi.stubGlobal("fetch", request);
});

it("loads a count and choices only, without a picker, scan, or schedule change", async () => {
  request.mockResolvedValueOnce(Response.json({ count: 60 }));
  request.mockResolvedValueOnce(Response.json({ roots: [root] }));
  expect(await getPending()).toEqual({ count: 60 });
  expect((await getChoices()).roots).toEqual([root]);
  expect(request.mock.calls.map(([url, init]) => [url, init?.method])).toEqual([
    [path + "/pending", "GET"],
    [path + "/choices", "GET"],
  ]);
});

it("selects the filtered set across pages with a partial and reversible selection", () => {
  const entries = [...root.entries];
  entries[2] = entry(2, { strength: "weak", batch_block: "weak" });
  entries[22] = entry(22, { batch_block: "similar" });
  entries[43] = entry(43, { state: "ignored", batch_block: "handled" });
  const scope = { ...root, entries };
  const filter = (ids: Set<string>, limit = 20) =>
    filterChoices(scope, "pending", " 甲组 ", limit, ids);
  const data = filter(new Set());
  expect([
    data.rows.length,
    data.visible.length,
    data.available.length,
    data.individual,
  ]).toEqual([44, 20, 42, 2]);
  const selected = new Set(data.available.map((row) => row.id));
  expect(filter(selected).picked).toEqual(data.available);
  expect(filter(selected).hidden).toBe(23);
  selected.delete(id(0));
  selected.delete(id(41));
  expect(filter(selected).picked.length).toBe(40);
  expect(filter(selected).hidden).toBe(22);
  expect(filter(selected, 60).hidden).toBe(0);
  expect(filterChoices(scope, "all", "乙组", 20, selected).picked).toEqual([]);
  expect(
    filterChoices(scope, "pending", "项目３５", 20, selected).picked.map(
      (row) => row.id,
    ),
  ).toEqual([id(35)]);
  selected.clear();
  expect(filter(selected).picked).toEqual([]);
  expect(request).not.toHaveBeenCalled();
});

it.each([
  { state: "linked", project_id: id(7) },
  { state: "ignored" },
  { state: "missing" },
  { strength: "weak" },
  { possible_ids: [id(77)] },
  { batch_block: "similar" },
  { batch_block: "overlap" },
  { batch_block: "unavailable" },
] as Partial<Choice>[])(
  "keeps unsuitable rows out of the batch %#",
  async (change) => {
    const row = entry(4, change);
    expect(eligible(root, row)).toBe(false);
    await expect(
      addCandidates({ ...root, entries: [row] }, [row.id]),
    ).rejects.toMatchObject({ code: "stale" });
    expect(request).not.toHaveBeenCalled();
  },
);

it("rejects missing, duplicate, out-of-scope and stale selections locally", async () => {
  for (const ids of [[], [id(3), id(3)], [id(122)]])
    await expect(addCandidates(root, ids)).rejects.toThrow();
  for (const change of [{ issue: "过期" }, { overlap: true }])
    await expect(
      addCandidates({ ...root, ...change }, [id(1)]),
    ).rejects.toThrow();
  expect(request).not.toHaveBeenCalled();
});

function receipt(version = 5, length = 2, duplicate = false) {
  return Response.json({
    roots: [
      {
        ...root,
        version,
        entries: Array.from({ length }, (_, i) => {
          const item = entry(i);
          return {
            id: item.id,
            name: item.name,
            strength: item.strength,
            signals: item.signals,
            source_count: item.source_count,
            latest_at: item.latest_at,
            possible_ids: [],
            state: "linked",
            project_id: id(500 + (duplicate ? 0 : i)),
          };
        }),
      },
    ],
  });
}

it("submits just one versioned set of opaque IDs and checks every reply", async () => {
  const selected = [id(1), id(0)];
  request.mockResolvedValueOnce(receipt());
  await addCandidates(root, selected);
  const [url, init] = request.mock.calls[0];
  expect(url).toBe(path + "/" + root.id + "/add-candidates");
  expect(init?.method).toBe("POST");
  expect(JSON.parse(String(init?.body))).toEqual({
    version: 4,
    confirm: true,
    entry_ids: selected,
  });
  for (const bad of [receipt(5, 1), receipt(4), receipt(5, 2, true)]) {
    request.mockResolvedValueOnce(bad);
    await expect(addCandidates(root, selected)).rejects.toMatchObject({
      code: "stale",
    });
  }
  expect(request).toHaveBeenCalledTimes(4);
});

it("rejects paths, leaking metadata and incomplete choice replies", () => {
  for (const change of [
    { parent_name: "绝对/路径" },
    { parent_name: "相对\\路径" },
    { parent_name: "" },
    { source_count: 0 },
    { location: "未授权" },
    { batch_block: undefined },
  ])
    expect(
      choices.safeParse({
        roots: [{ ...root, entries: [{ ...entry(1), ...change }] }],
      }).success,
    ).toBe(false);
});

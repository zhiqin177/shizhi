// @vitest-environment node
import { describe, expect, it, vi } from "vitest";
import { allowed } from "@/lib/gateway";
import {
  changeSetting,
  readCandidates,
  readPolicy,
  readRevisions,
  reviewCopy,
  reviewProgress,
  reviewSummary,
  withdraw,
  type DevicePolicy,
} from "@/lib/device-policy";

const device = "a".repeat(32),
  source = "b".repeat(32),
  slot = "c".repeat(32);
const url = "/api/v1/journal/phones/" + device + "/scope";
const signal = new AbortController().signal;
const view = {
  schema_version: "phone.scope.v1" as const,
  version: 7,
  legacy: false,
  public_news: true,
  projects: true,
  research: true,
  summaries: [],
};
const scope: DevicePolicy = {
  ...view,
  phoneId: device,
  copies: [],
  progress: [],
};
const item = {
  id: source,
  title: "虚构档案",
  version: 2,
  intro_version: 0,
  updated_at: 1798400000000,
};
const preview = { preview_id: "e".repeat(64), replaces: false };
const summary = "初步核实，尚待复查。";
const summaryPreview = {
  schema_version: "phone.summary.preview.v1",
  ...preview,
  title: "研究摘要",
  summary,
};
const versions = { progress: "1".repeat(64), due: "2".repeat(64) };
const progress = {
  alias: "新叶",
  stage: "",
  latest: "基本核对完成",
  next: "",
  due: "",
  updated: "",
  history: [],
};
const project = { source_id: source, source_version: 2, intro_version: 1 };
const copyPreview = {
  schema_version: "phone.copy.preview.v1",
  ...preview,
  version: 7,
  article_id: source,
  article_version: 2,
  title: item.title,
  text: "虚构公开正文",
  approved: false,
};
const copyResult = {
  schema_version: "phone.copy.result.v1",
  version: 8,
  article_id: source,
  approved: true,
};
const approved = { article_id: source, article_version: 2, title: item.title };

function replies(...data: unknown[]) {
  const events: { url: string; method: string; data?: object }[] = [];
  vi.stubGlobal("location", { pathname: "/devices" });
  vi.stubGlobal("fetch", async (path: string, options: RequestInit) => {
    const body = options.body ? JSON.parse(String(options.body)) : undefined;
    events.push({ url: path, method: options.method!, data: body });
    if (!data.length) throw new Error("Unplanned request");
    return Response.json(data.shift());
  });
  return events;
}

describe("desktop grants are explicit, exact and local", () => {
  const routes = {
    GET: ["", "/progress", "/copies"],
    PUT: ["/setting"],
    POST: [
      "/candidates",
      "/summaries/preview",
      "/summaries/confirm",
      "/progress/versions",
      "/progress/preview",
      "/progress",
      "/copies/preview",
      "/copies",
    ],
    DELETE: ["/summaries/" + slot, "/copies/" + source],
  };
  for (const [method, paths] of Object.entries(routes)) {
    it.each(paths)("allows only " + method + " on scope%s", (suffix) => {
      const path = url + suffix;
      const permit = (p: string, m = method, q = "") =>
        allowed(p, m, new URLSearchParams(q));
      expect(permit(path)).toBe(true);
      for (const bad of [
        path + "/",
        path + "/new",
        path.replace(device, device.slice(1)),
        path.replace(device, device.toUpperCase()),
        ...["", "desk/", "phone/", "reader/"].map((prefix) =>
          path.replace("journal/", prefix),
        ),
      ])
        expect(permit(bad)).toBe(false);
      for (const verb of ["GET", "PUT", "POST", "DELETE", "PATCH", "OPTIONS"]) {
        expect(permit(path, verb)).toBe(
          (routes[verb as keyof typeof routes] ?? []).includes(suffix),
        );
      }
      expect(permit(path, method, "confirm=true")).toBe(false);
    });
  }
  it("keeps the legacy bulk and preview-optional desktop routes out of the gateway", () => {
    for (const [method, suffix] of [
      ["PUT", ""],
      ["POST", "/summaries"],
      ["DELETE", "/progress/" + slot],
      ["POST", "/copies/confirm"],
      ["GET", "/candidates"],
      ["POST", "/setting"],
    ]) {
      expect(allowed(url + suffix, method, new URLSearchParams())).toBe(false);
    }
  });
  it("does not read modern projections for legacy and requires a separate all-off transition", async () => {
    const legacy = { ...view, legacy: true };
    const closed = {
      ...view,
      version: 8,
      research: false,
      projects: false,
      public_news: false,
    };
    const events = replies(legacy, closed);
    const before = await readPolicy(device, signal);
    await expect(changeSetting(before, "research")).rejects.toMatchObject({
      status: 409,
    });
    await expect(
      readCandidates(before, "projects", "", 0, signal),
    ).rejects.toMatchObject({ status: 409 });
    await changeSetting(before, "upgrade");
    expect(events).toEqual([
      { url, method: "GET" },
      {
        url: url + "/setting",
        method: "PUT",
        data: { version: 7, setting: "upgrade", enabled: false, confirm: true },
      },
    ]);
  });
  it("detects any extra enabled scope before accepting the setting response", async () => {
    const events = replies({ ...view, version: 8 });
    await expect(
      changeSetting({ ...scope, research: false, projects: false }, "research"),
    ).rejects.toMatchObject({ status: 409 });
    expect(events[0].data).toEqual({
      setting: "research",
      enabled: true,
      confirm: true,
      version: 7,
    });
  });
  it("rejects a mixed receipt page or duplicate article IDs", async () => {
    for (const [version, items] of [
      [8, [approved]],
      [7, [approved, approved]],
    ]) {
      replies(
        { ...view, projects: false },
        { schema_version: "phone.copies.v1", version, items },
      );
      await expect(readPolicy(device, signal)).rejects.toMatchObject({
        status: 409,
      });
    }
  });
  it("accepts only metadata for the requested kind, offset and revision", async () => {
    const page = {
      schema_version: "phone.candidates.v1",
      kind: "research",
      version: 7,
      offset: 0,
      more: false,
      items: [item],
    };
    const events = replies(
      page,
      { ...page, offset: 12 },
      { ...page, items: [{ ...item, body: "unused" }] },
    );
    const fetch = () => readCandidates(scope, "research", "虚构", 0, signal);
    expect((await fetch()).items).toEqual([item]);
    await expect(fetch()).rejects.toMatchObject({ status: 409 });
    await expect(fetch()).rejects.toMatchObject({ code: "stale" });
    expect(
      events.every((e) => e.url === url + "/candidates" && e.method === "POST"),
    ).toBe(true);
  });
  it("never approves a changed preview, wrong label or unexpected replacement", async () => {
    for (const wrong of [
      { summary: "已被修改" },
      { title: "项目摘要" },
      { replaces: true },
    ]) {
      const events = replies({ ...summaryPreview, ...wrong });
      await expect(
        reviewSummary(scope, "research", item, summary),
      ).rejects.toMatchObject({ status: 409 });
      expect(events).toHaveLength(1);
    }
  });
  it.each(["research", "projects"] as const)(
    "only commits the previewed %s text and versions",
    async (kind) => {
      const shared = { kind, source_id: source, source_version: 2, summary };
      const result = {
        ...view,
        version: 8,
        summaries: [{ ...shared, id: slot }],
      };
      const events = replies(
        {
          ...summaryPreview,
          title: kind === "research" ? "研究摘要" : "项目摘要",
        },
        result,
      );
      const checked = await reviewSummary(scope, kind, item, summary);
      const draft = { ...shared, version: 7, intro_version: 0 };
      expect(events).toEqual([
        { url: url + "/summaries/preview", method: "POST", data: draft },
      ]);
      await checked.confirm();
      expect(events[1]).toEqual({
        url: url + "/summaries/confirm",
        method: "POST",
        data: { ...draft, confirm: true, preview_id: preview.preview_id },
      });
      expect(JSON.stringify(events)).not.toContain(item.title);
    },
  );
  it("keeps both project scopes and dates independent and never infers a date", async () => {
    const events = replies(
      {
        schema_version: "phone.progress.selection.v1",
        version: 7,
        ...project,
        scope_versions: versions,
      },
      { schema_version: "phone.progress.preview.v1", ...preview, progress },
      {
        schema_version: "phone.progress.v1",
        version: 8,
        items: [{ id: slot, ...project, progress }],
      },
    );
    const choice = { ...item, intro_version: 1 };
    const versionPair = await readRevisions(scope, choice, signal);
    const draft = { ...progress };
    const checked = await reviewProgress(scope, choice, versionPair, draft);
    draft.due = "2027-04-21";
    versionPair.due = "9".repeat(64);
    await checked.confirm();
    expect(events[0].data).toEqual({ version: 7, ...project });
    const data = { version: 7, ...project, progress, scope_versions: versions };
    expect(events[1].data).toEqual(data);
    expect(events[2].data).toEqual({
      ...data,
      preview_id: preview.preview_id,
      confirm: true,
    });
  });
  it("rejects an unrequested date or original change", async () => {
    replies(
      {
        schema_version: "phone.progress.preview.v1",
        ...preview,
        progress: { ...progress, due: "2027-02-02" },
      },
      { ...copyPreview, article_id: device },
      { ...copyPreview, approved: true },
    );
    await expect(
      reviewProgress(scope, item, versions, progress),
    ).rejects.toMatchObject({ status: 409 });
    await expect(reviewCopy(scope, item, signal)).rejects.toMatchObject({
      status: 409,
    });
    await expect(reviewCopy(scope, item, signal)).rejects.toMatchObject({
      status: 409,
    });
  });
  it("checks the single article and sends only the receipt on approval", async () => {
    const events = replies(copyPreview, copyResult);
    const checked = await reviewCopy(scope, item, signal);
    expect(checked.text).toBe(copyPreview.text);
    expect(events).toHaveLength(1);
    await checked.confirm();
    const data = { version: 7, article_id: source, article_version: 2 };
    expect(events).toEqual([
      { url: url + "/copies/preview", method: "POST", data },
      {
        url: url + "/copies",
        method: "POST",
        data: { ...data, preview_id: preview.preview_id, confirm: true },
      },
    ]);
  });
  it("viewing an approved original never confirms it again", async () => {
    const events = replies({ ...copyPreview, approved: true });
    const checked = await reviewCopy(
      { ...scope, copies: [approved] },
      item,
      signal,
    );
    await expect(checked.confirm()).rejects.toMatchObject({ status: 409 });
    expect(events).toHaveLength(1);
  });
  it("removes only local approved slots, including stale original receipts", async () => {
    const receipt = { article_id: source, article_version: null, title: null };
    const current = { id: slot, ...project, progress };
    const events = replies(
      { ...copyResult, approved: false },
      { ...view, version: 8 },
    );
    await expect(withdraw(scope, receipt)).rejects.toMatchObject({
      status: 409,
    });
    await expect(withdraw(scope, current)).rejects.toMatchObject({
      status: 409,
    });
    await withdraw({ ...scope, copies: [receipt] }, receipt);
    await withdraw({ ...scope, progress: [current] }, current);
    expect(events).toEqual(
      ["/copies/" + source, "/summaries/" + slot].map((suffix) => ({
        url: url + suffix,
        method: "DELETE",
        data: { version: 7, confirm: true },
      })),
    );
  });
});

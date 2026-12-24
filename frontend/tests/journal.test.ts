import { describe, expect, it, vi } from "vitest";
import { allowed } from "@/lib/gateway";
import { bodyLimit } from "@/lib/management";
import {
  editionSchema,
  matchingDay,
  matchesEdition,
  forIssue,
  sourceUrl,
  validTime,
} from "@/lib/editions";
import { deskLink, readLocation } from "@/lib/reading-links";
import { phoneLink, pageFor } from "@/phone/route";
import { parseOffer } from "@/phone/transport";
import {
  choicesSchema,
  devicesSchema,
  newsSchema,
  bookmarkSchema,
  journal,
} from "@/lib/journal";
import {
  checkedPreferences,
  horizon,
  preferencesDraft,
} from "@/lib/preferences";
import { collectMethod, draftMethod } from "@/lib/authored-method";
import {
  key,
  other,
  topic,
  evidence,
  empty,
  chosen,
  method,
  devices,
  lunch,
  noon,
  hour,
  evening,
  issue,
  live,
} from "./journal-samples";

const route = (method: string, name: string, q = "") =>
  allowed("/api/v1/journal/" + name, method, new URLSearchParams(q));
const pic = "phones/qr/" + key + ".png";
const entry = "news/" + key,
  save = "bookmarks/" + key;
describe("scoped journal gateway", () => {
  it.each([
    ["GET", "briefs", "before=123&cutoff=120&news_offset=12&offset=20"],
    ["GET", "phones"],
    ["GET", pic],
    ["POST", "phones/code"],
    ["DELETE", "phones/code"],
    ["POST", "phones/confirm"],
    ["DELETE", "phones/" + key],
    ["GET", "preferences"],
    ["PUT", "preferences"],
    ["DELETE", "preferences"],
    ["POST", "preferences/pause"],
    ["GET", "news", "q=报告&channel=community"],
    ["GET", entry, "offset=16"],
    ["PUT", entry + "/evidence"],
    ["DELETE", entry],
    ["GET", "methods", "q=产品评测"],
    ["GET", "bookmarks", "q=字幕&project_id=" + key],
    ["PUT", save],
    ["PUT", "bookmarks/launch"],
    ["DELETE", save],
  ])("allows %s %s", (method: string, name: string, q?: string) =>
    expect(route(method, name, q)).toBe(true),
  );
  it.each([
    ["GET", "briefs", "cutoff=0"],
    ["GET", "briefs", "offset=-1"],
    ["GET", "briefs", "offset=10000001"],
    ["GET", "briefs", "before=253402300800000"],
    ["GET", "briefs", "before=1&before=2"],
    ["GET", "briefs", "invite=1"],
    ["GET", "phones", "no_cache=yes"],
    ["GET", "phones/qr/" + key + ".jpg"],
    ["GET", pic, "cache=1"],
    ["POST", pic],
    ["GET", "phones/confirm"],
    ["DELETE", "phones/" + key, "confirm=true"],
    ["GET", "news", "q=a&q=b"],
    ["GET", "news", "channel=any"],
    ["GET", "news", "q=line%0Abreak"],
    ["GET", "news", "q=" + "字".repeat(141)],
    ["GET", entry, "channel=official"],
    ["GET", "bookmarks", "project_id=1"],
    ["GET", "methods", "offset=0"],
    ["PUT", "bookmarks/123"],
    ["DELETE", "bookmarks/" + "a".repeat(33)],
    ["POST", "reading"],
    ["POST", "pair"],
    ["POST", "jobs"],
    ["POST", "phones/" + key],
    ["PUT", "news/" + key],
    ["GET", "constructor"],
    ["GET", "__proto__"],
    ["GET", "preferences/pause"],
    ["PATCH", "preferences"],
    ["DELETE", "methods"],
  ])("blocks %s %s %s", (method: string, name: string, q?: string) =>
    expect(route(method, name, q)).toBe(false),
  );
  it("only enlarges a full personal recipe form", () => {
    expect(bodyLimit(save, "PUT")).toBe(24576);
    expect(bodyLimit(save, "DELETE")).toBe(8192);
    expect(bodyLimit("bookmarks/launch", "PUT")).toBe(8192);
    expect(bodyLimit("phones/confirm", "POST")).toBe(8192);
  });
});
describe("two fixed editions and independent pagination", () => {
  it("selects only the other issue on the same Shanghai day", () => {
    expect(
      matchingDay({
        ...issue,
        history: [evening, lunch, { ...evening, cutoff: noon - 18 * hour }],
      }),
    ).toEqual([lunch, evening]);
    expect(matchingDay({ ...live, latest: null })).toEqual([]);
    expect(forIssue(noon).before).toBe(noon + 12 * hour - 1);
  });
  it("validates frozen and live periods, respecting exact page offsets", () => {
    expect(editionSchema.parse(issue)).toEqual(issue);
    expect(matchesEdition(issue, forIssue(evening.cutoff))).toBe(true);
    expect(matchesEdition(live, {})).toBe(true);
    expect(matchesEdition(issue, { offset: 1, cutoff: evening.cutoff })).toBe(
      false,
    );
    expect(
      matchesEdition(issue, { news_offset: 1, cutoff: evening.cutoff }),
    ).toBe(false);
    expect(
      matchesEdition(issue, { cutoff: evening.cutoff, before: noon }),
    ).toBe(false);
  });
  it.each([
    { history: [lunch, evening] },
    { history: [lunch, lunch] },
    { news_total: 0 },
    { total: 0 },
    { next_at: noon },
    { start_at: noon + hour },
    { issue: { ...evening, kind: "noon" } },
    { latest: { ...evening, created_at: noon } },
    { items: [{ ...issue.items[0], category: null }] },
    { news: [{ ...issue.news[0], kind: null }] },
  ])("rejects inconsistent issue projections %#", (bad) =>
    expect(editionSchema.safeParse({ ...issue, ...bad }).success).toBe(false),
  );
  it("preserves the current period in browser history, with no second fetch token", () => {
    const q = { ...forIssue(noon), offset: 20, news_offset: 12 };
    const [url, search] = deskLink(q).split("?");
    expect(url).toBe("/briefs/" + noon);
    expect(
      readLocation(new URLSearchParams(search), String(noon), false),
    ).toEqual(q);
    expect(pageFor(phoneLink(q))).toEqual({ view: "issue", query: q });
    expect(pageFor(phoneLink({ before: noon }, true))).toEqual({
      view: "history",
      query: { before: noon },
    });
    expect(pageFor("#live?news_offset=12")).toEqual({
      view: "live",
      query: { news_offset: 12 },
    });
    expect(deskLink({})).toBe("/briefs?live=1");
  });
  it.each(["undefined", "0", "01", "3.0", "-1", "253402300800000", "x", "1e2"])(
    "rejects invalid periods %s",
    (s) => {
      expect(validTime(s)).toBe(false);
      expect(readLocation(new URLSearchParams(), s, false)).toBeNull();
      expect(pageFor("#issue/" + s).view).toBe("home");
    },
  );
  it("ignores non-reading operations in fragments", () => {
    expect(pageFor("#live?operation=logout&cutoff=123")).toEqual({
      view: "live",
      query: {},
    });
    expect(pageFor("#history?before=4&offset=2").query).toEqual({ before: 4 });
    expect(pageFor("#live?offset=1.1").view).toBe("home");
  });
  it.each([
    "javascript:void(0)",
    "http://example.org",
    " https://example.org",
    "https://a:b@site.org/",
    "file:///tmp",
    "https://localhost",
    "https://a.local",
    "https://fixture.example/test",
    "https://a.org\\b",
    "https://abc.org/\n",
  ])("blocks unsupported reference %s", (link) =>
    expect(sourceUrl(link)).toBeUndefined(),
  );
  it("retains valid external HTTPS references", () =>
    expect(sourceUrl("https://example.org/news")).toBe(
      "https://example.org/news",
    ));
});
describe("journal responses", () => {
  const news = { groups: [topic], offset: 0, total: 1, personalized: false };
  it("rejects cross-version references and archived items", () => {
    expect(newsSchema.safeParse(news).success).toBe(true);
    for (const g of [
      { ...topic, references: [other] },
      { ...topic, topic: "新版" },
      { ...topic, evidence: [{ ...evidence, archived: true }] },
    ])
      expect(newsSchema.safeParse({ ...news, groups: [g] }).success).toBe(
        false,
      );
  });
  it("a bookmark cannot point to an unrelated method", () => {
    const card = {
      target: "launch",
      version: 1,
      title: "方法",
      excerpt: "材料",
      source: "本人整理",
      url: "",
      kind: "method",
      project_id: null,
      project_name: null,
      method,
      evidence: null,
      updated_at: noon,
    };
    expect(bookmarkSchema.safeParse(card).success).toBe(true);
    expect(bookmarkSchema.safeParse({ ...card, target: "retro" }).success).toBe(
      false,
    );
    expect(bookmarkSchema.safeParse({ ...card, kind: "recipe" }).success).toBe(
      false,
    );
  });
  it("rejects an answer for a different page or a personalized explicit search", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ ...news, personalized: true })),
    );
    const signal = new AbortController().signal;
    await expect(journal.news("语音", "", 0, signal)).rejects.toMatchObject({
      code: "stale",
    });
    await expect(journal.news("", "", 8, signal)).rejects.toMatchObject({
      code: "stale",
    });
  });
  it("accepts only a same-origin offer, and only before scanning", () => {
    const g = devices.grant!;
    expect(devicesSchema.parse(devices)).toEqual(devices);
    const fragment = new URL(g.url!).hash;
    expect(parseOffer(fragment)?.id).toBe(key);
    expect(parseOffer(fragment + "a")).toBeNull();
    expect(parseOffer("#offer=" + key)).toBeNull();
    for (const patch of [
      { mode: "disabled" },
      { mode: "relay" },
      { url: "http://localhost:4567" },
      { grant: { ...g, id: other } },
      { grant: { ...g, requested: true } },
      { grant: { ...g, url: null } },
    ]) {
      expect(devicesSchema.safeParse({ ...devices, ...patch }).success).toBe(
        false,
      );
    }
    expect(
      devicesSchema.safeParse({
        ...devices,
        grant: { ...g, requested: true, url: null },
      }).success,
    ).toBe(true);
  });
  it("enforces opaque grant id and explicit confirmation; never retries", async () => {
    const fn = vi.fn(async (_: string, init: RequestInit) => {
      expect(JSON.parse(String(init.body))).toEqual({
        confirm: true,
        grant_id: key,
        digits: "000000",
      });
      return Response.json(
        { error: { code: "wrong_digits", message: "do not show" } },
        { status: 422 },
      );
    });
    vi.stubGlobal("fetch", fn);
    await expect(journal.approve(key, "000000")).rejects.toMatchObject({
      code: "wrong_digits",
    });
    expect(fn).toHaveBeenCalledOnce();
  });
  it("rejects an unrelated or unapproved phone", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          id: other,
          label: "手机",
          created_at: noon,
          expires_at: noon + hour,
          revoked_at: null,
          state: "active",
        }),
      ),
    );
    await expect(journal.approve(key, "000000")).rejects.toMatchObject({
      code: "stale",
    });
  });
});
describe("explicit preferences", () => {
  it.each([
    { prefer: ["x"], reduce: ["y"], days: null },
    { prefer: [], reduce: [], days: 0 },
    { prefer: [], reduce: ["图像"], days: 30 },
  ])("round-trips settings %#", (p) => {
    const initial = { ...chosen, ...p };
    expect(checkedPreferences(preferencesDraft(initial))).toEqual({ value: p });
    expect(choicesSchema.parse(initial)).toEqual(initial);
  });
  it.each(["-1", "-0", "31", "0.0", "00", "2天", " 2"])(
    "rejects invalid day value %s",
    (days) => {
      expect(
        checkedPreferences({ prefer: "", reduce: "", days }),
      ).toHaveProperty("error");
    },
  );
  it("distinguishes no choices from explicit zero", () => {
    expect(checkedPreferences(preferencesDraft(empty))).toHaveProperty("error");
    expect(horizon(null, 7)).toContain("7");
    expect(horizon(0, 7)).toContain("当天");
    expect(choicesSchema.safeParse({ ...empty, days: 0 }).success).toBe(false);
    expect(
      choicesSchema.safeParse({ ...chosen, confirmed_at: null }).success,
    ).toBe(false);
    expect(choicesSchema.parse({ ...chosen, state: "paused" }).prefer).toEqual(
      chosen.prefer,
    );
  });
  it.each([
    ["A", "Ａ"],
    ["语音, 语音", ""],
    ["a，b，c，d，e，f，g", ""],
    ["字".repeat(33), ""],
    ["", "one\ttwo"],
  ])("rejects duplicate, excess or invalid names %#", (prefer, reduce) => {
    expect(checkedPreferences({ prefer, reduce, days: "7" })).toHaveProperty(
      "error",
    );
  });
  it("submits only explicit settings and refuses stale versions", async () => {
    const fn = vi.fn(async (url: string, init: RequestInit) => {
      expect(url).toBe("/api/v1/journal/preferences");
      expect(init.method).toBe("PUT");
      expect(JSON.parse(String(init.body))).toEqual({
        version: 1,
        confirm: true,
        prefer: [],
        reduce: ["语音"],
        days: null,
      });
      return Response.json(chosen);
    });
    vi.stubGlobal("fetch", fn);
    await expect(
      journal.choose(1, { prefer: [], reduce: ["语音"], days: null }),
    ).rejects.toMatchObject({ code: "stale" });
    expect(fn).toHaveBeenCalledOnce();
  });
});
describe("user-authored practice", () => {
  it("keeps the title but never invents steps", () => {
    const blank = draftMethod(undefined, evidence);
    expect(blank.title).toBe(evidence.title);
    expect(blank.steps).toBe("");
    expect(collectMethod(blank)).toHaveProperty("error");
  });
  it("preserves the user's template across an edit", () => {
    const draft = draftMethod(method, evidence);
    const recipe = collectMethod({
      ...draft,
      steps: " 先固定任务 \r\n\n小规模对照 ",
    });
    expect(recipe.value?.steps).toEqual(["先固定任务", "小规模对照"]);
    expect(recipe.value?.template).toBe(method.template);
  });
  it.each([
    { steps: "一行" },
    { steps: "一行\n".repeat(9) },
    { steps: "A\n" + "a".repeat(301) },
    { template: "过短" },
    { title: " " },
    { example: "\t" },
    { limit: "换\n行" },
  ])("rejects incomplete method %#", (patch) => {
    expect(
      collectMethod({ ...draftMethod(method, evidence), ...patch }),
    ).toHaveProperty("error");
  });
});

// @vitest-environment node
import { createHash } from "node:crypto";
import { afterEach, expect, it, vi } from "vitest";
import { localLookup } from "@/lib/skill-local";
import { allowed } from "@/lib/gateway";
import { readLettering, readPicture } from "@/lib/reading-figures";
import {
  requestDraft,
  reviewIntent,
  stopWriting,
  plan,
  type Plan,
} from "@/lib/skill-authoring";
import { deadline } from "@/lib/management";

// Pure protocol tests. No UI, local server, model or device is used.
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});
const key = "a1".repeat(16);
const other = "2c".repeat(16);
const intent = {
  skill: "open-technology",
  skill_version: 2,
  brief: "比较公开发布信息",
};
const v = "skill.author.v1";
const title = "GitHub 开源与新技术";
const sample: Plan = {
  ...intent,
  title,
  id: key,
  schema_version: v,
  target: "ChatGPT 订阅",
  model: "sample",
  provider: "chatgpt",
  metered: false,
  preference_version: 3,
  expires_at: Date.now() + 150000,
};
const base = "settings/skills/model/";
const signal = () => new AbortController().signal;
function accept(name: string, method = "POST", query = "", prefix = "desk/") {
  return allowed(
    "/api/v1/" + prefix + name,
    method,
    new URLSearchParams(query),
  );
}
function transport(...items: unknown[]) {
  const f = vi.fn(async (_: string, init: RequestInit) => {
    if (!items.length) throw new Error("unexpected call");
    expect(init.cache).toBe("no-store");
    expect(init.credentials).toBe("same-origin");
    expect(init.redirect).toBe("error");
    return Response.json(items.shift());
  });
  vi.stubGlobal("fetch", f);
  vi.stubGlobal("location", { pathname: "/today" });
  return f;
}
const result = (status: string, proposal: unknown = null) => ({
  schema_version: v,
  status,
  id: key,
  proposal,
});
const draft = {
  source: "assistant",
  saved: false,
  sent: false,
  notice: "核对后再保存",
  draft: {
    skill: intent.skill,
    name: "比对",
    description: "资料比对",
    question: "版本是什么",
    constraints: "只用公开资料",
    report_format: "列举出处",
  },
};
it.each(["preview", "confirm", "result", "cancel"])(
  "restricts %s to an exact desktop POST",
  (op) => {
    const path = base + op;
    expect(accept(path)).toBe(true);
    expect(accept(path, "GET")).toBe(false);
    expect(accept(path, "POST", "key=1")).toBe(false);
    expect(accept(path, "POST", "", "")).toBe(false);
    expect(accept(path + "-extra")).toBe(false);
  },
);
it.each([
  { target: "other" },
  { metered: true },
  { provider: "unknown" },
  { id: "secret" },
  { provider: "api", metered: true, target: "http://example.invalid" },
  { provider: "api", metered: true, target: "https://person@example.invalid" },
  { preference_version: 0 },
  { model: "invalid\nvalue" },
  { tools: [] },
])("rejects an inconsistent model plan %j", (patch) => {
  expect(plan.safeParse({ ...sample, ...patch }).success).toBe(false);
});
it.each([
  { skill_version: 3 },
  { title: "另一类别" },
  { brief: "另一个问题" },
  { expires_at: 12 },
])("refuses a mismatched preview %j", async (patch) => {
  const f = transport({ ...sample, ...patch });
  await expect(reviewIntent(intent, title, signal())).rejects.toMatchObject({
    code: "stale",
  });
  expect(f).toHaveBeenCalledTimes(1);
});
it("requires exact cost, public scope, time and live consent before sending", async () => {
  const f = transport();
  const cancelled = AbortSignal.abort();
  await expect(requestDraft(sample, false, false, signal())).rejects.toThrow();
  await expect(requestDraft(sample, true, true, signal())).rejects.toThrow();
  await expect(
    requestDraft({ ...sample, expires_at: 1 }, true, false, signal()),
  ).rejects.toThrow();
  await expect(requestDraft(sample, true, false, cancelled)).rejects.toThrow();
  await expect(
    requestDraft(
      {
        ...sample,
        provider: "api",
        metered: true,
        target: "https://example.invalid",
      },
      true,
      false,
      signal(),
    ),
  ).rejects.toThrow();
  expect(f).not.toHaveBeenCalled();
});
it.each(["chatgpt", "deepseek", "api"] as const)(
  "previews, confirms once, polls and returns unsaved fields only %s",
  async (provider) => {
    vi.useFakeTimers();
    const metered = provider !== "chatgpt";
    const target =
      provider === "api"
        ? "https://example.invalid/v1"
        : metered
          ? "DeepSeek Harness"
          : sample.target;
    const f = transport(
      { ...sample, provider, metered, target },
      result("pending"),
      result("pending"),
      result("done", draft),
    );
    const p = await reviewIntent(intent, title, signal());
    const output = requestDraft(p, true, metered, signal());
    await vi.advanceTimersByTimeAsync(1600);
    await expect(output).resolves.toEqual(draft);
    expect(f.mock.calls.map(([path]) => path)).toEqual(
      ["preview", "confirm", "result", "result"].map(
        (k) => "/api/v1/desk/" + base + k,
      ),
    );
    const query = { ...intent, id: key };
    expect(
      f.mock.calls.map(([, opts]) => JSON.parse(String(opts.body))),
    ).toEqual([
      intent,
      { ...query, confirm: true, public_only: true, accept_metered: metered },
      query,
      query,
    ]);
  },
);
it.each([
  { ...result("done", draft), id: other },
  result("done", { ...draft, saved: true }),
  result("done", { ...draft, draft: { ...draft.draft, skill: "other" } }),
  result("failed"),
])("cannot use a failed or cross-category draft", async (r) => {
  vi.useFakeTimers();
  const f = transport(result("pending"), r);
  const output = expect(
    requestDraft(sample, true, false, signal()),
  ).rejects.toThrow();
  await vi.advanceTimersByTimeAsync(800);
  await output;
  expect(f).toHaveBeenCalledTimes(2);
});
it("cancels by ID and never sends the text a second time", async () => {
  const f = transport(result("cancelled"));
  await stopWriting(key);
  expect(f.mock.calls.map(([, opts]) => JSON.parse(String(opts.body)))).toEqual(
    [{ id: key, confirm: true }],
  );
});

const local = {
  ...draft.draft,
  skill: "research-recall",
  id: key,
  version: 1,
  enabled: true,
  skill_enabled: true,
  skill_version: 3,
  recipient: "本机查证",
  scope: "仅本人",
  limits: "本机",
};
const recalled = {
  id: key,
  version: 1,
  skill_version: 3,
  schema_version: "skill.recall.v1",
  sent: false,
  answer: {
    schema_version: "library.ask.v1",
    status: "empty",
    message: "暂无资料",
    queries: [local.question],
    items: [],
    truncated: false,
  },
};
it("only calls the local tool for an enabled, bound recall draft", async () => {
  const path = "settings/skills/" + key + "/recall";
  expect(accept(path)).toBe(true);
  expect(accept(path, "GET")).toBe(false);
  expect(accept(path, "POST", "project_id=" + other)).toBe(false);
  expect(accept(path, "POST", "", "")).toBe(false);
  const f = transport(recalled);
  for (const patch of [
    { skill: "project-progress" },
    { skill: "open-technology" },
    { enabled: false },
    { skill_enabled: false },
    { question: "文".repeat(141) },
  ]) {
    await expect(localLookup({ ...local, ...patch })).rejects.toThrow();
  }
  expect(f).not.toHaveBeenCalled();
  await expect(localLookup(local)).resolves.toEqual(recalled.answer);
  expect(f.mock.calls[0][0]).toBe("/api/v1/desk/" + path);
  expect(JSON.parse(String(f.mock.calls[0][1].body))).toEqual({
    version: 1,
    confirm: true,
    skill_version: 3,
    question: local.question,
  });
});
it.each([
  { id: other },
  { skill_version: 2 },
  { version: 3 },
  { sent: true },
  { answer: { ...recalled.answer, queries: ["不同的问题"] } },
])("refuses stale local tool evidence", async (patch) => {
  transport({ ...recalled, ...patch });
  await expect(localLookup(local)).rejects.toThrow();
});
const card = { id: other, version: 2, created_at: 1 };
const pin: Parameters<typeof readPicture>[0] = {
  id: key,
  version: 5,
  current_version: 7,
  created_at: 1,
  schema_version: "reading.v1",
  kind: "original",
  reference: {
    id: "bc".repeat(16),
    version: 7,
    edition_id: "3e".repeat(16),
    start: 0,
    end: 2,
  },
  span: {
    start: 0,
    end: 2,
    utf16_start: 0,
    utf16_end: 2,
    quote: "原句",
    before: "",
    after: "",
  },
  figures: [card],
};
const path = "reading/pins/" + key + "/figures/" + other;
const query = "pin_version=5&version=2";
const content =
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII=";
const binding = {
  sha256: createHash("sha256")
    .update(Buffer.from(content, "base64"))
    .digest("hex"),
  width: 1,
  height: 1,
  rect: [0, 0, 1, 1],
  caption_range: null,
};
const png = {
  ...binding,
  ...card,
  pin,
  content,
  schema_version: "reading.figure.v1",
  mime: "image/png",
  association: "user_confirmed",
  caption: null,
};
const ocr = {
  ...binding,
  schema_version: "reading.figure.text.v1",
  reference: pin.reference,
  pin_id: key,
  pin_version: 5,
  current_version: 7,
  figure_id: other,
  version: 2,
  status: "unavailable",
  message: "查看原图",
  result: null,
};
it("only admits bound originals and explicit local recognition", () => {
  expect(accept(path, "GET", query)).toBe(true);
  expect(accept(path + "/text")).toBe(true);
  expect(deadline(path + "/text")).toBeGreaterThan(35000);
  for (const q of [
    "",
    "version=2",
    query + "&context=1",
    query + "&version=2",
    "pin_version=1&version=0",
    "pin_version=5&pin_version=5",
  ])
    expect(accept(path, "GET", q)).toBe(false);
  expect(accept(path, "DELETE")).toBe(false);
  expect(accept(path.replace("/" + other, ""))).toBe(false);
  expect(accept(path + "/text", "POST", query)).toBe(false);
  expect(accept(path, "GET", query, "")).toBe(false);
});
it("never uploads an image and distinguishes an unavailable result", async () => {
  const f = transport(png, ocr);
  const img = await readPicture(pin, card, signal());
  expect(f).toHaveBeenCalledTimes(1);
  await expect(readLettering(pin, card, img, signal())).resolves.toEqual({
    message: "查看原图",
    text: undefined,
  });
  expect(JSON.parse(String(f.mock.calls[1][1].body))).toEqual({
    confirm: true,
    pin_version: 5,
    version: 2,
  });
});
it.each([
  { sha256: "0".repeat(64) },
  { pin: { ...pin, id: other } },
  { version: 3 },
  { mime: "image/svg+xml" },
  { rect: [0, 0, 2, 1] },
])("refuses wrong image binding %j", async (patch) => {
  transport({ ...png, ...patch });
  await expect(readPicture(pin, card, signal())).rejects.toMatchObject({
    code: "stale",
  });
});
it.each([
  { figure_id: key },
  { current_version: 9 },
  { pin_version: 4 },
  { status: "recognized" },
  { sha256: "0".repeat(64) },
])("rejects changed OCR text %j", async (patch) => {
  transport(png, { ...ocr, ...patch });
  const img = await readPicture(pin, card, signal());
  await expect(readLettering(pin, card, img, signal())).rejects.toMatchObject({
    code: "stale",
  });
});

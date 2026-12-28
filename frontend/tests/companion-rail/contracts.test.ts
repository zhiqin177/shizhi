import { afterEach, describe, expect, it, vi } from "vitest";
import {
  currentSchema,
  exactRange,
  lookupSchema,
  topicsSchema,
  validQuestion,
  type CompanionLocation,
  type Target,
} from "@/components/companion-rail/contracts";
import {
  lookup,
  openTopic,
  readCurrent,
  readTopics,
  resolveLookup,
  resolveTurn,
  sendQuestion,
} from "@/components/companion-rail/client";
import {
  current,
  empty,
  key,
  pin,
  quote,
  sampleCite,
  sampleTopic,
  success,
  topics,
  turn,
} from "./samples";

const signal = new AbortController().signal;
const target = { kind: "pin", pin } as const;
const text = { mode: "text", question: "原句在哪？" } as const;
const origin: CompanionLocation = {
  entryId: key(1),
  version: 1,
  editionId: key(2),
  title: "虚构手记",
  quote,
  start: 5,
  end: 8,
  origin: "original",
};
const body = "📖原句。\n原句。";
function provide(data: unknown) {
  const fetch = vi.fn().mockResolvedValue(success(data));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("版本和原句", () => {
  it("按全篇码点定位重复句，不取第一处，也不拆表情", () => {
    expect(exactRange(body, origin)).toEqual({ start: 6, end: 9 });
    expect(exactRange(body, { ...origin, utf16Start: 6, utf16End: 9 })).toEqual(
      { start: 6, end: 9 },
    );
    expect(exactRange(body, { ...origin, utf16Start: 5 })).toBeNull();
    expect(exactRange(body, { ...origin, utf16End: 10 })).toBeNull();
    expect(exactRange(body, { ...origin, start: 1, end: 4 })).toEqual({
      start: 2,
      end: 5,
    });
  });
  it.each([
    { start: -1 },
    { start: 1.5 },
    { end: 10 },
    { quote: "改字。" },
    { start: 8, end: 8 },
  ])("拒绝错位 %o", (patch) => {
    expect(exactRange(body, { ...origin, ...patch })).toBeNull();
  });
  it("长篇只用完整范围，保留换行和空白", () => {
    const lead = "📘😀\r\n".repeat(24000);
    expect(
      exactRange(lead + " 原句。", {
        ...origin,
        start: 96000,
        end: 96004,
        quote: " 原句。",
      }),
    ).toEqual({ start: 144000, end: 144004 });
  });
  it("按 Unicode 码点计算 140 字上限", () => {
    expect(validQuestion("🧩".repeat(140))).toBe(true);
    expect(validQuestion("🧩".repeat(141))).toBe(false);
  });
  it.each(["", "   ", "a\tb", "问题\n换行", "a\u0084", "\ud800", "\ufffd"])(
    "不发送空白或不可用字符 %j",
    (q) => {
      expect(validQuestion(q)).toBe(false);
    },
  );
  it("拒绝旧协议、非本机声明、错配选段、不可验证的回执", () => {
    const active = current(),
      d = active.dialogue!;
    expect(currentSchema.safeParse(active).success).toBe(true);
    for (const value of [
      { ...active, schema_version: "reading.space.v2" },
      { ...active, version: 0 },
      { ...active, dialogue: { ...d, processing: "remote" } },
      { ...active, dialogue: { ...d, schema_version: "companion.v2" } },
      {
        ...active,
        dialogue: { ...d, pin: { ...d.pin, span: { ...d.pin.span, end: 7 } } },
      },
      {
        ...active,
        dialogue: { ...d, turns: [{ ...turn(), status: "no_evidence" }] },
      },
      {
        ...active,
        dialogue: { ...d, turns: [{ ...turn(), origin_kind: "manual" }] },
      },
      { ...active, dialogue: { ...d, turns: [turn(), turn()] } },
      { ...active, dialogue: { ...d, has_draft: true } },
      { ...active, dialogue: { ...d, turns: [{ ...turn(), citation: null }] } },
    ])
      expect(currentSchema.safeParse(value).success).toBe(false);
  });
  it("不允许历史列表重复记录或多个当前会话", () => {
    expect(
      topicsSchema.safeParse({ ...topics, items: [sampleTopic, sampleTopic] })
        .success,
    ).toBe(false);
    expect(
      topicsSchema.safeParse({
        ...topics,
        items: [
          { ...sampleTopic, current: true },
          { ...sampleTopic, id: key(8), current: true },
        ],
      }).success,
    ).toBe(false);
  });
  it("拒绝查证伪造、跨项目或错误长度的引用", () => {
    const valid = {
      schema_version: "library.ask.v1",
      status: "partial",
      message: "只有部分依据",
      queries: ["范围"],
      items: [sampleCite],
      truncated: false,
    };
    expect(lookupSchema.safeParse(valid).success).toBe(true);
    for (const value of [
      { status: "empty" },
      { items: [] },
      { items: [{ ...sampleCite, project_id: key(1) }] },
      { items: [{ ...sampleCite, end: 9 }] },
    ])
      expect(lookupSchema.safeParse({ ...valid, ...value }).success).toBe(
        false,
      );
  });
});

describe("仅本机服务", () => {
  it("只对固定同源路径发 JSON，不把标签或正文送去提问", async () => {
    const fetch = provide(current());
    await sendQuestion(signal, 1, target, text);
    expect(fetch).toHaveBeenCalledOnce();
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe("/api/v1/desk/reading/space/sessions/input");
    expect(init).toMatchObject({
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
      referrerPolicy: "no-referrer",
      headers: { "Content-Type": "application/json", "X-Shizhi-Action": "1" },
    });
    expect(JSON.parse(init.body)).toEqual({
      version: 1,
      confirm: true,
      pin_id: pin.id,
      pin_version: 1,
      scope: "paragraph",
      request_id: expect.stringMatching(/^[a-f0-9]{32}$/),
      ...text,
      transcript_confirmed: false,
    });
  });
  it("转写必须核准当前原样文字", async () => {
    const fetch = provide(current());
    await expect(
      sendQuestion(signal, 1, target, {
        mode: "transcript",
        question: text.question,
        confirmedText: "旧转写",
      }),
    ).rejects.toMatchObject({ status: 422 });
    expect(fetch).not.toHaveBeenCalled();
    await sendQuestion(signal, 1, target, {
      mode: "transcript",
      question: text.question,
      confirmedText: text.question,
    });
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toMatchObject({
      mode: "transcript",
      transcript_confirmed: true,
    });
  });
  it("追问只带会话与修订号，拒绝错会话回执", async () => {
    const fetch = provide(current(2));
    const d: Target = {
      kind: "dialogue",
      id: key(70),
      version: 2,
      pinId: pin.id,
      count: 1,
      label: "示例",
      scope: "follow_up",
    };
    await expect(sendQuestion(signal, 2, d, text)).rejects.toMatchObject({
      status: 409,
    });
    const body = JSON.parse(fetch.mock.calls[0][1].body);
    expect(body).toMatchObject({ dialogue_id: key(70), dialogue_version: 2 });
    expect(body).not.toHaveProperty("pin_id");
  });
  it("拒绝服务返回的另一道问题，禁止用空响应冒充答案", async () => {
    provide(current());
    await expect(
      sendQuestion(signal, 1, target, { mode: "text", question: "另一道问题" }),
    ).rejects.toMatchObject({ status: 409 });
    provide(empty);
    await expect(sendQuestion(signal, 1, target, text)).rejects.toMatchObject({
      status: 409,
    });
  });
  it("拒绝伪造列表分页和越界地址", async () => {
    const fetch = provide({ ...topics, more: true });
    await expect(readTopics(signal, -1)).rejects.toMatchObject({ status: 409 });
    await expect(readCurrent(signal, 1_000_001)).rejects.toMatchObject({
      status: 409,
    });
    await expect(readTopics(signal)).rejects.toMatchObject({ status: 409 });
    expect(fetch).toHaveBeenCalledOnce();
  });
  it("只接受本人选择的有效会话", async () => {
    const fetch = provide(current());
    await expect(
      openTopic(signal, 1, { ...sampleTopic, available: false }),
    ).rejects.toMatchObject({ status: 409 });
    expect(fetch).not.toHaveBeenCalled();
    await expect(
      openTopic(signal, 1, { ...sampleTopic, id: key(11) }),
    ).rejects.toMatchObject({ status: 409 });
  });
  it("第 21 轮向前翻页复核第一句，当前版变化时失效", async () => {
    const fetch = provide(current(21, 20));
    await expect(
      resolveTurn(signal, current(21), turn()),
    ).resolves.toMatchObject(origin);
    expect(fetch.mock.calls[0][0]).toBe(
      "/api/v1/desk/reading/space/sessions/current?offset=20&limit=20",
    );
    provide({ ...current(21, 20), version: 26 });
    await expect(
      resolveTurn(signal, current(21), turn()),
    ).rejects.toMatchObject({ status: 409 });
  });
  it("查证再回查时检查问题、原文和版本", async () => {
    provide({
      schema_version: "library.ask.v1",
      status: "evidence",
      message: "找到依据",
      queries: ["不同问题"],
      items: [sampleCite],
      truncated: false,
    });
    await expect(lookup(signal, "范围")).rejects.toMatchObject({ status: 409 });
    for (const patch of [
      { body: "变化" },
      { version: 2 },
      { edition_id: key(14) },
      { title: "不一致" },
    ]) {
      provide({ ...sampleCite, body, ...patch });
      await expect(resolveLookup(signal, sampleCite)).rejects.toMatchObject({
        status: 409,
      });
    }
    provide({ ...sampleCite, body });
    await expect(resolveLookup(signal, sampleCite)).resolves.toMatchObject({
      ...origin,
      title: sampleCite.title,
      utf16Start: 6,
    });
  });
});

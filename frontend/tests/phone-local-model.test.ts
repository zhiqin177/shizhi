// @vitest-environment node
// Pure data + simulated host. No reader transport, browser, model or credentials.
import { afterEach, describe, expect, it, vi } from "vitest";
import { watchArticle } from "@/phone/article-companion";
import {
  ask,
  ready,
  questionSchema,
  type LocalModel,
} from "@/phone/local-model";
import { paragraphs, paragraphOf } from "@/phone/passages";
import type { News } from "@/phone/projection";
import type { Snapshot } from "@/phone/session";

const text = " 📕 确认版次。\r\n  重点。重点。\u2029再看日期。";
const summary = { intent: "summary" } as const;
const sample = { answer: "请确认版次。", citations: [1] };
type Session = Awaited<ReturnType<LocalModel["create"]>>;
function mock(reply: unknown = sample) {
  const prompt = vi.fn<Session["prompt"]>(async () => JSON.stringify(reply));
  const destroy = vi.fn();
  const model = {
    availability: vi.fn<LocalModel["availability"]>(async () => "available"),
    create: vi.fn<LocalModel["create"]>(async () => ({ prompt, destroy })),
  };
  return { model, prompt, destroy };
}
const signal = () => new AbortController().signal;
afterEach(() => vi.useRealTimers());

describe("local model gating and article citation resolution", () => {
  it.each(["downloadable", "downloading", "unavailable", "unknown", ""])(
    "never initializes in state %s",
    async (state) => {
      const { model } = mock();
      model.availability.mockResolvedValue(state);
      expect(await ready(model, "audio", signal())).toBe(false);
      await expect(ask(model, text, summary, signal())).rejects.toMatchObject({
        reason: "unavailable",
      });
      expect(model.create).not.toHaveBeenCalled();
    },
  );
  it("checks modalities independently, rechecks before use and sends no text to availability", async () => {
    const { model } = mock();
    expect(await ready(undefined, "text", signal())).toBe(false);
    model.availability
      .mockResolvedValueOnce("available")
      .mockResolvedValueOnce("unavailable")
      .mockResolvedValueOnce("downloadable");
    expect(await ready(model, "text", signal())).toBe(true);
    expect(await ready(model, "audio", signal())).toBe(false);
    expect(model.create).not.toHaveBeenCalled();
    await expect(ask(model, text, summary, signal())).rejects.toMatchObject({
      reason: "unavailable",
    });
    expect(model.availability.mock.calls[0]).toEqual([
      {
        expectedInputs: [{ type: "text", languages: ["zh"] }],
        expectedOutputs: [{ type: "text", languages: ["zh"] }],
      },
    ]);
    expect(model.availability.mock.calls[1][0].expectedInputs.at(-1)).toEqual({
      type: "audio",
    });
    expect(model.create).not.toHaveBeenCalled();
  });
  it("keeps quoted UTF-16 positions for repeated sentences in the same paragraph", async () => {
    const { model, prompt, destroy } = mock({
      answer: "注意重点。",
      citations: [3, 4],
    });
    const reply = await ask(
      model,
      text,
      { intent: "ask", question: "  修改后的问题？  " },
      signal(),
    );
    if (!("citations" in reply)) throw Error("missing citations");
    const start = text.lastIndexOf("重点。");
    expect(reply.citations[0]).toEqual({
      start,
      end: start + 3,
      quote: "重点。",
    });
    for (const [i, c] of reply.citations.entries()) {
      expect(text.slice(c.start, c.end)).toBe(c.quote);
      expect(paragraphOf(paragraphs(text), c)).toBe(i + 1);
    }
    const sent = prompt.mock.calls[0][0];
    expect(sent).toEqual([
      {
        role: "user",
        content: [
          {
            type: "text",
            value: JSON.stringify({
              question: "修改后的问题？",
              sentences: [
                [1, "📕 确认版次。"],
                [2, "重点。"],
                [3, "重点。"],
                [4, "再看日期。"],
              ],
            }),
          },
        ],
      },
    ]);
    expect(destroy).toHaveBeenCalledOnce();
    expect(model.create).toHaveBeenCalledOnce();
  });
  it("accepts max-sized text, never truncates and summarizes in a fresh session", async () => {
    const { model, prompt, destroy } = mock();
    const full = "📘".repeat(8192);
    const answer = await ask(model, full, summary, signal());
    expect(answer).toEqual({
      answer: sample.answer,
      citations: [{ start: 0, end: full.length, quote: full }],
    });
    await ask(model, text, summary, signal());
    expect(model.create).toHaveBeenCalledTimes(2);
    expect(destroy).toHaveBeenCalledTimes(2);
    expect(JSON.stringify(prompt.mock.calls[1][0])).toContain("总结本文");
    expect(JSON.stringify(prompt.mock.calls[1][0])).not.toContain("📘");
    await expect(
      ask(model, "x".repeat(8193), summary, signal()),
    ).rejects.toMatchObject({ reason: "invalid" });
    expect(model.create).toHaveBeenCalledTimes(2);
  });
  it("allows an explicit abstention only without text or references", async () => {
    const { model } = mock({ answer: "", citations: [] });
    await expect(ask(model, text, summary, signal())).resolves.toEqual({
      state: "unsupported",
    });
  });
  it.each([
    { answer: "无来源", citations: [] },
    { answer: "", citations: [1] },
    { answer: "   ", citations: [] },
    { ...sample, citations: [0] },
    { ...sample, citations: [-1] },
    { ...sample, citations: [1.2] },
    { ...sample, citations: [5] },
    { ...sample, citations: [1, 1] },
    { ...sample, citations: ["1"] },
    { ...sample, citations: [1, 2, 3, 4, 5, 6, 7] },
    { ...sample, citations: [{ start: 0, end: 1, quote: "a" }] },
    { ...sample, source: "替换原文" },
    { ...sample, answer: "x".repeat(2401) },
    { ...sample, answer: "\ud800" },
  ])(
    "rejects ungrounded answers or model-controlled locations %#",
    async (body) => {
      const { model, destroy } = mock(body);
      await expect(ask(model, text, summary, signal())).rejects.toMatchObject({
        reason: "invalid",
      });
      expect(destroy).toHaveBeenCalledOnce();
    },
  );
  it.each([" ", "\udfff", "\u202e逆序", "问".repeat(301)])(
    "rejects invalid input %# without a model",
    async (question) => {
      const { model } = mock();
      expect(questionSchema.safeParse(question).success).toBe(false);
      await expect(
        ask(model, text, { intent: "ask", question }, signal()),
      ).rejects.toMatchObject({ reason: "invalid" });
      expect(model.availability).not.toHaveBeenCalled();
    },
  );
  it("never echoes malformed native text in a parse error", async () => {
    const { model, prompt, destroy } = mock();
    prompt.mockResolvedValueOnce("错误原文");
    await expect(ask(model, text, summary, signal())).rejects.toMatchObject({
      reason: "invalid",
      message: "invalid",
    });
    expect(destroy).toHaveBeenCalledOnce();
  });
  it("requires a disposable native session before sharing article data", async () => {
    const { model, prompt } = mock();
    model.create.mockResolvedValueOnce({ prompt } as unknown as Session);
    await expect(ask(model, text, summary, signal())).rejects.toMatchObject({
      reason: "unavailable",
    });
    expect(prompt).not.toHaveBeenCalled();
  });
  it("does not ask on a quota overflow or silently reduce the source", async () => {
    const { model, prompt, destroy } = mock();
    model.create.mockResolvedValue({
      prompt,
      destroy,
      inputQuota: 100,
      inputUsage: 3,
      measureInputUsage: async () => 98,
    });
    await expect(ask(model, text, summary, signal())).rejects.toMatchObject({
      reason: "length",
    });
    expect(prompt).not.toHaveBeenCalled();
    expect(destroy).toHaveBeenCalledOnce();
  });
});

describe("interruption, late native callbacks and recovery", () => {
  it("blocks even a race into a download after availability", async () => {
    const { model, prompt, destroy } = mock();
    model.create.mockImplementation(async ({ monitor }) => {
      monitor({ addEventListener: (_, fn) => fn({ loaded: 0.1 }) });
      return { prompt, destroy };
    });
    await expect(ask(model, text, summary, signal())).rejects.toMatchObject({
      reason: "unavailable",
    });
    expect(prompt).not.toHaveBeenCalled();
    expect(destroy).toHaveBeenCalledOnce();
  });
  it("times out initialization, destroys the late session, and allows an independent retry", async () => {
    vi.useFakeTimers();
    const { model, prompt, destroy } = mock();
    const session = Promise.withResolvers<Session>();
    model.create.mockReturnValueOnce(session.promise);
    const first = expect(
      ask(model, text, summary, signal()),
    ).rejects.toMatchObject({ reason: "timedOut" });
    await vi.advanceTimersByTimeAsync(45_000);
    await first;
    expect(model.create.mock.calls[0][0].signal.aborted).toBe(true);
    session.resolve({ prompt, destroy });
    await session.promise;
    expect(destroy).toHaveBeenCalledOnce();
    expect(prompt).not.toHaveBeenCalled();
    await ask(model, text, summary, signal());
    expect(prompt).toHaveBeenCalledOnce();
    expect(destroy).toHaveBeenCalledTimes(2);
    expect(vi.getTimerCount()).toBe(0);
  });
  it("bounds availability checks and does not retry rejected native initialization", async () => {
    vi.useFakeTimers();
    const { model, prompt } = mock();
    model.availability.mockReturnValueOnce(new Promise(() => {}));
    const probe = ready(model, "audio", signal());
    await vi.advanceTimersByTimeAsync(4000);
    expect(await probe).toBe(false);
    model.create.mockRejectedValueOnce(Error("native failure"));
    await expect(ask(model, text, summary, signal())).rejects.toThrow();
    expect(model.create).toHaveBeenCalledOnce();
    expect(prompt).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });
  it("destroys immediately when a native prompt ignores cancellation", async () => {
    const { model, prompt, destroy } = mock();
    const scope = new AbortController();
    const start = Promise.withResolvers<void>();
    const delayed = Promise.withResolvers<string>();
    prompt.mockImplementationOnce(() => {
      start.resolve();
      return delayed.promise;
    });
    const pending = ask(model, text, summary, scope.signal);
    await start.promise;
    scope.abort();
    expect(destroy).toHaveBeenCalledOnce();
    expect(prompt.mock.calls[0][1].signal.aborted).toBe(true);
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    delayed.resolve(JSON.stringify(sample));
    await delayed.promise;
    expect(destroy).toHaveBeenCalledOnce();
  });
  it("does not query a session after cancellation during quota checks", async () => {
    const { model, prompt, destroy } = mock();
    const scope = new AbortController();
    model.create.mockResolvedValue({
      prompt,
      destroy,
      inputQuota: 100,
      measureInputUsage: async () => {
        scope.abort();
        return 1;
      },
    });
    await expect(ask(model, text, summary, scope.signal)).rejects.toMatchObject(
      { name: "AbortError" },
    );
    expect(prompt).not.toHaveBeenCalled();
    expect(destroy).toHaveBeenCalledOnce();
  });
});

const granted = (): News => ({
  schema_version: "phone.news.v1",
  today: "2026-12-28",
  next_page: null,
  items: [
    {
      section: "tech",
      day: null,
      time_info: {
        datetime: null,
        precision: "unknown",
        basis: "unknown",
        label: "时间未注明",
      },
      story: {
        state: "available",
        kind: "lead",
        title: "虚构版次",
        topic: "版本",
        excerpt: "仅用作样例",
        source: "虚构日报",
        url: "",
        published_at: null,
        received_at: null,
        late: false,
        stated_date: false,
        stated_time: false,
        method: "",
        step: "",
      },
      original: {
        state: "available",
        text,
        source: "虚构日报",
        url: "",
        position: 1,
      },
    },
  ],
});
describe("watch only the exact original in the live authorized projection", () => {
  it.each([
    "expired",
    "changed",
    "offline",
    "projects",
    "downgrade",
    "removal",
    "replacement",
    "mutation",
    "source",
    "link",
    "position",
    "halt",
    "summary",
    "ambiguous",
  ])("clears on %s", async (reason) => {
    const page = granted(),
      item = page.items[0];
    const state: Snapshot = {
      screen: "reading",
      busy: false,
      page: { view: "feed", query: {} },
      supportsNews: true,
      feed: [page],
    };
    const scope = new AbortController();
    const listeners = new Set<() => void>();
    const reader = {
      snapshot: () => state,
      subscribe: (f: () => void) => {
        listeners.add(f);
        return () => {
          listeners.delete(f);
        };
      },
    };
    const unsubscribe = watchArticle(reader, item, () => scope.abort());
    state.feed = [page, granted()];
    listeners.forEach((notify) => notify());
    expect(scope.signal.aborted).toBe(false);
    const { model, prompt, destroy } = mock();
    const started = Promise.withResolvers<void>();
    const delayed = Promise.withResolvers<string>();
    prompt.mockImplementationOnce(() => {
      started.resolve();
      return delayed.promise;
    });
    const pending = ask(model, text, summary, scope.signal);
    await started.promise;
    if (reason === "expired" || reason === "changed") state.screen = reason;
    if (reason === "offline") state.fault = "offline";
    if (reason === "projects") state.page.view = "projects";
    if (reason === "downgrade") state.supportsNews = false;
    if (reason === "removal") page.items = [];
    if (reason === "replacement") page.items = [{ ...item }];
    if (reason === "mutation") item.original!.text = "新版本";
    if (reason === "source") item.original!.source = "新出处";
    if (reason === "link") item.original!.url = "changed";
    if (reason === "position") item.original!.position = 2;
    if (reason === "halt") state.stopped = true;
    if (reason === "summary") item.time_info.basis = "confirmed";
    if (reason === "ambiguous") item.original!.state = "ambiguous";
    listeners.forEach((notify) => notify());
    expect(scope.signal.aborted).toBe(true);
    expect(destroy).toHaveBeenCalledOnce();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    delayed.resolve(JSON.stringify(sample));
    await delayed.promise;
    unsubscribe();
    expect(listeners.size).toBe(0);
  });
});

// @vitest-environment node
// No DOM renderer, microphone, speech provider, network or browser permissions.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { allowed, gateway } from "@/lib/gateway";
import { bodyLimit, deadline } from "@/lib/management";
import { ReadError, recentErrors } from "@/lib/client";
import { revoked } from "@/lib/desk-reads";
import {
  changeVoice,
  dictate,
  prepareVoice,
  readVoice,
  reviewable,
  type VoiceGrant,
} from "@/lib/voice";
import {
  offlineSpeechAvailable,
  captureWaveAvailable,
  listenOffline,
  captureWave,
} from "@/lib/offline-speech";

vi.mock("@/lib/offline-speech", () => ({
  offlineSpeechAvailable: vi.fn(),
  captureWaveAvailable: vi.fn(),
  listenOffline: vi.fn(),
  captureWave: vi.fn(),
  offlineSpeechMessage: vi.fn(),
}));
const active: VoiceGrant = {
  enabled: true,
  revision: "a".repeat(32),
  schema_version: "voice.local.v1",
};
const stopped = { ...active, revision: "b".repeat(32), enabled: false };
const ready = { engine: "mac-local", revision: active.revision };
const prefix = "/api/v1/desk/";
const permissions = prefix + "settings/voice";
const check = prefix + "reading/voice/check";
const wav = prefix + "reading/voice/transcribe";
const text = "虚构问题的依据在哪里？";

let controller: AbortController;
const channels: Channel[] = [];
class Channel {
  onmessage?: () => void;
  close = vi.fn();
  postMessage = vi.fn();
  constructor(public name: string) {
    channels.push(this);
  }
}
const wire = vi.fn<(p: string, init: RequestInit) => Promise<Response>>();
function mockCalls(...values: unknown[]) {
  for (const value of values) {
    wire.mockImplementationOnce(async () =>
      value instanceof Response ? value : Response.json(value),
    );
  }
}
function sample(size = 120) {
  return new File([new Uint8Array(size)], "fictional.wav", {
    type: "audio/wav",
  });
}
function run(engine: "browser" | "mac" = "browser", g = active) {
  return dictate(g, engine, controller.signal, vi.fn(), vi.fn());
}
beforeEach(() => {
  vi.resetAllMocks();
  vi.useFakeTimers();
  channels.length = 0;
  controller = new AbortController();
  vi.stubGlobal("BroadcastChannel", Channel);
  vi.stubGlobal(
    "document",
    Object.assign(new EventTarget(), { hidden: false }),
  );
  vi.stubGlobal("window", new EventTarget());
  vi.stubGlobal("location", { pathname: "/today" });
  vi.stubGlobal("fetch", wire);
  vi.mocked(offlineSpeechAvailable).mockResolvedValue(true);
  vi.mocked(captureWaveAvailable).mockReturnValue(true);
  vi.mocked(listenOffline).mockImplementation(() => ({
    result: Promise.resolve(text),
    stop: vi.fn(),
  }));
  vi.mocked(captureWave).mockImplementation(() => ({
    result: Promise.resolve(sample()),
    stop: vi.fn(),
  }));
});
afterEach(() => {
  controller.abort();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("desktop-only contracts", () => {
  it("does not log out the owner for a restricted build but clears real access failures", () => {
    expect(revoked(new ReadError("restricted_mode", 403))).toBe(false);
    expect(revoked(new ReadError("restricted_mode", 401))).toBe(true);
    expect(revoked(new ReadError("permission_denied", 403))).toBe(true);
    expect(revoked(new ReadError("unexpected", 403))).toBe(true);
  });
  it.each([
    ["discovery/locations", "PUT"],
    ["settings/voice", "GET"],
    ["settings/voice", "PUT"],
    ["settings/metered", "PUT"],
    ["settings/skills/builtin/recall", "POST"],
    ["settings/skills/builtin/preview", "POST"],
    ["reading/voice/check", "POST"],
    ["reading/voice/transcribe", "POST"],
  ])(
    "%s %s rejects aliases, query data and untrusted builds",
    async (route, method) => {
      const path = prefix + route;
      expect(allowed(path, method, new URLSearchParams())).toBe(true);
      for (const other of [
        path + "/",
        "/api/v1/" + route,
        "/api/v1/journal/" + route,
        path.replace("/desk/", "/phone/"),
        path + "x",
      ]) {
        expect(allowed(other, method, new URLSearchParams())).toBe(false);
      }
      expect(allowed(path, method, new URLSearchParams("debug=1"))).toBe(false);
      for (const m of ["GET", "POST", "PUT", "DELETE", "PATCH"]) {
        const expected =
          route === "settings/voice"
            ? ["GET", "PUT"].includes(m)
            : method === m;
        expect(allowed(path, m, new URLSearchParams())).toBe(expected);
      }
      const host = "127.0.0.1:29103";
      const origin = "http://" + host;
      for (const flags of [
        { demo: true },
        { demo: false, development: true },
      ]) {
        const res = await gateway(
          new Request(origin + path, { method, headers: { host, origin } }),
          { ...flags, port: "29103" },
        );
        expect(res.status).toBe(403);
        expect(await res.json()).toMatchObject({
          error: { code: "restricted_mode" },
        });
      }
    },
  );
  it("leaves all other payloads small and budgets for a cold, local compiler", () => {
    expect(bodyLimit("reading/voice/transcribe", "POST")).toBe(854000);
    expect(bodyLimit("reading/voice/transcribe", "PUT")).toBe(8192);
    expect(bodyLimit("reading/voice/check", "POST")).toBe(8192);
    expect(bodyLimit("settings/voice", "PUT")).toBe(8192);
    expect(deadline("reading/voice/check")).toBeGreaterThan(48000);
    expect(deadline("reading/voice/transcribe")).toBeGreaterThan(62000);
    expect(deadline("other")).toBe(9000);
  });
  it("serializes a real confirmed revision, broadcasts invalidation only and starts neither engine", async () => {
    mockCalls(stopped, active, stopped);
    const before = await readVoice(controller.signal);
    const after = await changeVoice(before, true, controller.signal);
    expect(await changeVoice(after, false, controller.signal)).toEqual(stopped);
    for (const [index, enabled, revision] of [
      [1, true, stopped.revision],
      [2, false, active.revision],
    ] as const) {
      const [url, req] = wire.mock.calls[index];
      expect(url).toBe(permissions);
      expect(req).toMatchObject({
        credentials: "same-origin",
        method: "PUT",
        cache: "no-store",
        headers: { "X-Shizhi-Action": "1" },
      });
      expect(JSON.parse(String(req.body))).toEqual({
        confirm: true,
        revision,
        enabled,
      });
    }
    expect(channels.at(-1)?.postMessage).toHaveBeenCalledWith("invalidate");
    expect(channels.at(-1)?.close).toHaveBeenCalledOnce();
    expect(listenOffline).not.toHaveBeenCalled();
    expect(captureWave).not.toHaveBeenCalled();
  });
  it.each([
    active,
    { ...stopped, revision: active.revision },
    { ...stopped, other: 1 },
    { ...stopped, enabled: 0 },
  ])("rejects a false success or malformed update %#", async (value) => {
    mockCalls(value);
    await expect(
      changeVoice(active, false, controller.signal),
    ).rejects.toMatchObject({ code: "stale" });
    expect(channels.at(-1)).toBeUndefined();
  });
});

describe("local dictation never sends a question or saves a draft", () => {
  it("uses browser recognition only with an installed language and fresh authorization", async () => {
    mockCalls(active, active, active, active);
    expect(await prepareVoice(active, controller.signal)).toBe("browser");
    expect(await run()).toBe(text);
    expect(listenOffline).toHaveBeenCalledOnce();
    expect(captureWave).not.toHaveBeenCalled();
    expect(wire.mock.calls.map(([p, r]) => [p, r.method, r.body])).toEqual(
      Array(4).fill([permissions, "GET", undefined]),
    );
    expect(channels.at(-1)?.close).toHaveBeenCalledOnce();
    expect(vi.getTimerCount()).toBe(0);
  });
  it("uses only a local check and the loopback speech endpoint for Mac dictation", async () => {
    vi.mocked(offlineSpeechAvailable).mockResolvedValue(false);
    mockCalls(ready, active, active, { ...ready, text }, active);
    expect(await prepareVoice(active, controller.signal)).toBe("mac");
    expect(captureWave).not.toHaveBeenCalled();
    expect(await run("mac")).toBe(text);
    expect(wire.mock.calls.map(([p]) => p)).toEqual([
      check,
      permissions,
      permissions,
      wav,
      permissions,
    ]);
    expect(JSON.parse(String(wire.mock.calls[0][1].body))).toEqual({
      confirm: true,
      revision: active.revision,
    });
    expect(JSON.parse(String(wire.mock.calls[3][1].body))).toEqual({
      confirm: true,
      revision: active.revision,
      wav: "A".repeat(160),
    });
    expect(listenOffline).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });
  it("identifies a navigation that inherited a denial without trying the microphone", async () => {
    Object.assign(document, { featurePolicy: { allowsFeature: () => false } });
    await expect(prepareVoice(active, controller.signal)).rejects.toMatchObject(
      { code: "voice_page" },
    );
    expect(wire).not.toHaveBeenCalled();
    expect(offlineSpeechAvailable).not.toHaveBeenCalled();
    expect(captureWave).not.toHaveBeenCalled();
  });
  it("does not request audio if the page has no offline path", async () => {
    vi.mocked(offlineSpeechAvailable).mockResolvedValue(false);
    vi.mocked(captureWaveAvailable).mockReturnValue(false);
    await expect(prepareVoice(active, controller.signal)).rejects.toMatchObject(
      { code: "voice_device" },
    );
    expect(wire).not.toHaveBeenCalled();
    expect(captureWave).not.toHaveBeenCalled();
    expect(listenOffline).not.toHaveBeenCalled();
  });
  it("refuses any capture on an old or initially disabled grant", async () => {
    await expect(run("browser", stopped)).rejects.toMatchObject({
      code: "voice_off",
    });
    expect(wire).not.toHaveBeenCalled();
    mockCalls(stopped);
    await expect(run()).rejects.toMatchObject({ code: "voice_off" });
    expect(listenOffline).not.toHaveBeenCalled();
  });
  it.each([0, 45, 640045])(
    "rejects a %s-byte clip before transferring it",
    async (size) => {
      mockCalls(active, active);
      vi.mocked(captureWave).mockImplementation(() => ({
        result: Promise.resolve(sample(size)),
        stop: vi.fn(),
      }));
      await expect(run("mac")).rejects.toMatchObject({ code: "voice_format" });
      expect(wire.mock.calls.map(([p]) => p)).toEqual([
        permissions,
        permissions,
      ]);
    },
  );
  it.each([0, 1, 2, 3])(
    "revocation at step %i denies the result and prevents further work",
    async (where) => {
      const replies: unknown[] = [active, active, { ...ready, text }, active];
      replies[where] =
        where === 2 ? { ...ready, text, revision: stopped.revision } : stopped;
      mockCalls(...replies);
      await expect(run("mac")).rejects.toMatchObject({ code: "voice_off" });
      expect(wire).toHaveBeenCalledTimes(where + 1);
      expect(vi.getTimerCount()).toBe(0);
    },
  );
  it.each(["offline", "pagehide", "hidden", "revoked", "abort", "poll"])(
    "drops late text when %s interrupts the recording",
    async (reason) => {
      const started = Promise.withResolvers<void>();
      let signal: AbortSignal | undefined;
      mockCalls(active, stopped);
      vi.mocked(listenOffline).mockImplementation((s) => {
        signal = s;
        const pending = Promise.withResolvers<string>();
        s.addEventListener("abort", () => pending.resolve(text), {
          once: true,
        });
        started.resolve();
        return { result: pending.promise, stop: vi.fn() };
      });
      const result = expect(run()).rejects.toBeDefined();
      await started.promise;
      if (reason === "hidden") {
        Object.defineProperty(document, "hidden", { value: true });
        document.dispatchEvent(new Event("visibilitychange"));
      } else if (reason === "abort") controller.abort();
      else if (reason === "revoked") channels.at(-1)?.onmessage?.();
      else if (reason === "poll") await vi.advanceTimersByTimeAsync(2000);
      else window.dispatchEvent(new Event(reason));
      await result;
      expect(signal?.aborted).toBe(true);
      expect(wire).toHaveBeenCalledTimes(reason === "poll" ? 2 : 1);
      expect(channels.at(-1)?.close).toHaveBeenCalledOnce();
      expect(vi.getTimerCount()).toBe(0);
    },
  );
  it("never keeps an untrusted engine's text or an error message in diagnostics", async () => {
    const diag = "fictional-language-diagnostic-words";
    mockCalls(
      active,
      active,
      Response.json(
        { error: { code: "voice_unavailable", message: diag } },
        { status: 503 },
      ),
    );
    await expect(run("mac")).rejects.toMatchObject({
      code: "voice_unavailable",
    });
    expect(JSON.stringify(recentErrors())).not.toContain(diag);
    expect(JSON.stringify(recentErrors())).not.toContain(text);
  });
  it.each([
    " ",
    "\uFFFD",
    "a\u0000b",
    "文".repeat(1025),
    "密钥：虚构内容",
    "password=fiction",
    "token:fiction",
    "secret=fiction",
    "api_key:sample",
  ])("rejects invalid text #%#", (raw) => {
    expect(() => reviewable(raw)).toThrow();
  });
  it("keeps the whole dictation until the user chooses what to send", () => {
    const phrase = "这段原文很长".repeat(42);
    expect(reviewable("  " + phrase + "\n\t末尾 ")).toBe(phrase + " 末尾");
  });
});

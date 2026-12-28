// @vitest-environment node
// Synthetic event sources and numeric PCM only. No browser, devices or network.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  captureWave,
  captureWaveAvailable,
  listenOffline,
  offlineSpeechAvailable,
  offlineSpeechMessage,
  offlineSpeechUnavailable,
} from "@/lib/offline-speech";
import { localSupport, voiceDraft } from "@/phone/local-voice";
import { ask, type LocalModel } from "@/phone/local-model";
import { hasCompanionSource, watchArticle } from "@/phone/article-companion";
import type { News } from "@/phone/projection";
import type { Snapshot } from "@/phone/session";
import { clipKind, readClip } from "@/phone/local-clip";

function page() {
  const win = Object.assign(new EventTarget(), {
    isSecureContext: true,
    top: null as EventTarget | null,
  });
  win.top = win;
  const doc = Object.assign(new EventTarget(), {
    hidden: false,
    featurePolicy: { allowsFeature: vi.fn(() => true) },
  });
  vi.stubGlobal("window", win);
  vi.stubGlobal("document", doc);
  return { win, doc };
}

const decline = vi.fn(() => {
  throw new Error("Unexpected I/O");
});
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", decline);
  vi.stubGlobal("webkitSpeechRecognition", decline);
  vi.stubGlobal("SpeechRecognition", undefined);
});
afterEach(() => {
  try {
    expect(decline).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  } finally {
    vi.useRealTimers();
    vi.clearAllMocks();
  }
});

function speech() {
  const available = vi.fn(async () => "available");
  const start = vi.fn(),
    stop = vi.fn(),
    abort = vi.fn();
  const devices: Speech[] = [];
  class Speech {
    processLocally = false;
    lang = "";
    static available = available;
    static install = decline;
    constructor() {
      devices.push(this);
    }
    start = start;
    stop = stop;
    abort = abort;
    onstart?: () => void;
    onend?: () => void;
    onresult?: (input: ReturnType<typeof sample>) => void;
    onerror?: (event: { error: string }) => void;
  }
  vi.stubGlobal("SpeechRecognition", Speech);
  return {
    start,
    stop,
    abort,
    available,
    get device() {
      return devices.at(-1)!;
    },
  };
}

function sample(transcript: unknown, isFinal = true) {
  return { results: [{ isFinal, 0: { transcript } }] };
}

function audio() {
  const track = { kind: "audio", readyState: "live", stop: vi.fn() };
  const stream = { getTracks: () => [track] };
  const getUserMedia = vi.fn(async () => stream);
  const left = new Float32Array([0, 0.5, -0.5, 1, -1]);
  const pcm = {
    sampleRate: 16000,
    numberOfChannels: 1,
    length: left.length,
    getChannelData: () => left,
  };
  const decode = vi.fn(async () => pcm);
  const devices: Recorder[] = [];
  const start = vi.fn(),
    stop = vi.fn();
  class Recorder {
    state = "inactive";
    mimeType = "audio/webm";
    constructor() {
      devices.push(this);
    }
    start() {
      start();
      this.state = "recording";
    }
    stop() {
      stop();
      this.state = "inactive";
    }
    onstop?: () => void;
    onerror?: () => void;
    ondataavailable?: (event: { data: Blob }) => void;
  }
  vi.stubGlobal("MediaRecorder", Recorder);
  vi.stubGlobal(
    "OfflineAudioContext",
    class {
      decodeAudioData = decode;
    },
  );
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia } });
  return {
    start,
    stop,
    getUserMedia,
    track,
    stream,
    left,
    pcm,
    decode,
    get device() {
      return devices.at(-1)!;
    },
  };
}

const signal = () => new AbortController().signal;

describe("explicit local-only microphone boundary", () => {
  it.each(["insecure", "embedded", "hidden", "policy", "revoked"])(
    "does not open any input on %s",
    async (kind) => {
      const { win, doc } = page(),
        a = audio(),
        r = speech(),
        scope = new AbortController();
      if (kind === "hidden") doc.hidden = true;
      if (kind === "insecure") win.isSecureContext = false;
      if (kind === "policy")
        doc.featurePolicy.allowsFeature.mockReturnValue(false);
      if (kind === "embedded") win.top = null;
      if (kind === "revoked") scope.abort();
      expect(await offlineSpeechAvailable(scope.signal)).toBe(false);
      if (kind !== "revoked") expect(captureWaveAvailable()).toBe(false);
      await expect(listenOffline(scope.signal).result).rejects.toThrow();
      await expect(captureWave(scope.signal).result).rejects.toThrow();
      expect(a.getUserMedia).not.toHaveBeenCalled();
      expect(r.available).not.toHaveBeenCalled();
      expect(r.start).not.toHaveBeenCalled();
    },
  );

  it.each([
    "absent",
    "unknown",
    "readonly",
    "downloadable",
    "downloading",
    "unavailable",
    "unknown-response",
  ])("never starts recognition with %s capabilities", async (kind) => {
    page();
    const api = speech();
    if (kind === "absent") vi.stubGlobal("SpeechRecognition", undefined);
    if (kind === "unknown")
      vi.stubGlobal(
        "SpeechRecognition",
        class {
          static available = api.available;
          start = decline;
        },
      );
    if (kind === "readonly")
      vi.stubGlobal(
        "SpeechRecognition",
        class {
          static available = api.available;
          get processLocally() {
            return false;
          }
          set processLocally(value: boolean) {
            void value;
          }
          start = decline;
        },
      );
    if (
      [
        "downloadable",
        "downloading",
        "unavailable",
        "unknown-response",
      ].includes(kind)
    )
      api.available.mockResolvedValue(kind);
    expect(await offlineSpeechAvailable(signal())).toBe(false);
    await expect(listenOffline(signal()).result).rejects.toMatchObject({
      reason: "unavailable",
    });
    expect(api.start).not.toHaveBeenCalled();
  });
  it("availability is side-effect free and rechecked on every start", async () => {
    page();
    const api = speech(),
      a = audio();
    expect(await offlineSpeechAvailable(signal())).toBe(true);
    expect(captureWaveAvailable()).toBe(true);
    expect(api.start).not.toHaveBeenCalled();
    api.available.mockResolvedValueOnce("downloadable");
    const message =
      await listenOffline(signal()).result.catch(offlineSpeechMessage);
    expect(message).toBe(offlineSpeechUnavailable);
    expect(api.start).not.toHaveBeenCalled();
    expect(api.available).toHaveBeenCalledTimes(2);
    expect(api.available.mock.calls).toEqual(
      Array(2).fill([{ langs: ["zh-CN"], processLocally: true }]),
    );
    expect(a.getUserMedia).not.toHaveBeenCalled();
  });
  it.each(["timeout", "cancel"])(
    "abandons delayed availability after %s without starting",
    async (kind) => {
      page();
      const api = speech(),
        scope = new AbortController();
      let done!: (value: string) => void;
      api.available.mockReturnValue(new Promise((r) => (done = r)));
      const outcome = listenOffline(scope.signal).result.catch(
        offlineSpeechMessage,
      );
      if (kind === "cancel") scope.abort();
      await vi.advanceTimersByTimeAsync(4000);
      expect(await outcome).toMatch(
        kind === "timeout" ? /本机中文识别/ : /已取消/,
      );
      done("available");
      await vi.advanceTimersByTimeAsync(20);
      expect(api.start).not.toHaveBeenCalled();
    },
  );
  it("declares local Chinese, lets the speaker stop and rejects interim text", async () => {
    page();
    const api = speech(),
      started = vi.fn(),
      session = listenOffline(signal(), started);
    await vi.advanceTimersByTimeAsync(0);
    expect(api.start).toHaveBeenCalledOnce();
    expect(api.device).toMatchObject({
      lang: "zh-CN",
      processLocally: true,
      continuous: false,
      interimResults: false,
    });
    expect(started).not.toHaveBeenCalled();
    api.device.onstart!();
    api.device.onresult!(sample("半句话", false));
    await vi.advanceTimersByTimeAsync(100);
    expect(started).toHaveBeenCalledOnce();
    session.stop();
    session.stop();
    expect(api.stop).toHaveBeenCalledOnce();
    api.device.onresult!(sample(" 请核对虚构数字 "));
    await expect(session.result).resolves.toBe("请核对虚构数字");
    expect(api.abort).toHaveBeenCalledOnce();
  });
  it.each(["", 0, "私\u202e密", "第\n一条", "中".repeat(2049)])(
    "refuses invalid recognition output case %#",
    async (text) => {
      page();
      const api = speech(),
        session = listenOffline(signal());
      await vi.advanceTimersByTimeAsync(0);
      api.device.onstart!();
      api.device.onresult!(sample(text));
      await expect(session.result).rejects.toThrow();
      expect(api.abort).toHaveBeenCalledOnce();
    },
  );
  it.each([
    "no-speech",
    "network",
    "not-allowed",
    "service-not-allowed",
    "audio-capture",
    "language-not-supported",
  ])(
    "discard %s without trying cloud speech or opening another device",
    async (error) => {
      page();
      const api = speech(),
        a = audio(),
        session = listenOffline(signal());
      await vi.advanceTimersByTimeAsync(0);
      api.device.onerror!({ error });
      await expect(session.result).rejects.toThrow();
      expect(api.abort).toHaveBeenCalledOnce();
      expect(a.getUserMedia).not.toHaveBeenCalled();
    },
  );
  it.each(["revoked", "hidden", "offline", "pagehide"])(
    "stops capture synchronously and suppresses late results on %s",
    async (event) => {
      const { win, doc } = page(),
        api = speech(),
        a = audio(),
        scope = new AbortController();
      const speechTask = listenOffline(scope.signal),
        wave = captureWave(scope.signal);
      await vi.advanceTimersByTimeAsync(0);
      api.device.onstart!();
      const late = api.device.onresult!;
      if (event === "revoked") scope.abort();
      else if (event === "hidden") {
        doc.hidden = true;
        doc.dispatchEvent(new Event("visibilitychange"));
      } else win.dispatchEvent(new Event(event));
      expect(a.track.stop).toHaveBeenCalledOnce();
      expect(a.stop).toHaveBeenCalledOnce();
      expect(api.abort).toHaveBeenCalledOnce();
      late(sample("这条已撤下"));
      await expect(speechTask.result).rejects.toMatchObject({
        name: "AbortError",
      });
      await expect(wave.result).rejects.toMatchObject({ name: "AbortError" });
      expect(a.decode).not.toHaveBeenCalled();
    },
  );
  it("stops after twenty seconds and cannot wait forever for a recognition result", async () => {
    page();
    const api = speech(),
      session = listenOffline(signal());
    const result = session.result.catch(offlineSpeechMessage);
    await vi.advanceTimersByTimeAsync(0);
    api.device.onstart!();
    await vi.advanceTimersByTimeAsync(19999);
    expect(api.stop).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(api.stop).toHaveBeenCalledOnce();
    await vi.advanceTimersByTimeAsync(8000);
    expect(await result).toMatch(/超时/);
    expect(api.abort).toHaveBeenCalledOnce();
  });
});

describe("bounded in-memory wave for the approved local model", () => {
  async function completeAtLimit(samples: Float32Array<ArrayBuffer>) {
    page();
    const a = audio();
    a.decode.mockResolvedValueOnce({
      ...a.pcm,
      length: samples.length,
      getChannelData: () => samples,
    });
    const session = captureWave(signal());
    await vi.advanceTimersByTimeAsync(19999);
    expect(a.stop).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(a.stop).toHaveBeenCalledOnce();
    expect(a.track.stop).toHaveBeenCalledOnce();
    a.device.ondataavailable!({ data: new Blob(["synthetic"]) });
    a.device.onstop!();
    return session.result;
  }

  it.each([320000, 320001, 321024, 322048])(
    "keeps every sample in the first 20 seconds of a %i frame live capture",
    async (count) => {
      const samples = new Float32Array(count);
      samples[0] = -0.25;
      samples[319999] = 0.5;
      samples.fill(-1, 320000);
      const file = await completeAtLimit(samples);
      const view = new DataView(await file.arrayBuffer());
      expect(file.size).toBe(640044);
      expect(view.getUint32(4, true)).toBe(640036);
      expect(view.getUint32(40, true)).toBe(640000);
      expect(view.getInt16(44, true)).toBe(-8192);
      expect(view.getInt16(640042, true)).toBe(16384);
      expect(samples.every((n) => n === 0)).toBe(true);
    },
  );

  it.each([322049, 336000])(
    "rejects a %i frame live capture with a timing error rather than a partial transcript",
    async (count) => {
      const samples = new Float32Array(count).fill(0.5);
      const problem =
        await completeAtLimit(samples).catch(offlineSpeechMessage);
      expect(problem).toMatch(/超出.*20 秒/);
      expect(samples.every((n) => n === 0)).toBe(true);
    },
  );

  it.each(["silent", "invalid"])(
    "never treats a %s recording with a codec tail as valid speech",
    async (kind) => {
      const samples = new Float32Array(320001);
      if (kind === "invalid") samples[0] = 0.5;
      samples[320000] = kind === "silent" ? 0.5 : Number.NaN;
      await expect(completeAtLimit(samples)).rejects.toThrow();
      expect(samples.every((n) => n === 0)).toBe(true);
    },
  );

  it("does not give a selected file even one extra frame in its header or decoded PCM", async () => {
    const file = await completeAtLimit(new Float32Array(320000).fill(0.5));
    const decoded = new Float32Array(320001).fill(0.5);
    const decode = vi.fn(async () => ({
      sampleRate: 16000,
      numberOfChannels: 1,
      length: decoded.length,
      getChannelData: () => decoded,
    }));
    const header = new DataView(await file.slice(0, 44).arrayBuffer());
    header.setUint32(4, 640038, true);
    header.setUint32(40, 640002, true);
    const over = new File([header, new Uint8Array(640002)], "custom.wav");
    await expect(readClip(over, signal(), decode)).rejects.toThrow();
    expect(decode).not.toHaveBeenCalled();
    await expect(readClip(file, signal(), decode)).rejects.toThrow();
    expect(decode).toHaveBeenCalledOnce();
    expect(decoded.every((n) => n === 0)).toBe(true);
  });

  it.each(["cancel", "timeout", "stop"])(
    "releases tracks returned after %s during a pending request",
    async (kind) => {
      page();
      const a = audio(),
        scope = new AbortController(),
        started = vi.fn();
      let done!: (value: typeof a.stream) => void;
      a.getUserMedia.mockReturnValue(new Promise((r) => (done = r)));
      const session = captureWave(scope.signal, started);
      const outcome = session.result.catch(offlineSpeechMessage);
      if (kind === "timeout") await vi.advanceTimersByTimeAsync(15_000);
      else if (kind === "cancel") scope.abort();
      else session.stop();
      expect(await outcome).toMatch(kind === "timeout" ? /超时/ : /已取消/);
      done(a.stream);
      await vi.advanceTimersByTimeAsync(10);
      expect(a.track.stop).toHaveBeenCalledOnce();
      expect(a.start).not.toHaveBeenCalled();
      expect(started).not.toHaveBeenCalled();
    },
  );
  it.each(["manual", "automatic"])(
    "creates a mono PCM file only on %s completion, zeroes samples, releases devices before decoding",
    async (kind) => {
      page();
      const a = audio(),
        started = vi.fn(),
        session = captureWave(signal(), started);
      await vi.advanceTimersByTimeAsync(0);
      expect(a.getUserMedia).toHaveBeenCalledExactlyOnceWith({
        audio: true,
        video: false,
      });
      expect(started).toHaveBeenCalledOnce();
      if (kind === "manual") {
        session.stop();
        session.stop();
      } else await vi.advanceTimersByTimeAsync(20000);
      expect(a.stop).toHaveBeenCalledOnce();
      expect(a.track.stop).toHaveBeenCalledOnce();
      expect(a.decode).not.toHaveBeenCalled();
      a.device.ondataavailable!({ data: new Blob(["synthetic"]) });
      a.device.onstop!();
      const file = await session.result;
      expect(file.name).toBe("voice.wav");
      expect(clipKind(file)).toBe("WAV");
      const bytes = new DataView(await file.arrayBuffer());
      expect(bytes.byteLength).toBe(54);
      expect(bytes.getUint32(24, true)).toBe(16000);
      expect(bytes.getUint16(22, true)).toBe(1);
      expect(bytes.getInt16(46, true)).toBe(16384);
      expect(bytes.getInt16(48, true)).toBe(-16384);
      expect(a.left).toEqual(new Float32Array(5));
      await expect(
        readClip(file, signal(), async () => ({
          ...a.pcm,
          getChannelData: () => new Float32Array(5).fill(0.5),
        })),
      ).resolves.toBeInstanceOf(Blob);
    },
  );
  it.each([
    "extra",
    "video",
    "ended",
    "failed",
    "overflow",
    "interrupted",
    "empty",
  ])("rejects %s capture before processing", async (kind) => {
    page();
    const a = audio();
    if (kind === "video") a.track.kind = "video";
    if (kind === "ended") a.track.readyState = "ended";
    const extra = { ...a.track, stop: vi.fn() };
    if (kind === "extra") a.stream.getTracks = () => [a.track, extra];
    const outcome = captureWave(signal());
    const failure = expect(outcome.result).rejects.toThrow();
    await vi.advanceTimersByTimeAsync(0);
    if (kind === "failed") a.device.onerror!();
    if (kind === "overflow")
      a.device.ondataavailable!({ data: new Blob([new Uint8Array(4194305)]) });
    if (kind === "interrupted") a.device.onstop!();
    if (kind === "empty") {
      outcome.stop();
      a.device.onstop!();
    }
    await failure;
    expect(a.track.stop).toHaveBeenCalledOnce();
    if (kind === "extra") expect(extra.stop).toHaveBeenCalledOnce();
    expect(a.decode).not.toHaveBeenCalled();
  });
  it("rejects a decoder reporting five frames but returning two, even when both are non-zero", async () => {
    page();
    const a = audio();
    a.decode.mockImplementation(async () => ({
      ...a.pcm,
      getChannelData: () => new Float32Array([0.5, -0.5]),
    }));
    const task = captureWave(signal());
    await vi.advanceTimersByTimeAsync(0);
    task.stop();
    a.device.ondataavailable!({ data: new Blob(["sample"]) });
    a.device.onstop!();
    await expect(task.result).rejects.toMatchObject({ reason: "empty" });
  });
  it("does not echo native errors", async () => {
    page();
    const a = audio();
    a.getUserMedia.mockRejectedValueOnce(
      new DOMException("synthetic identity", "NotAllowedError"),
    );
    expect(
      await captureWave(signal()).result.catch(offlineSpeechMessage),
    ).toMatch(/麦克风访问被阻止/);
    expect(offlineSpeechMessage(new Error("synthetic identity"))).not.toContain(
      "synthetic",
    );
  });
  it("discards decoded samples on a mid-decode cancellation", async () => {
    page();
    const a = audio(),
      scope = new AbortController();
    let done!: (audio: typeof a.pcm) => void;
    a.decode.mockReturnValue(new Promise((r) => (done = r)));
    const task = captureWave(scope.signal);
    await vi.advanceTimersByTimeAsync(0);
    task.stop();
    a.device.ondataavailable!({ data: new Blob(["sample"]) });
    a.device.onstop!();
    await vi.advanceTimersByTimeAsync(10);
    expect(a.decode).toHaveBeenCalledOnce();
    scope.abort();
    await expect(task.result).rejects.toMatchObject({ name: "AbortError" });
    done(a.pcm);
    await vi.advanceTimersByTimeAsync(0);
    expect(a.left).toEqual(new Float32Array(5));
  });
});

type Session = Awaited<ReturnType<LocalModel["create"]>>;
function localModel() {
  const destroy = vi.fn();
  const prompt = vi.fn<Session["prompt"]>(
    async () => '{"text":"虚构转写草稿"}',
  );
  const availability = vi.fn<LocalModel["availability"]>(
    async () => "available",
  );
  const create = vi.fn<LocalModel["create"]>(async () => ({ prompt, destroy }));
  const model = { availability, create };
  vi.stubGlobal("LanguageModel", model);
  return { model, destroy, prompt, availability, create };
}
function grant() {
  const page: News = {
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
          title: "虚构条目",
          topic: "引用",
          excerpt: "仅为摘要",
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
          text: "虚构第一句。虚构第二句。",
          source: "虚构日报",
          url: "",
          position: 2,
        },
      },
    ],
  };
  const state: Snapshot = {
    screen: "reading",
    busy: false,
    page: { view: "feed", query: {} },
    supportsNews: true,
    feed: [page],
  };
  let notify!: () => void;
  const reader = {
    snapshot: () => state,
    subscribe(callback: () => void) {
      notify = callback;
      return () => {};
    },
  };
  const scope = new AbortController(),
    item = page.items[0];
  watchArticle(reader, item, () => scope.abort());
  return { scope, item, state, refresh: () => notify(), page };
}
describe("granted original → live input → editable draft → explicit local question", () => {
  it("allows on-device dictation with no model, and never interprets the draft as a question", async () => {
    page();
    const api = speech(),
      a = audio(),
      scope = grant().scope;
    expect(await localSupport(scope.signal)).toEqual({
      audio: false,
      text: false,
      live: "speech",
    });
    expect(api.start).not.toHaveBeenCalled();
    const ready = vi.fn(),
      processing = vi.fn();
    const draft = voiceDraft("speech", scope.signal, ready, processing);
    await vi.advanceTimersByTimeAsync(0);
    api.device.onstart!();
    ready.mock.calls[0][0]();
    expect(api.stop).toHaveBeenCalledOnce();
    api.device.onresult!(sample("  只查找这一句 "));
    expect(await draft).toBe("只查找这一句");
    expect(a.getUserMedia).not.toHaveBeenCalled();
    expect(processing).not.toHaveBeenCalled();
  });
  it("refuses to truncate a question longer than the editable field", async () => {
    page();
    const api = speech(),
      scope = grant().scope;
    const draft = voiceDraft("speech", scope.signal, vi.fn(), vi.fn());
    await vi.advanceTimersByTimeAsync(0);
    api.device.onstart!();
    api.device.onresult!(sample("中".repeat(301)));
    await expect(draft).rejects.toMatchObject({ reason: "invalid" });
  });
  it("never starts the other engine automatically when recognition has become unavailable", async () => {
    page();
    const api = speech(),
      a = audio(),
      model = localModel(),
      scope = grant().scope;
    expect(await localSupport(scope.signal)).toEqual({
      audio: true,
      text: true,
      live: "speech",
    });
    api.available.mockResolvedValueOnce("downloadable");
    await expect(
      voiceDraft("speech", scope.signal, vi.fn(), vi.fn()),
    ).rejects.toMatchObject({ reason: "unavailable" });
    expect(a.getUserMedia).not.toHaveBeenCalled();
    expect(model.create).not.toHaveBeenCalled();
    expect(api.start).not.toHaveBeenCalled();
  });
  it.each(["absent", "blocked", "unavailable", "downloadable", "downloading"])(
    "does not start a recording without both local audio support and a permitted page (%s)",
    async (state) => {
      const { doc } = page(),
        a = audio(),
        model = localModel();
      if (state === "absent") vi.stubGlobal("LanguageModel", undefined);
      if (state === "blocked")
        doc.featurePolicy.allowsFeature.mockReturnValue(false);
      if (!["blocked", "absent"].includes(state))
        model.availability.mockResolvedValue(state);
      expect((await localSupport(signal())).live).toBeUndefined();
      await expect(
        voiceDraft("audio", signal(), vi.fn(), vi.fn()),
      ).rejects.toThrow();
      expect(a.getUserMedia).not.toHaveBeenCalled();
      expect(model.create).not.toHaveBeenCalled();
    },
  );
  it("rechecks on model change before touching the microphone", async () => {
    page();
    const a = audio(),
      model = localModel();
    expect((await localSupport(signal())).live).toBe("audio");
    model.availability.mockResolvedValueOnce("downloadable");
    await expect(
      voiceDraft("audio", signal(), vi.fn(), vi.fn()),
    ).rejects.toMatchObject({ reason: "unavailable" });
    expect(a.getUserMedia).not.toHaveBeenCalled();
    expect(model.create).not.toHaveBeenCalled();
  });
  it("passes anonymous samples only to transcription, then sends only the confirmed question and current sentences to local reading", async () => {
    page();
    const a = audio(),
      model = localModel(),
      { scope, item } = grant();
    a.decode.mockImplementation(async () => ({
      ...a.pcm,
      getChannelData: () => new Float32Array(a.pcm.length).fill(0.5),
    }));
    expect(await localSupport(scope.signal)).toEqual({
      audio: true,
      text: true,
      live: "audio",
    });
    const ready = vi.fn(),
      processing = vi.fn();
    const draft = voiceDraft("audio", scope.signal, ready, processing);
    await vi.advanceTimersByTimeAsync(0);
    expect(ready).toHaveBeenCalledOnce();
    expect(model.create).not.toHaveBeenCalled();
    ready.mock.calls[0][0]();
    a.device.ondataavailable!({ data: new Blob(["fake-signal"]) });
    a.device.onstop!();
    expect(await draft).toBe("虚构转写草稿");
    expect(processing).toHaveBeenCalledOnce();
    expect(model.create).toHaveBeenCalledOnce();
    expect(model.destroy).toHaveBeenCalledOnce();
    expect(model.prompt.mock.calls[0][0]).toEqual([
      {
        role: "user",
        content: [
          { type: "text", value: "请转写语音。" },
          { type: "audio", value: expect.any(Blob) },
        ],
      },
    ]);
    expect(
      model.prompt.mock.calls[0][0][0].content[1].value,
    ).not.toBeInstanceOf(File);
    model.prompt.mockResolvedValueOnce(
      '{"answer":"请看第二句。","citations":[2]}',
    );
    const answer = await ask(
      model.model,
      item.original!.text,
      { intent: "ask", question: "本人修改后要问什么？" },
      scope.signal,
    );
    expect(answer).toEqual({
      answer: "请看第二句。",
      citations: [{ quote: "虚构第二句。", start: 6, end: 12 }],
    });
    expect(model.prompt.mock.calls[1][0]).toEqual([
      {
        role: "user",
        content: [
          {
            type: "text",
            value: JSON.stringify({
              question: "本人修改后要问什么？",
              sentences: [
                [1, "虚构第一句。"],
                [2, "虚构第二句。"],
              ],
            }),
          },
        ],
      },
    ]);
    expect(model.destroy).toHaveBeenCalledTimes(2);
  });
  it.each([
    "missing",
    "research",
    "ambiguous",
    "source",
    "invalid-url",
    "summary",
    "empty",
  ])("rejects %s originals before prompting", async (reason) => {
    page();
    const a = audio(),
      api = speech(),
      { scope, item, refresh } = grant();
    expect(hasCompanionSource(item)).toBe(true);
    if (reason === "missing") item.original = undefined;
    if (reason === "research") item.section = "research";
    if (reason === "ambiguous") item.original!.state = "ambiguous";
    if (reason === "source") item.original!.source = "另一个来源";
    if (reason === "invalid-url")
      item.original!.url = "https://example.org/revised";
    if (reason === "summary") item.time_info.basis = "confirmed";
    if (reason === "empty") item.original!.text = "  ";
    expect(hasCompanionSource(item)).toBe(false);
    refresh();
    expect(scope.signal.aborted).toBe(true);
    await expect(
      voiceDraft("speech", scope.signal, vi.fn(), vi.fn()),
    ).rejects.toMatchObject({ name: "AbortError" });
    expect(a.getUserMedia).not.toHaveBeenCalled();
    expect(api.start).not.toHaveBeenCalled();
  });
  it.each(["withdrawal", "replacement", "new-source", "changed", "offline"])(
    "aborts live recording on %s without creating a model",
    async (reason) => {
      page();
      const a = audio(),
        model = localModel(),
        { scope, page: current, state, refresh, item } = grant();
      const draft = voiceDraft("audio", scope.signal, vi.fn(), vi.fn());
      await vi.advanceTimersByTimeAsync(0);
      expect(a.start).toHaveBeenCalledOnce();
      if (reason === "withdrawal") current.items = [];
      if (reason === "replacement") current.items = [{ ...item }];
      if (reason === "new-source") item.original!.source = "新来源";
      if (reason === "changed") state.screen = "changed";
      if (reason === "offline") state.fault = "offline";
      refresh();
      expect(a.track.stop).toHaveBeenCalledOnce();
      await expect(draft).rejects.toMatchObject({ name: "AbortError" });
      expect(model.create).not.toHaveBeenCalled();
      expect(a.decode).not.toHaveBeenCalled();
    },
  );
  it("destroys an in-flight transcription immediately when the phone no longer has that original", async () => {
    page();
    const a = audio(),
      model = localModel(),
      { scope, page: current, refresh } = grant();
    a.decode.mockImplementation(async () => ({
      ...a.pcm,
      getChannelData: () => new Float32Array(a.pcm.length).fill(0.5),
    }));
    const delayed = Promise.withResolvers<string>();
    model.prompt.mockReturnValueOnce(delayed.promise);
    const ready = vi.fn(),
      draft = voiceDraft("audio", scope.signal, ready, vi.fn());
    await vi.advanceTimersByTimeAsync(0);
    ready.mock.calls[0][0]();
    a.device.ondataavailable!({ data: new Blob(["fake-signal"]) });
    a.device.onstop!();
    await vi.advanceTimersByTimeAsync(10);
    expect(model.create).toHaveBeenCalledOnce();
    current.items = [];
    refresh();
    expect(model.destroy).toHaveBeenCalledOnce();
    await expect(draft).rejects.toMatchObject({ name: "AbortError" });
    delayed.resolve('{"text":"已经过期的草稿"}');
    await delayed.promise;
    expect(model.prompt).toHaveBeenCalledOnce();
  });
});

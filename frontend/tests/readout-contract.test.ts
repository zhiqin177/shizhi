// @vitest-environment node
// Inert event sources only. Does not use browser voices or play audio.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  playLocal,
  stopReadout,
  type ReadoutStatus,
} from "@/lib/local-readout";
import {
  pinAction,
  type CompanionPin,
} from "@/components/companion-rail/contracts";

class FakePhrase {
  voice?: typeof local;
  lang = "";
  onstart?: (() => void) | null;
  onend?: (() => void) | null;
  onerror?: (() => void) | null;
  constructor(public text: string) {}
}
const local = { voiceURI: "test-local", lang: "zh-CN", localService: true };
const cloud = { voiceURI: "test-remote", lang: "zh-CN", localService: false };
const speak = vi.fn<(part: FakePhrase) => void>();
const cancel = vi.fn();
const getVoices = vi.fn(() => [cloud, local]);
const track = vi.fn<(next: ReadoutStatus) => void>();
let synth: EventTarget;
let scope: AbortController;
function start(text = "虚构单条资讯的结论。") {
  playLocal(text, scope.signal, track);
}
describe("read only displayed text on an installed voice", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    scope = new AbortController();
    synth = Object.assign(new EventTarget(), { getVoices, cancel, speak });
    const win = Object.assign(new EventTarget(), { speechSynthesis: synth });
    Object.assign(win, { top: win });
    vi.stubGlobal("window", win);
    vi.stubGlobal(
      "document",
      Object.assign(new EventTarget(), { hidden: false }),
    );
    vi.stubGlobal("SpeechSynthesisUtterance", FakePhrase);
    getVoices.mockReturnValue([cloud, local]);
  });
  afterEach(() => {
    stopReadout();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });
  it("never chooses the default network or a non-Chinese voice", () => {
    getVoices.mockReturnValue([cloud, { ...local, lang: "en-US" }]);
    start();
    vi.advanceTimersByTime(2000);
    expect(track).toHaveBeenLastCalledWith("unavailable");
    expect(speak).not.toHaveBeenCalled();
    expect(cancel).not.toHaveBeenCalled();
  });
  it("handles a list that is available only after voiceschanged", () => {
    getVoices.mockReturnValue([]);
    start();
    expect(speak).not.toHaveBeenCalled();
    getVoices.mockReturnValue([cloud, local]);
    synth.dispatchEvent(new Event("voiceschanged"));
    const phrase = speak.mock.calls[0][0];
    expect(phrase.voice).toBe(local);
    expect(phrase.lang).toBe("zh-CN");
    phrase.onstart?.();
    expect(track).toHaveBeenLastCalledWith("playing");
  });
  it("keeps the last sentence and never queues the whole text", async () => {
    const text = "虚构外观与对照样本持续变化。".repeat(57) + "最后一句。";
    start(text);
    let heard = "";
    let i = 0;
    while (speak.mock.calls[i] && i < 99) {
      expect(speak).toHaveBeenCalledTimes(i + 1);
      const part = speak.mock.calls[i++][0];
      expect(part.voice).toBe(local);
      heard += part.text;
      part.onend?.();
      await Promise.resolve();
    }
    expect(heard).toBe(text);
    expect(track).toHaveBeenLastCalledWith("idle");
    expect(cancel).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });
  it.each([
    "pagehide",
    "hidden",
    "offline",
    "hashchange",
    "popstate",
    "revoke",
    "stop",
  ])("cancels at %s without reading the rest", async (kind) => {
    start("虚构原文".repeat(120));
    const late = speak.mock.calls[0][0].onend;
    if (kind === "revoke") scope.abort();
    else if (kind === "stop") stopReadout();
    else if (kind === "hidden") {
      Object.defineProperty(document, "hidden", { value: true });
      document.dispatchEvent(new Event("visibilitychange"));
    } else window.dispatchEvent(new Event(kind));
    late?.();
    await Promise.resolve();
    expect(cancel).toHaveBeenCalledOnce();
    expect(speak).toHaveBeenCalledOnce();
    expect(track).toHaveBeenLastCalledWith("idle");
    expect(vi.getTimerCount()).toBe(0);
  });
  it("requires a stable installed voice even for the next phrase", async () => {
    start("甲".repeat(350));
    getVoices.mockReturnValue([cloud]);
    speak.mock.calls[0][0].onend?.();
    await Promise.resolve();
    expect(speak).toHaveBeenCalledOnce();
    expect(track).toHaveBeenLastCalledWith("unavailable");
  });
  it("stops previous speech before another answer and ignores late events", async () => {
    start("甲".repeat(300));
    const late = speak.mock.calls[0][0].onend;
    start("第二篇");
    late?.();
    await Promise.resolve();
    expect(speak).toHaveBeenCalledTimes(2);
    expect(cancel).toHaveBeenCalledOnce();
    expect(speak.mock.calls[1][0].text).toBe("第二篇");
  });
  it("handles a stalled synthesis without leaving its timer", () => {
    start();
    vi.advanceTimersByTime(66000);
    expect(cancel).toHaveBeenCalledOnce();
    expect(track).toHaveBeenLastCalledWith("failed");
    expect(vi.getTimerCount()).toBe(0);
  });
  it("speaks plain text only", () => {
    start("<speak>原句</speak>");
    expect(speak.mock.calls[0][0].text).not.toMatch(/[<>]/);
  });
  it("does not read a revoked article", () => {
    scope.abort();
    start();
    expect(getVoices).not.toHaveBeenCalled();
    expect(speak).not.toHaveBeenCalled();
  });
});

describe("explicit ask from excerpt", () => {
  const pin: CompanionPin = {
    id: "a".repeat(32),
    version: 2,
    label: "虚构原句",
    scope: "selection",
  };
  it("binds a new request even if the last view was a different conversation", () => {
    expect(pinAction(1, 0, pin)).toBe("select");
    expect(pinAction(2, 1, pin)).toBe("select");
  });
  it("does not override a later explicit choice, a missing pin or other hosts", () => {
    expect(pinAction(1, 1, pin)).toBe("keep");
    expect(pinAction(2, 0, null)).toBe("keep");
    expect(pinAction(undefined, 0, pin)).toBe("keep");
  });
  it("accepts a draft of the same excerpt at the exact same version only", () => {
    expect(pinAction(3, 2, pin, { kind: "pin", pin })).toBe("select");
    expect(
      pinAction(3, 2, pin, { kind: "pin", pin: { ...pin, version: 1 } }),
    ).toBe("review");
    expect(pinAction(3, 2, pin, { kind: "library" })).toBe("review");
    expect(
      pinAction(3, 2, pin, {
        kind: "dialogue",
        id: "b".repeat(32),
        pinId: pin.id,
        version: 1,
        count: 1,
        label: "另一问",
        scope: "selection",
      }),
    ).toBe("review");
  });
});

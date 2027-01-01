import {
  bytes,
  normalizeRecording,
  RecordingOverrun,
  seconds,
} from "./offline-speech-wave";

export const offlineSpeechUnavailable =
  "当前浏览器没有可直接使用的本机中文识别。拾知不会自动下载语言包或改用云端识别。";

const messages = {
  unavailable: offlineSpeechUnavailable,
  denied: "麦克风访问被阻止。请检查当前页面和系统的麦克风权限，或改用文字。",
  device: "未能使用麦克风。请检查设备后重试，或改用文字。",
  empty: "没能听清，请靠近麦克风再说一次，或改用文字。",
  timedOut: "本次语音处理超时，已停止。请重试或改用文字。",
  overrun: "录音超出 20 秒，本次未转写。请缩短问题再试。",
  cancelled: "已取消，未保留录音或转写。",
  invalid: "无法核对这次转写。请说短一些，或改用文字。",
};

class SpeechFailure extends Error {
  constructor(readonly reason: keyof typeof messages) {
    super(reason);
  }
}

// Never display the native error, which can contain device details.
export function offlineSpeechMessage(error: unknown) {
  if (error instanceof SpeechFailure) return messages[error.reason];
  if (error instanceof Error && error.name === "AbortError")
    return messages.cancelled;
  return messages.device;
}

type Recognizer = {
  processLocally: boolean;
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: SpeechRecognitionEvent) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEvent) => void) | null;
  onstart: (() => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
};
type SpeechAPI = {
  new (): Recognizer;
  available(options: {
    langs: string[];
    processLocally: true;
  }): Promise<string>;
};
const language = "zh-CN";

function usablePage() {
  if (
    typeof window === "undefined" ||
    !window.isSecureContext ||
    window.top !== window ||
    document.hidden
  )
    return false;
  const page = document as Document & {
    featurePolicy?: { allowsFeature: (feature: string) => boolean };
  };
  return page.featurePolicy?.allowsFeature("microphone") !== false;
}

// No vendor-prefixed or network-capable fallback. Check the actual local
// language before every start. A downloadable language is not available.
async function engine(signal: AbortSignal) {
  if (signal.aborted || !usablePage()) return;
  const api = (globalThis as { SpeechRecognition?: SpeechAPI })
    .SpeechRecognition;
  if (typeof api !== "function" || typeof api.available !== "function") return;
  const recognition = new api();
  // Assigning an unknown property would not force offline processing.
  if (!("processLocally" in recognition)) return;
  recognition.processLocally = true;
  if (!recognition.processLocally) return;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let cancel: () => void;
  const interrupted = new Promise<undefined>((resolve) => {
    cancel = () => resolve(undefined);
    signal.addEventListener("abort", cancel, { once: true });
    timer = setTimeout(cancel, 4000);
  });
  try {
    const status = await Promise.race([
      api.available({ langs: [language], processLocally: true }),
      interrupted,
    ]);
    if (status === "available" && !signal.aborted && usablePage())
      return recognition;
  } finally {
    clearTimeout(timer);
    signal.removeEventListener("abort", cancel!);
  }
}

export async function offlineSpeechAvailable(signal: AbortSignal) {
  try {
    return !!(await engine(signal));
  } catch {
    return false;
  }
}

export function captureWaveAvailable() {
  try {
    return (
      usablePage() &&
      typeof File === "function" &&
      typeof MediaRecorder === "function" &&
      typeof OfflineAudioContext === "function" &&
      typeof navigator.mediaDevices?.getUserMedia === "function"
    );
  } catch {
    return false;
  }
}

type Capture<T> = { result: Promise<T>; stop: () => void };
type Session = {
  signal: AbortSignal;
  started: (stop: () => void) => void;
};

// Each session has a maximum permission wait, recording duration, and finish
// time. stop() keeps the current utterance. Aborting drops all pending work.
function capture<T>(
  scope: AbortSignal,
  onStart: (() => void) | undefined,
  run: (session: Session) => Promise<T>,
): Capture<T> {
  const controller = new AbortController();
  const { signal } = controller;
  const cancel = () => controller.abort();
  const hide = () => {
    if (document.hidden) cancel();
  };
  const expiry = () => controller.abort(new SpeechFailure("timedOut"));
  let timer: ReturnType<typeof setTimeout> | undefined;
  let finish: (() => void) | undefined;
  let finishing = false;

  function stop() {
    if (signal.aborted || finishing) return;
    if (!finish) return cancel();
    finishing = true;
    clearTimeout(timer);
    timer = setTimeout(expiry, 8000);
    try {
      finish();
    } catch {
      controller.abort(new SpeechFailure("device"));
    }
  }

  function started(end: () => void) {
    if (signal.aborted || finish) return;
    finish = end;
    clearTimeout(timer);
    timer = setTimeout(stop, seconds * 1000);
    try {
      onStart?.();
    } catch {
      cancel();
    }
  }

  const result = (async () => {
    scope.throwIfAborted();
    if (!usablePage()) throw new SpeechFailure("denied");
    timer = setTimeout(expiry, 15_000);
    scope.addEventListener("abort", cancel, { once: true });
    window.addEventListener("pagehide", cancel);
    window.addEventListener("offline", cancel);
    document.addEventListener("visibilitychange", hide);
    const interrupted = new Promise<never>((_, reject) => {
      signal.addEventListener("abort", () => reject(signal.reason), {
        once: true,
      });
    });
    try {
      const value = await Promise.race([run({ signal, started }), interrupted]);
      signal.throwIfAborted();
      if (!usablePage()) throw new SpeechFailure("cancelled");
      return value;
    } catch (error) {
      signal.throwIfAborted();
      if (error instanceof SpeechFailure) throw error;
      if (
        error instanceof Error &&
        ["NotAllowedError", "SecurityError"].includes(error.name)
      )
        throw new SpeechFailure("denied");
      throw new SpeechFailure("device");
    } finally {
      cancel();
      clearTimeout(timer);
      scope.removeEventListener("abort", cancel);
      window.removeEventListener("pagehide", cancel);
      window.removeEventListener("offline", cancel);
      document.removeEventListener("visibilitychange", hide);
    }
  })();
  return { result, stop };
}

export function listenOffline(
  signal: AbortSignal,
  onStart?: () => void,
): Capture<string> {
  return capture(signal, onStart, async ({ signal, started }) => {
    const recognizer = await engine(signal);
    signal.throwIfAborted();
    if (!recognizer) throw new SpeechFailure("unavailable");
    recognizer.lang = language;
    recognizer.continuous = false;
    recognizer.interimResults = false;
    if (recognizer.processLocally !== true || !usablePage())
      throw new SpeechFailure("unavailable");
    return new Promise<string>((resolve, reject) => {
      signal.addEventListener(
        "abort",
        () => {
          recognizer.onresult =
            recognizer.onend =
            recognizer.onerror =
            recognizer.onstart =
              null;
          try {
            recognizer.abort();
          } catch {
            /* already stopped */
          }
        },
        { once: true },
      );
      recognizer.onstart = () => started(() => recognizer.stop());
      recognizer.onend = () => reject(new SpeechFailure("empty"));
      recognizer.onerror = ({ error }) => {
        const reason =
          error === "not-allowed" || error === "service-not-allowed"
            ? "denied"
            : error === "no-speech"
              ? "empty"
              : error === "audio-capture"
                ? "device"
                : "unavailable";
        reject(new SpeechFailure(reason));
      };
      recognizer.onresult = ({ results }) => {
        if (signal.aborted) return;
        const first = results?.[0];
        if (!first?.isFinal) return;
        const text = first[0]?.transcript;
        if (
          typeof text !== "string" ||
          text.length > 2048 ||
          /[\p{Cc}\p{Surrogate}\u202a-\u202e\u2066-\u2069]/u.test(text)
        )
          return reject(new SpeechFailure("invalid"));
        if (!text.trim()) return reject(new SpeechFailure("empty"));
        resolve(text.trim());
      };
      recognizer.start();
    });
  });
}

function release(stream: MediaStream) {
  for (const track of stream.getTracks()) {
    try {
      track.stop();
    } catch {
      /* already stopped */
    }
  }
}

// Optional, local level meter. Tap the same live track without monitoring it through the speakers.
function measure(stream: MediaStream, level: (n: number) => void) {
  let ctx: AudioContext | undefined;
  let tick: number | undefined;
  function end() {
    if (tick !== undefined) window.clearInterval(tick);
    if (ctx) void ctx.close().catch(() => {});
    ctx = undefined;
  }
  try {
    ctx = new AudioContext();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 256;
    ctx.createMediaStreamSource(stream).connect(analyser);
    const bytes = new Uint8Array(256);
    tick = window.setInterval(() => {
      analyser.getByteTimeDomainData(bytes);
      let energy = 0;
      for (const v of bytes) energy += (v - 128) ** 2;
      level(Math.min(1, Math.sqrt(energy / bytes.length) / 18));
    }, 85);
  } catch {
    end();
  }
  return end;
}

async function record(
  { signal, started }: Session,
  level?: (n: number) => void,
) {
  if (!captureWaveAvailable()) throw new SpeechFailure("unavailable");
  const stream = await navigator.mediaDevices.getUserMedia({
    video: false,
    audio: true,
  });
  // getUserMedia cannot be cancelled while the browser is prompting.
  // A response after timeout, dismissal, navigation or revocation must be
  // released even when the caller has already gone away.
  if (signal.aborted || !usablePage()) {
    release(stream);
    throw new SpeechFailure("cancelled");
  }
  let released = false;
  let endMeter: (() => void) | undefined;
  const close = () => {
    endMeter?.();
    endMeter = undefined;
    if (!released) release(stream);
    released = true;
  };
  signal.addEventListener("abort", close, { once: true });
  const tracks = stream.getTracks();
  if (
    tracks.length !== 1 ||
    tracks[0].kind !== "audio" ||
    tracks[0].readyState !== "live"
  )
    throw new SpeechFailure("device");

  const recorder = new MediaRecorder(stream, { audioBitsPerSecond: 64_000 });
  return new Promise<Blob>((resolve, reject) => {
    const chunks: Blob[] = [];
    let total = 0;
    let stopping = false;
    signal.addEventListener(
      "abort",
      () => {
        recorder.ondataavailable = recorder.onerror = recorder.onstop = null;
        chunks.length = 0;
        try {
          if (recorder.state !== "inactive") recorder.stop();
        } catch {
          /* tracks have already been released */
        }
      },
      { once: true },
    );
    recorder.onerror = () => reject(new SpeechFailure("device"));
    recorder.ondataavailable = ({ data }) => {
      total += data.size;
      if (total > bytes) return reject(new SpeechFailure("invalid"));
      if (data.size) chunks.push(data);
    };
    recorder.onstop = () => {
      close();
      if (!stopping) return reject(new SpeechFailure("device"));
      if (!total) return reject(new SpeechFailure("empty"));
      resolve(new Blob(chunks, { type: recorder.mimeType }));
      chunks.length = 0;
    };
    recorder.start();
    if (level) endMeter = measure(stream, level);
    started(() => {
      stopping = true;
      try {
        recorder.stop();
      } finally {
        close();
      }
    });
  });
}

// The anonymous WAV stays in memory. Callers only use this path when an
// approved local transcription engine is available.
export function captureWave(
  signal: AbortSignal,
  onStart?: () => void,
  level?: (n: number) => void,
): Capture<File> {
  return capture(signal, onStart, async (session) => {
    const { signal } = session;
    const data = await record(session, level);
    signal.throwIfAborted();
    const raw = await data.arrayBuffer();
    try {
      const wave = await normalizeRecording(raw, signal);
      signal.throwIfAborted();
      return new File([wave], "voice.wav", { type: "audio/wav" });
    } catch (error) {
      signal.throwIfAborted();
      if (error instanceof RecordingOverrun) throw new SpeechFailure("overrun");
      throw new SpeechFailure("empty");
    } finally {
      if (raw.byteLength) new Uint8Array(raw).fill(0);
    }
  });
}

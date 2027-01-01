import { z } from "zod";
import { call, ReadError } from "./client";
import {
  captureWave,
  captureWaveAvailable,
  listenOffline,
  offlineSpeechAvailable,
  offlineSpeechMessage,
} from "./offline-speech";

const revision = z.string().regex(/^[a-f0-9]{32}$/);
const permission = z.strictObject({
  schema_version: z.literal("voice.local.v1"),
  enabled: z.boolean(),
  revision,
});
const ready = z.strictObject({ engine: z.literal("mac-local"), revision });
const captured = ready.extend({ text: z.string().min(1).max(2048) });
const permissionPath = "desk/settings/voice";
const channel = "shizhi.voice.permission.v1";
export type VoiceGrant = z.infer<typeof permission>;
export type Engine = "browser" | "mac";

export function readVoice(signal: AbortSignal) {
  return call(permissionPath, permission, signal);
}

export async function changeVoice(
  current: VoiceGrant,
  enabled: boolean,
  signal: AbortSignal,
) {
  const value = await call(permissionPath, permission, signal, "PUT", {
    enabled,
    confirm: true,
    revision: current.revision,
  });
  if (
    value.enabled !== enabled ||
    (current.enabled !== enabled && value.revision === current.revision)
  )
    throw new ReadError("stale", 409);
  // A broadcast can invalidate but can never grant microphone access. Another
  // tab might not support this API, so active recordings also recheck by HTTP.
  try {
    const event = new BroadcastChannel(channel);
    event.postMessage("invalidate");
    event.close();
  } catch {
    // Optional fast path only.
  }
  return value;
}

export function voiceMessage(error: unknown) {
  if (!(error instanceof ReadError)) return offlineSpeechMessage(error);
  if (error.status === 404)
    return "这个版本没有语音接口，请重新打开本机正式版。";
  if (error.status === 409) return "语音设置已变化，请重新核对。";
  return error.message;
}

function ensure(grant: VoiceGrant, other: string, signal: AbortSignal) {
  signal.throwIfAborted();
  if (!grant.enabled || grant.revision !== other)
    throw new ReadError("voice_off", 403);
}

async function current(g: VoiceGrant, signal: AbortSignal) {
  const latest = await readVoice(signal);
  ensure(latest, g.revision, signal);
}

export async function prepareVoice(
  g: VoiceGrant,
  signal: AbortSignal,
): Promise<Engine> {
  ensure(g, g.revision, signal);
  const page = document as Document & {
    featurePolicy?: { allowsFeature?: (name: string) => boolean };
  };
  if (page.featurePolicy?.allowsFeature?.("microphone") === false)
    throw new ReadError("voice_page", 403);
  if (await offlineSpeechAvailable(signal)) {
    await current(g, signal);
    return "browser";
  }
  signal.throwIfAborted();
  if (!captureWaveAvailable()) throw new ReadError("voice_device");
  const result = await call("desk/reading/voice/check", ready, signal, "POST", {
    revision: g.revision,
    confirm: true,
  });
  ensure(g, result.revision, signal);
  return "mac";
}

async function transcribe(g: VoiceGrant, file: File, signal: AbortSignal) {
  signal.throwIfAborted();
  if (file.size < 46 || file.size > 640044 || file.type !== "audio/wav")
    throw new ReadError("voice_format", 422);
  const bytes = new Uint8Array(await file.arrayBuffer());
  try {
    signal.throwIfAborted();
    let raw = "";
    for (let i = 0; i < bytes.length; i += 8192)
      raw += String.fromCharCode(...bytes.subarray(i, i + 8192));
    const response = await call(
      "desk/reading/voice/transcribe",
      captured,
      signal,
      "POST",
      {
        revision: g.revision,
        confirm: true,
        wav: btoa(raw),
      },
    );
    ensure(g, response.revision, signal);
    return response.text;
  } finally {
    bytes.fill(0);
  }
}

export function reviewable(value: string) {
  const result = value.trim().replace(/\s+/gu, " ");
  if (!result) throw new ReadError("voice_empty", 422);
  if (
    [...result].length > 1024 ||
    /[\p{Cc}\p{Cs}\uFFFD]/u.test(result) ||
    /(?:password|secret|token|authorization|api[-_ ]?key|密码|密钥|邀请码)\s*[:=：]\s*\S+|(?:sk-|AKI[AD])[A-Za-z0-9_-]{8,}/iu.test(
      result,
    )
  )
    throw new ReadError("voice_format", 422);
  return result;
}

// Hands the caller a draft. Deliberately has no access to a reading source,
// question/answer transport, model settings, browser storage or file paths.
export async function dictate(
  grant: VoiceGrant,
  engine: Engine,
  cancel: AbortSignal,
  listening: (finish: () => void) => void,
  processing: () => void,
  options?: {
    convert?: (file: File, signal: AbortSignal) => Promise<string>;
    meter?: (level: number) => void;
  },
) {
  ensure(grant, grant.revision, cancel);
  const op = new AbortController();
  const { signal } = op;
  const close = () => op.abort();
  const visible = () => {
    if (document.hidden) close();
  };
  let stale: unknown;
  const invalidate = (cause: unknown) => {
    stale = cause;
    close();
  };
  let timer: ReturnType<typeof setTimeout> | undefined;
  let events: BroadcastChannel | undefined;
  function schedule() {
    if (signal.aborted) return;
    timer = setTimeout(() => {
      void current(grant, signal).then(schedule, (e) => {
        if (!signal.aborted) invalidate(e);
      });
    }, 2000);
  }
  cancel.addEventListener("abort", close, { once: true });
  document.addEventListener("visibilitychange", visible);
  window.addEventListener("pagehide", close);
  window.addEventListener("offline", close);
  try {
    try {
      events = new BroadcastChannel(channel);
      events.onmessage = () => invalidate(new ReadError("voice_off", 403));
    } catch {
      // Active HTTP checks below work without BroadcastChannel.
    }
    visible();
    await current(grant, signal);
    schedule();
    const onStart = () => {
      if (!signal.aborted) listening(() => s.stop());
    };
    const s =
      engine === "browser"
        ? listenOffline(signal, onStart)
        : captureWave(signal, onStart, options?.meter);
    const audio = await s.result;
    signal.throwIfAborted();
    processing();
    await current(grant, signal);
    const text =
      typeof audio === "string"
        ? audio
        : options?.convert
          ? await options.convert(audio, signal)
          : await transcribe(grant, audio, signal);
    await current(grant, signal);
    ensure(grant, grant.revision, signal);
    return reviewable(text);
  } catch (error) {
    throw stale ?? error;
  } finally {
    clearTimeout(timer);
    events?.close();
    cancel.removeEventListener("abort", close);
    document.removeEventListener("visibilitychange", visible);
    window.removeEventListener("pagehide", close);
    window.removeEventListener("offline", close);
    close();
  }
}

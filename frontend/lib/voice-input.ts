import { z } from "zod";
import { call, ReadError } from "./client";
import type { reviewedChanges } from "./settings-models";
import type { VoiceGrant } from "./voice";

const rev = z.string().regex(/^[0-9a-f]{32}$/);
const model = z.string().regex(/^[A-Za-z0-9.:/@_+-]{0,128}$/);
const engine = z.enum(["local", "qwen", "api"]);
export const qwenInput = "qwen-audio-3.1-realtime-plus";
const path = "desk/settings/voice/input";
export const inputChange = "shizhi:voice-input";
const prefs = z
  .strictObject({
    schema_version: z.literal("voice.input.v1"),
    revision: rev,
    config_revision: rev,
    preferred: engine,
    effective: engine,
    model,
    api_model: model,
    api_target: z.string(),
    api_ready: z.boolean(),
    qwen_ready: z.boolean(),
    metered_allowed: z.boolean(),
    verified: z.boolean(),
  })
  .refine((v) =>
    v.effective === "local"
      ? !v.verified && !v.model
      : v.preferred === v.effective &&
        v.verified &&
        v.metered_allowed &&
        (v.effective === "qwen"
          ? v.qwen_ready && v.model === qwenInput
          : v.api_ready &&
            !!v.api_target &&
            !!v.model &&
            v.api_model === v.model),
  );
const dictated = z.strictObject({
  revision: rev,
  selection: rev,
  config_revision: rev,
  engine,
  model,
  text: z.string().min(1).max(2048),
  fallback: z.boolean(),
});
export type VoiceInput = z.infer<typeof prefs>;
export type VoiceEngine = z.infer<typeof engine>;
export const readInput = (signal: AbortSignal) => call(path, prefs, signal);
export function routeName(p: VoiceInput) {
  if (p.effective === "qwen") return "千问";
  if (p.effective === "local") return "本机";
  const services: Record<string, string> = {
    "https://aihubmix.com/v1": "AIHubMix",
    "https://dashscope.aliyuncs.com/compatible-mode/v1": "百炼",
    "https://ark.cn-beijing.volces.com/api/v3": "方舟",
  };
  const name = services[p.api_target];
  return name ? name + " · " + p.model : p.model;
}
export function routeTitle(p: VoiceInput) {
  if (p.effective === "local") return "本机";
  if (p.effective === "qwen") return "阿里云百炼 · 北京 · " + p.model;
  return p.api_target + " · " + p.model;
}
const key = () => crypto.randomUUID().replaceAll("-", "");

export async function setInput(
  p: VoiceInput,
  preferred: VoiceEngine,
  apiModel: string,
  signal: AbortSignal,
  choices?: ReturnType<typeof reviewedChanges>,
) {
  const target =
    preferred === "local"
      ? ""
      : preferred === "api"
        ? apiModel.trim()
        : qwenInput;
  if (
    preferred !== "local" &&
    (!p.metered_allowed ||
      !target ||
      !model.safeParse(target).success ||
      !(preferred === "api" ? p.api_ready : p.qwen_ready))
  )
    throw new ReadError("voice_route_disabled", 409);
  const next = await call(path, prefs, signal, "PUT", {
    revision: p.revision,
    config_revision: p.config_revision,
    preferred,
    ...(choices ? { choices } : {}),
    model: target,
    confirm: true,
    accept_metered: preferred !== "local",
    request_id: key(),
  });
  if (
    next.revision === p.revision ||
    next.config_revision !== p.config_revision ||
    next.effective !== preferred ||
    next.preferred !== preferred ||
    next.model !== target
  )
    throw new ReadError("stale", 409);
  window.dispatchEvent(new Event(inputChange));
  try {
    const bus = new BroadcastChannel("shizhi.voice.permission.v1");
    bus.postMessage("invalidate");
    bus.close();
  } catch {
    /* The API also checks the current selection at dispatch and on return. */
  }
  return next;
}

export function sameInput(a: VoiceInput, b: VoiceInput) {
  return (
    a.revision === b.revision &&
    a.config_revision === b.config_revision &&
    a.effective === b.effective &&
    a.api_target === b.api_target &&
    a.verified === b.verified &&
    a.metered_allowed === b.metered_allowed &&
    a.model === b.model
  );
}

export async function transcribeInput(
  p: VoiceInput,
  g: VoiceGrant,
  wav: File,
  signal: AbortSignal,
) {
  if (
    !g.enabled ||
    !p.verified ||
    !p.metered_allowed ||
    p.effective === "local"
  )
    throw new ReadError("voice_off", 403);
  if (wav.type !== "audio/wav" || wav.size > 640044 || wav.size < 3244)
    throw new ReadError("voice_format", 422);
  const data = new Uint8Array(await wav.arrayBuffer());
  try {
    signal.throwIfAborted();
    if (!sameInput(p, await readInput(signal)))
      throw new ReadError("stale", 409);
    const parts = [];
    for (let i = 0; i < data.length; i += 8192)
      parts.push(String.fromCharCode(...data.subarray(i, i + 8192)));
    const value = await call(
      "desk/reading/voice/input",
      dictated,
      signal,
      "POST",
      {
        request_id: key(),
        confirm: true,
        accept_metered: true,
        revision: g.revision,
        selection: p.revision,
        config_revision: p.config_revision,
        engine: p.effective,
        model: p.model,
        wav: btoa(parts.join("")),
      },
    );
    if (
      value.revision !== g.revision ||
      value.selection !== p.revision ||
      value.config_revision !== p.config_revision ||
      (value.fallback
        ? value.engine !== "local" || !!value.model
        : value.engine !== p.effective || value.model !== p.model) ||
      !sameInput(p, await readInput(signal))
    )
      throw new ReadError("stale", 409);
    return value;
  } finally {
    data.fill(0);
  }
}

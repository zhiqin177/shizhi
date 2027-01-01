import { readSpeed } from "./readout-speed";
import { z } from "zod";
import { call, ReadError } from "./client";
import { voiceMessage } from "./voice";

const id = z.string().regex(/^[a-f0-9]{32}$/);
const kind = z.enum(["transcribe", "speak"]);
const permission = z.strictObject({
  schema_version: z.literal("voice.qwen.v1"),
  model: z.literal("qwen-audio-3.1-realtime-plus"),
  enabled: z.boolean(),
  has_key: z.boolean(),
  metered: z.boolean(),
  revision: id,
});
// These are old account identifiers, not protocol restrictions. A changed
// address must be reconciled against the user's verified voice preference.
const originalTarget: Readonly<Record<string, string>> = {
  bailian: "https://dashscope.aliyuncs.com/compatible-mode/v1",
  aihubmix: "https://aihubmix.com/v1",
  ark: "https://ark.cn-beijing.volces.com/api/v3",
};
const selectedOutput = z
  .strictObject({
    schema_version: z.literal("voice.output.v1"),
    service: z.union([
      z.enum(["local", "aihubmix", "bailian", "ark", "custom"]),
      z.string().regex(/^s_[a-f0-9]{32}$/),
    ]),
    model: z.string().regex(/^[A-Za-z0-9][A-Za-z0-9.:/@_+-]{0,127}$/),
    target: z.string().max(384),
    legacy: z.boolean(),
    revision: id,
  })
  .refine((route) => {
    if (route.service === "local")
      return route.model === "local" && !route.target;
    if (!route.target)
      return (
        route.service === "bailian" &&
        route.model === "qwen-audio-3.1-realtime-plus"
      );
    if (route.legacy || route.model === "local") return false;
    try {
      const url = new URL(route.target);
      return (
        url.protocol === "https:" &&
        !url.username &&
        !url.password &&
        !url.search &&
        !url.hash
      );
    } catch {
      return false;
    }
  });
export type VoiceOutput = z.infer<typeof selectedOutput>;
export async function readOutput(signal: AbortSignal) {
  const route = await call(
    "desk/settings/voice/output",
    selectedOutput,
    signal,
  );
  const original = originalTarget[route.service];
  if (!original || !route.target || route.target === original) return route;
  const { readHub, taskFor, validCustomUrl } = await import("./model-hub");
  if (signal.aborted) signal.throwIfAborted();
  if (!validCustomUrl(route.target)) throw new ReadError("stale", 409);
  const hub = await readHub(signal).catch((error: unknown) => {
    // An uncorroborated replacement cannot be used as an approved destination.
    if (error instanceof ReadError && error.code === "offline")
      throw new ReadError("stale", 409);
    throw error;
  });
  const choice = taskFor(hub, "voice_output");
  if (
    choice.fallback ||
    choice.service !== route.service ||
    choice.model !== route.model ||
    hub.services.find((item) => item.id === route.service)?.base_url !==
      route.target
  )
    throw new ReadError("stale", 409);
  return route;
}
export const sameOutput = (a: VoiceOutput, b: VoiceOutput) =>
  a.revision === b.revision &&
  a.service === b.service &&
  a.model === b.model &&
  a.target === b.target &&
  a.legacy === b.legacy;
export function outputLabel(route: VoiceOutput) {
  if (route.target && route.target !== originalTarget[route.service])
    return route.target;
  const labels: Record<string, string> = {
    local: "本机",
    aihubmix: "AIHubMix",
    ark: "火山引擎方舟",
    bailian: "阿里云百炼 · 北京",
    custom: route.target,
  };
  return labels[route.service] ?? route.target;
}
const offer = z.strictObject({
  id,
  kind,
  revision: id,
  milliseconds: z.number().int().min(0).max(20000),
  text: z.string().max(720),
});
const output = z.strictObject({
  id,
  kind,
  transcript: z.string().max(2048),
  audio: z.string().max(6_400_000),
});
const setting = "desk/settings/voice/qwen";
const turns = "desk/reading/voice/qwen/";
export type Qwen = z.infer<typeof permission>;
export type Offer = z.infer<typeof offer>;
export const readQwen = (signal: AbortSignal) =>
  call(setting, permission, signal);

export function saveQwen(
  grant: Qwen,
  enabled: boolean,
  key: string,
  clear: boolean,
  signal: AbortSignal,
) {
  return call(setting, permission, signal, "PUT", {
    revision: grant.revision,
    enabled,
    key,
    clear,
    confirm: true,
  });
}

export function qwenSetupHint(
  grant: Pick<Qwen, "enabled" | "has_key" | "metered">,
  needsMicrophone: boolean,
) {
  const messages: string[] = [];
  if (!grant.has_key || !grant.enabled) {
    const where = "设置 → 模型与服务 → API 配置";
    messages.push(
      grant.has_key
        ? "密钥已保存。请在「" + where + " → 管理原千问语音」启用此接口并保存。"
        : "请在「" +
            where +
            " → 添加接口」填写百炼北京地域的兼容地址和密钥，再在「模型配置」中选用千问语音模型。",
    );
  }
  const permissions = [
    !grant.metered && "按量调用",
    needsMicrophone && "麦克风",
  ].filter(Boolean);
  if (permissions.length)
    messages.push(
      "请在「设置 → 权限管理」中允许" + permissions.join("和") + "。",
    );
  return messages.join("");
}

export function qwenMessage(error: unknown, route?: VoiceOutput) {
  if (error instanceof ReadError) {
    if (route && !route.legacy) {
      if (error.status === 503)
        return "未收到可用音频，请核对语音朗读模型或改用本机朗读。";
      if (error.status === 422) return "请核对朗读内容，疑似凭据不能发送。";
      if (error.status === 403)
        return "请核对朗读服务与按量调用权限，并使用正式电脑端。";
    }
    if (error.status === 503)
      return "本次未取得可核对的结果，请检查千问北京地域密钥、网络和语音服务。可改用本机语音。";
    if (error.status === 422)
      return "请核对千问配置、录音或朗读内容。疑似凭据不能发送。";
    if (error.status === 403)
      return "请核对语音输入、千问和按量调用权限，并使用正式电脑端。";
    if (error.status === 409) return "本次确认已失效，请重新核对。";
  }
  return voiceMessage(error);
}

export function passages(text: string) {
  const list: string[] = [];
  let part = "";
  for (const char of text) {
    part += char;
    if (
      part.length >= 350 ||
      (part.length > 200 && /[。！？!?\n]/u.test(char))
    ) {
      if (part.trim()) list.push(part.trim());
      part = "";
    }
  }
  if (part.trim()) list.push(part.trim());
  return list;
}

export async function previewQwen(
  grant: Qwen | VoiceOutput,
  signal: AbortSignal,
  source: { text: string } | { wav: Uint8Array; microphone: string },
) {
  signal.throwIfAborted();
  const route = grant.schema_version === "voice.output.v1" ? grant : undefined;
  if (route && (!("text" in source) || route.service === "local"))
    throw new ReadError("voice_off", 403);
  const data =
    "text" in source
      ? { kind: "speak", text: source.text }
      : {
          kind: "transcribe",
          microphone: source.microphone,
          wav: base64(source.wav),
        };
  const reply = await call(turns + "preview", offer, signal, "POST", {
    revision: grant.revision,
    ...(route && { output: route }),
    ...data,
  });
  if (
    reply.kind !== data.kind ||
    reply.revision !== grant.revision ||
    reply.text !== ("text" in source ? source.text : "") ||
    reply.milliseconds !==
      ("wav" in source ? Math.floor((source.wav.byteLength - 44) / 32) : 0)
  ) {
    cancelQwen(reply);
    throw new ReadError("stale", 409);
  }
  return reply;
}
function base64(bytes: Uint8Array) {
  if (bytes.length > 640044 || bytes.length < 46)
    throw new ReadError("voice_format", 422);
  let raw = "";
  for (let i = 0; i < bytes.length; i += 8192)
    raw += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(raw);
}
export function cancelQwen(ticket: Offer) {
  void call(
    turns + "cancel",
    z.strictObject({ cancelled: z.literal(true) }),
    undefined,
    "POST",
    { id: ticket.id },
  ).catch(() => {});
}
export async function confirmQwen(ticket: Offer, signal: AbortSignal) {
  const reply = await call(turns + "confirm", output, signal, "POST", {
    id: ticket.id,
    confirm: true,
    accept_metered: true,
  });
  if (
    reply.id !== ticket.id ||
    reply.kind !== ticket.kind ||
    (ticket.kind === "speak"
      ? !!reply.transcript || !reply.audio
      : !reply.transcript.trim() || !!reply.audio)
  )
    throw new ReadError("stale", 409);
  return reply;
}

export async function playPcm(
  bytes: Uint8Array,
  rate: number,
  signal: AbortSignal,
) {
  signal.throwIfAborted();
  if (!bytes.length || bytes.length % 2)
    throw new ReadError("voice_format", 422);
  const ctx = new AudioContext();
  const node = ctx.createBufferSource();
  const buffer = ctx.createBuffer(1, bytes.length / 2, rate);
  const raw = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
  const channel = buffer.getChannelData(0);
  for (let i = 0; i < channel.length; i++)
    channel[i] = raw.getInt16(i * 2, true) / 32768;
  node.buffer = buffer;
  if (node.playbackRate) node.playbackRate.value = readSpeed();
  node.connect(ctx.destination);
  let finish: () => void = () => {};
  const done = new Promise<void>((resolve) => {
    finish = resolve;
  });
  node.onended = finish;
  const stop = () => {
    node.disconnect();
    finish();
  };
  signal.addEventListener("abort", stop, { once: true });
  try {
    node.start();
    await Promise.race([ctx.resume(), done]);
    await done;
  } finally {
    signal.removeEventListener("abort", stop);
    node.disconnect();
    void ctx.close().catch(() => {});
  }
}

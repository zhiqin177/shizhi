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

export function qwenMessage(error: unknown) {
  if (error instanceof ReadError) {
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
  grant: Qwen,
  signal: AbortSignal,
  source: { text: string } | { wav: Uint8Array; microphone: string },
) {
  signal.throwIfAborted();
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

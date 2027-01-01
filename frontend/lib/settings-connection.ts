import { z } from "zod";
import { call, ReadError } from "./client";
import { read, settings, write, type Settings } from "./operations";
import { readQwen, saveQwen, type Qwen } from "./qwen-voice";

export type Tab = "api" | "qwen";
export type Setup = { cfg: Settings; qwen: Qwen };
export type ApiDraft = {
  base_url: string;
  model: string;
  key: string;
  enabled: boolean;
};
export type VoiceDraft = Pick<ApiDraft, "key" | "enabled">;
export const validModel = /^[a-zA-Z0-9][a-zA-Z0-9.:/@_+-]{0,127}$/;
const result = z.strictObject({
  schema_version: z.literal("api.check.v1"),
  revision: z.string().regex(/^[a-f0-9]{32}$/),
  kind: z.enum(["models", "text", "qwen"]),
  models: z.array(z.string().regex(validModel)).max(4096),
  elapsed_ms: z.number().int().nonnegative(),
});

export async function readSetup(signal: AbortSignal) {
  const [cfg, qwen] = await Promise.all([
    read("settings", settings, signal),
    readQwen(signal),
  ]);
  if (cfg.revision !== qwen.revision || cfg.metered_allowed !== qwen.metered)
    throw new ReadError("stale", 409);
  return { cfg, qwen };
}

export function endpoint(value: string) {
  return value
    .trim()
    .replace(/\/+$/, "")
    .replace(/\/chat\/completions$/, "");
}
export function shortModel(model: string) {
  return model === "xiaomi-mimo-v2.6-flash-free" ? "MiMo 2.6 Flash" : model;
}

function apiPayload(cfg: Settings, draft: ApiDraft, listing = false) {
  const base_url = endpoint(draft.base_url);
  const model = listing ? "models" : draft.model.trim();
  if (!base_url || !validModel.test(model))
    throw new ReadError("invalid_input", 422);
  if (!draft.key && (!cfg.has_key || base_url !== cfg.base_url))
    throw new ReadError("key_required", 422);
  return {
    base_url,
    model,
    revision: cfg.revision,
    enabled: draft.enabled,
    ...(draft.key ? { api_key: draft.key } : {}),
  };
}

// A check never persists a draft or passes the other tab's credentials.
// Each button click authorizes only that request, never a background retry.
export async function probe(
  setup: Setup,
  request:
    | { kind: "models" | "text"; draft: ApiDraft }
    | { kind: "qwen"; draft: VoiceDraft },
  signal: AbortSignal,
) {
  const { kind, draft } = request;
  const { cfg, qwen } = setup;
  const paid = kind !== "models";
  if (paid && !cfg.metered_allowed)
    throw new ReadError("probe_confirmation", 403);
  if (!draft.key && !(kind === "qwen" ? qwen.enabled : cfg.enabled))
    throw new ReadError(
      kind === "qwen" ? "voice_key_required" : "key_required",
      422,
    );
  const config =
    request.kind === "qwen"
      ? {
          revision: qwen.revision,
          key: draft.key,
          enabled: draft.enabled,
          confirm: true,
        }
      : apiPayload(cfg, request.draft, kind === "models");
  const reply = await call("desk/settings/api/check", result, signal, "POST", {
    kind,
    confirm: true,
    request_id: crypto.randomUUID().replaceAll("-", ""),
    accept_metered: paid,
    setup: config,
  });
  if (
    reply.revision !== cfg.revision ||
    reply.kind !== kind ||
    (kind === "models") !== reply.models.length > 0 ||
    new Set(reply.models).size !== reply.models.length
  )
    throw new ReadError("stale", 409);
  return reply;
}

export async function storeApi(cfg: Settings, draft: ApiDraft, clear: boolean) {
  const reply = clear
    ? await write("settings/api", settings, "DELETE", {
        revision: cfg.revision,
        confirm: true,
      })
    : await write("settings/api", settings, "PUT", apiPayload(cfg, draft));
  if (
    reply.revision === cfg.revision ||
    reply.metered_allowed !== cfg.metered_allowed ||
    (clear
      ? reply.enabled || reply.has_key || !!reply.model || !!reply.base_url
      : !reply.has_key ||
        reply.enabled !== draft.enabled ||
        reply.model !== draft.model.trim() ||
        reply.base_url !==
          new URL(endpoint(draft.base_url)).toString().replace(/\/$/, ""))
  )
    throw new ReadError("stale", 409);
  return reply.revision;
}

export async function storeVoice(
  qwen: Qwen,
  draft: VoiceDraft,
  clear: boolean,
  signal: AbortSignal,
) {
  const saved = await saveQwen(
    qwen,
    !clear && draft.enabled,
    clear ? "" : draft.key,
    clear,
    signal,
  );
  if (
    saved.revision === qwen.revision ||
    saved.enabled !== (!clear && draft.enabled) ||
    saved.has_key !== !clear ||
    saved.metered !== qwen.metered ||
    saved.model !== qwen.model
  )
    throw new ReadError("stale", 409);
  return saved.revision;
}

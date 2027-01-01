import { z } from "zod";
import { call, ReadError } from "./client";
import {
  readHub,
  service,
  serviceFor,
  serviceName,
  taskFor,
} from "./model-hub";
import { validModel } from "./settings-connection";

const root = "desk/reading/pins/vision/";
const limit = 2 * 1024 * 1024;
const revision = z.string().regex(/^[a-f0-9]{32}$/);
const digest = z.string().regex(/^[a-f0-9]{64}$/);
const targetSchema = z.strictObject({
  config_revision: revision,
  service,
  model: z.string().regex(validModel),
  base_url: z.string().min(1).max(384),
});
const binding = targetSchema.extend({
  revision,
  sha256: digest,
  width: z.int().min(1).max(4096),
  height: z.int().min(1).max(4096),
});
const preview = binding.extend({
  schema_version: z.literal("reading.vision.preview.v1"),
  ticket: digest,
  metered: z.literal(true),
});
const response = binding.extend({
  schema_version: z.literal("reading.vision.v1"),
  text: z.string().trim().min(1).max(2048),
});
export type VisionTarget = z.infer<typeof targetSchema> & { name: string };
export type VisionOffer = z.infer<typeof preview> & { content: string };

function check(ok: boolean) {
  if (!ok) throw new ReadError("stale", 409);
}

export async function visionTarget(
  signal: AbortSignal,
): Promise<VisionTarget | null> {
  const hub = await readHub(signal);
  const row = taskFor(hub, "vision");
  check(!signal.aborted);
  if (!hub.metered_allowed || row.fallback || row.service === "local")
    return null;
  const record = serviceFor(hub, row.service);
  return {
    ...targetSchema.parse({
      config_revision: hub.config_revision,
      service: row.service,
      model: row.model,
      base_url: record.base_url,
    }),
    name: serviceName(hub, row.service),
  };
}

function invalid(): never {
  throw new ReadError("invalid_png", 422);
}

// Decode a single local PNG only. Rasterizing against white removes transparent
// payloads. Forward only the visible PNG in the preview, without names or metadata.
async function picture(file: File, signal: AbortSignal) {
  if (file.size > limit || file.size < 33 || file.type !== "image/png")
    invalid();
  const header = new DataView(await file.slice(0, 33).arrayBuffer());
  const width = header.getUint32(16),
    height = header.getUint32(20);
  if (
    header.getUint32(0) !== 0x89504e47 ||
    header.getUint32(4) !== 0x0d0a1a0a ||
    header.getUint32(8) !== 13 ||
    header.getUint32(12) !== 0x49484452 ||
    !width ||
    !height ||
    width > 4096 ||
    height > 4096 ||
    width * height > 4_000_000
  )
    invalid();
  check(!signal.aborted);
  const image = await createImageBitmap(file);
  const canvas = document.createElement("canvas");
  try {
    check(!signal.aborted);
    if (image.width !== width || image.height !== height) invalid();
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d", { alpha: false });
    if (!ctx) invalid();
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(image, 0, 0);
  } finally {
    image.close();
  }
  const raw = atob(canvas.toDataURL("image/png").split(",")[1]);
  const chunks = [raw.slice(0, 8)];
  for (let i = 8; i < raw.length;) {
    const size =
      raw.charCodeAt(i) * 2 ** 24 +
      raw.charCodeAt(i + 1) * 2 ** 16 +
      raw.charCodeAt(i + 2) * 256 +
      raw.charCodeAt(i + 3);
    const end = i + 12 + size;
    if (!Number.isSafeInteger(end) || end > raw.length) invalid();
    if (["IHDR", "IDAT", "IEND"].includes(raw.slice(i + 4, i + 8)))
      chunks.push(raw.slice(i, end));
    i = end;
  }
  const png = chunks.join("");
  if (png.length > limit) invalid();
  const bytes = Uint8Array.from(png, (c) => c.charCodeAt(0));
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  const sha256 = Array.from(hash, (c) => c.toString(16).padStart(2, "0")).join(
    "",
  );
  return { content: btoa(png), width, height, sha256 };
}

function draft(target: VisionTarget, content: string) {
  const { config_revision, service, model } = target;
  return { config_revision, service, model, mime: "image/png", content };
}
function matches(
  target: VisionTarget,
  png: Pick<VisionOffer, "width" | "height" | "sha256">,
  row: z.infer<typeof binding>,
) {
  return (
    row.config_revision === target.config_revision &&
    row.service === target.service &&
    row.model === target.model &&
    row.base_url === target.base_url &&
    row.width === png.width &&
    row.height === png.height &&
    row.sha256 === png.sha256
  );
}
export async function previewPublic(
  target: VisionTarget,
  file: File,
  signal: AbortSignal,
): Promise<VisionOffer> {
  const png = await picture(file, signal);
  check(!signal.aborted);
  const plan = await call(
    root + "preview",
    preview,
    signal,
    "POST",
    draft(target, png.content),
  );
  check(!signal.aborted && matches(target, png, plan));
  return { ...plan, content: png.content };
}

// Only the dedicated per-picture button can reach this method. Never retry.
export async function confirmPublic(
  target: VisionTarget,
  offer: VisionOffer,
  signal: AbortSignal,
) {
  check(
    !signal.aborted && matches(target, offer, offer) && offer.metered === true,
  );
  const { content, ticket, revision, sha256 } = offer;
  const result = await call(root + "confirm", response, signal, "POST", {
    ...draft(target, content),
    ticket,
    revision,
    sha256,
    confirm: true,
    public_only: true,
    accept_metered: true,
  });
  check(
    !signal.aborted &&
      matches(target, offer, result) &&
      result.revision === revision,
  );
  return result.text;
}

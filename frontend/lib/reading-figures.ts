import { z } from "zod";
import { ReadError } from "./client";
import { get, post, id, revision } from "./reader-data";
import type { Dialogue } from "@/components/companion-rail/contracts";

type Pin = Dialogue["pin"];
type Card = Pin["figures"][number];
const index = z.int().nonnegative();
const position = z.object({
  id,
  version: revision,
  edition_id: id,
  start: index,
  end: revision,
});
const tag = z.object({ id, version: revision });
const shape = {
  sha256: z.string().regex(/^[a-f0-9]{64}$/),
  width: revision.max(4096),
  height: revision.max(4096),
  rect: z.tuple([index, index, revision, revision]),
  caption_range: z.tuple([index, revision]).nullable(),
};
const picture = tag.extend({
  ...shape,
  schema_version: z.literal("reading.figure.v1"),
  association: z.literal("user_confirmed"),
  pin: tag.extend({
    reference: position,
    current_version: revision,
    figures: z.array(tag),
    span: z.object({ start: index, end: revision, quote: z.string().min(1) }),
  }),
  caption: z.string().nullable(),
  mime: z.literal("image/png"),
  content: z
    .string()
    .max(2796204)
    .startsWith("iVBORw0KGgo")
    .regex(/^[a-zA-Z0-9+/]+={0,2}$/),
});
export type Picture = z.infer<typeof picture>;
const answer = z.object({
  ...shape,
  schema_version: z.literal("reading.figure.text.v1"),
  pin_id: id,
  pin_version: revision,
  figure_id: id,
  version: revision,
  reference: position,
  current_version: revision,
  status: z.enum(["empty", "recognized", "unavailable"]),
  message: z.string().min(1).max(200),
  result: z
    .object({
      engine: z.literal("Apple Vision"),
      revision: z.literal(3),
      width: revision,
      height: revision,
      boxes: z.array(z.object({ text: z.string().min(1).max(2048) })).max(256),
    })
    .nullable(),
});
function check(ok: boolean): asserts ok {
  if (!ok) throw new ReadError("stale");
}
function route(pin: Pin, card: Card) {
  check(
    pin.figures.some((c) => c.id === card.id && c.version === card.version),
  );
  return "reading/pins/" + id.parse(pin.id) + "/figures/" + id.parse(card.id);
}
function matches(p: Pin, ref: Pin["reference"], ver: number) {
  const r = p.reference;
  return (
    r.id === ref.id &&
    r.version === ref.version &&
    r.edition_id === ref.edition_id &&
    r.start === ref.start &&
    r.end === ref.end &&
    p.current_version === ver
  );
}

export async function readPicture(pin: Pin, card: Card, signal: AbortSignal) {
  const p = await get(
    route(pin, card) +
      "?pin_version=" +
      revision.parse(pin.version) +
      "&version=" +
      revision.parse(card.version),
    picture,
    signal,
  );
  const [x, y, r, b] = p.rect;
  check(
    !signal.aborted &&
      p.id === card.id &&
      p.version === card.version &&
      p.pin.id === pin.id &&
      p.pin.version === pin.version &&
      matches(pin, p.pin.reference, p.pin.current_version) &&
      p.pin.span.start === pin.span.start &&
      p.pin.span.end === pin.span.end &&
      p.pin.span.quote === pin.span.quote &&
      p.pin.figures.some(
        (f) => f.id === card.id && f.version === card.version,
      ) &&
      x < r &&
      y < b &&
      r <= p.width &&
      b <= p.height &&
      p.width * p.height <= 4000000,
  );
  const bytes = Uint8Array.from(atob(p.content), (c) => c.charCodeAt(0));
  const sha = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  check(
    !signal.aborted &&
      p.sha256 ===
        Array.from(sha, (c) => c.toString(16).padStart(2, "0")).join(""),
  );
  return p;
}

export async function readLettering(
  pin: Pin,
  card: Card,
  image: Picture,
  signal: AbortSignal,
) {
  check(
    image.id === card.id &&
      image.version === card.version &&
      image.pin.id === pin.id &&
      image.pin.version === pin.version &&
      matches(pin, image.pin.reference, image.pin.current_version) &&
      !signal.aborted,
  );
  const r = await post(
    route(pin, card) + "/text",
    answer,
    { pin_version: pin.version, version: card.version, confirm: true },
    signal,
  );
  check(
    !signal.aborted &&
      r.pin_id === pin.id &&
      r.pin_version === pin.version &&
      r.figure_id === card.id &&
      r.version === card.version &&
      matches(pin, r.reference, r.current_version) &&
      r.sha256 === image.sha256 &&
      JSON.stringify(r.rect) === JSON.stringify(image.rect) &&
      JSON.stringify(r.caption_range) === JSON.stringify(image.caption_range) &&
      r.width === image.width &&
      r.height === image.height &&
      (r.result
        ? r.result.width === r.width &&
          r.result.height === r.height &&
          r.status === (r.result.boxes.length ? "recognized" : "empty")
        : r.status === "unavailable"),
  );
  return {
    message: r.message,
    text: r.result?.boxes.map((b) => b.text).join("\n"),
  };
}

import { z } from "zod";

const id = z.string().regex(/^[a-f0-9]{32}$/);
const index = z.int().nonnegative();
const version = z.int().positive();
const text = z.string();
const flag = z.boolean();
const scope = z.enum([
  "selection",
  "paragraph",
  "article",
  "source",
  "follow_up",
]);
const quote = z.string().min(1).max(640);
const card = z.object({ id, version, created_at: index });

/** The host passes only a server-confirmed pin. Never derive an ID from DOM text. */
export const pinSchema = z.object({
  id,
  version,
  label: text.trim().min(1).max(320),
  scope: scope.exclude(["follow_up"]),
});
export type CompanionPin = z.infer<typeof pinSchema>;

export function validQuestion(value: string) {
  return (
    !!value.trim() &&
    value.length <= 280 &&
    [...value].length <= 140 &&
    !/[\p{Cc}\p{Cs}\uFFFD]/u.test(value)
  );
}

const span = z
  .object({
    start: index,
    end: version,
    utf16_start: index,
    utf16_end: version,
    quote,
    before: text,
    after: text,
  })
  .refine(
    (s) =>
      s.quote.trim() &&
      s.end - s.start === [...s.quote].length &&
      s.end - s.start <= 320 &&
      s.utf16_end - s.utf16_start === s.quote.length &&
      s.utf16_start >= s.start,
  );
const position = { id, version, edition_id: id, start: index, end: version };
const pin = card
  .extend({
    schema_version: z.literal("reading.v1"),
    current_version: version,
    reference: z.object(position),
    kind: z.enum(["original", "manual"]),
    span,
    figures: z.array(card),
  })
  .refine(
    (p) =>
      p.reference.start <= p.span.start &&
      p.span.end <= p.reference.end &&
      p.reference.end - p.reference.start <= 320,
  );
const source = z.object({
  source: text,
  locator: text,
  observed_at: index,
  size: index,
  relation: z.literal("supports"),
});
const turn = z
  .object({
    id,
    number: version,
    scope,
    question: text.refine(validQuestion),
    status: z.enum(["selected", "excerpt", "source", "clarify", "no_evidence"]),
    message: text.min(1),
    citation: span.nullable(),
    sources: z.array(source),
    origin_kind: z.enum(["original", "manual"]),
    created_at: index,
  })
  .refine(
    (t) =>
      ["no_evidence", "clarify"].includes(t.status) === !t.citation &&
      (!t.sources.length ||
        (t.status === "source" && t.origin_kind === "original")),
  );
const dialogue = card
  .extend({
    schema_version: z.literal("companion.v1"),
    processing: z.literal("local"),
    updated_at: index,
    turn_count: index,
    has_draft: flag,
    draft: text,
    scope,
    pin,
    turns: z.array(turn).max(50),
    more: flag,
  })
  .refine(
    (d) =>
      d.has_draft === Boolean(d.draft.trim()) &&
      (!d.has_draft || validQuestion(d.draft)) &&
      new Set(d.turns.map((t) => t.id)).size === d.turns.length &&
      d.turns.every(
        (t, i) =>
          t.origin_kind === d.pin.kind &&
          t.number <= d.turn_count &&
          (!i || t.number === d.turns[i - 1].number + 1),
      ),
  );

export const currentSchema = z
  .object({
    schema_version: z.literal("reading.space.v1"),
    version,
    dialogue: dialogue.nullable(),
    title: text,
    sources: z.array(source),
  })
  .refine((c) => c.dialogue?.pin.kind === "original" || !c.sources.length);
export const topicsSchema = z
  .object({
    schema_version: z.literal("reading.session.topics.v1"),
    version,
    more: flag,
    items: z
      .array(
        z.object({
          id,
          version,
          title: text,
          current: flag,
          available: flag,
          first_question: text,
          latest_question: text,
          has_draft: flag,
        }),
      )
      .max(12),
  })
  .refine(
    (r) =>
      r.items.filter((i) => i.current).length <= 1 &&
      new Set(r.items.map((i) => i.id)).size === r.items.length,
  );
export const citeSchema = z
  .object({
    ...position,
    project_id: z.null(),
    title: text,
    quote,
  })
  .refine(
    (c) =>
      c.end - c.start === [...c.quote].length &&
      c.end - c.start <= 320 &&
      c.quote.trim(),
  );
export const lookupSchema = z
  .object({
    schema_version: z.literal("library.ask.v1"),
    status: z.enum(["evidence", "partial", "conflict", "empty", "clarify"]),
    message: text.min(1),
    queries: z.array(text).min(1).max(5),
    items: z.array(citeSchema).max(6),
    truncated: flag,
  })
  .refine((r) =>
    ["empty", "clarify"].includes(r.status)
      ? !r.items.length
      : !!r.items.length,
  );
export const referenceSchema = citeSchema.safeExtend({ body: text });

export type Current = z.infer<typeof currentSchema>;
export type Dialogue = NonNullable<Current["dialogue"]>;
export type Turn = z.infer<typeof turn>;
export type Topics = z.infer<typeof topicsSchema>;
export type Topic = Topics["items"][number];
export type Lookup = z.infer<typeof lookupSchema>;
export type Cite = z.infer<typeof citeSchema>;
export type Target =
  | { kind: "pin"; pin: CompanionPin }
  | {
      kind: "dialogue";
      id: string;
      version: number;
      pinId: string;
      label: string;
      count: number;
      scope: Turn["scope"];
    }
  | { kind: "library" };

// The action "ask about this excerpt" must override a previous library
// lookup or conversation. A pending draft never silently changes source.
export function pinAction(
  requested: number | undefined,
  handled: number,
  pin: CompanionPin | null,
  draftTarget?: Target,
) {
  if (!pin || !requested || requested <= handled) return "keep";
  if (!draftTarget) return "select";
  if (
    draftTarget.kind === "pin" &&
    draftTarget.pin.id === pin.id &&
    draftTarget.pin.version === pin.version
  )
    return "select";
  return "review";
}

export type CompanionLocation = {
  entryId: string;
  version: number;
  editionId: string;
  title: string;
  start: number;
  end: number;
  quote: string;
  origin: "manual" | "original";
  utf16Start?: number;
  utf16End?: number;
};

/** Map exact code-point offsets to JS offsets without searching for a duplicate quote. */
export function exactRange(body: string, location: CompanionLocation) {
  const { start, end, quote, utf16Start, utf16End } = location;
  if (
    !Number.isSafeInteger(start) ||
    start < 0 ||
    !Number.isSafeInteger(end) ||
    end <= start ||
    end - start > 320 ||
    [...quote].length !== end - start
  )
    return null;
  let offset = 0,
    n = 0;
  for (const point of body) {
    if (n === start) break;
    offset += point.length;
    n++;
  }
  const stop = offset + quote.length;
  if (
    n !== start ||
    body.slice(offset, stop) !== quote ||
    (utf16Start !== undefined && utf16Start !== offset) ||
    (utf16End !== undefined && utf16End !== stop)
  )
    return null;
  return { start: offset, end: stop };
}

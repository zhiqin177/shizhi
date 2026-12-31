import { z } from "zod";
import { call, ReadError } from "./client";

export const text = z.string();
export const id = text.regex(/^[a-f0-9]{32}$/);
export const revision = z.number().int().positive();
const whole = z.number().int().nonnegative();
const key = text.regex(/^(entry|article):[a-f0-9]{32}$/);
const token = text.regex(/^[a-zA-Z0-9_.:-]{1,200}$/);
const day = z.iso.date();
export const tabNames = {
  all: "全部",
  news: "AI 动态",
  tech: "技术深读",
  product: "产品方法",
  research: "研究问答",
};
export type Section = keyof typeof tabNames;
export type Scope = {
  section: Section;
  q: string;
  day?: string;
  project_id?: string;
  favorites_only?: boolean;
  daily_only?: boolean;
};

// "All" in Today means all news categories. The library has a separate,
// unrestricted "all" scope. Carry a search and date across tab changes.
export function todayScope({ section, q, day }: Scope): Scope {
  const range = day ? { section, q, day } : { section, q };
  return section === "research" ? range : { ...range, daily_only: true };
}

export function matchesSection(
  scope: Scope,
  item: Pick<Story, "section" | "key">,
) {
  if (scope.section !== "all" && item.section !== scope.section) return false;
  if (scope.daily_only)
    return item.key.startsWith("article:") && item.section !== "research";
  return scope.section !== "research" || item.key.startsWith("entry:");
}
export const link = z.object({ key, title: text, version: revision });
export type LinkItem = z.infer<typeof link>;
const timeInfo = z.object({
  basis: z.enum(["original", "daily", "record", "confirmed", "unknown"]),
  precision: z.enum(["day", "minute", "unknown"]),
  datetime: text.nullable(),
  label: text,
});
const report = z.object({
  id,
  version: revision,
  title: text,
  position: revision,
  sectioned: z.boolean().optional(),
});
export type DailyReport = z.infer<typeof report>;
const dailyOriginal = z
  .object({
    state: z.enum(["available", "missing", "ambiguous"]),
    text,
    url: text,
    report: report.nullable(),
  })
  .refine((r) =>
    r.state === "available" ? !!r.report && !!r.text.trim() : r.text === "",
  );
const row = link
  .extend({
    id,
    section: z.enum(["all", "news", "tech", "product", "research"]),
    summary: text,
    summary_kind: z.enum(["ai", "excerpt", "missing"]),
    time_info: timeInfo,
    day,
    day_end: z.boolean(),
    today_end: z.boolean(),
    source: text,
    risk: text,
    missing: text,
    topic: text,
    tags: z.array(text),
    favorite: z.boolean(),
    project_ids: z.array(id).optional(),
    corrected: z.boolean(),
    daily_original: dailyOriginal.nullish(),
  })
  .refine(
    (r) =>
      r.key.split(":")[1] === r.id &&
      (!r.daily_original || r.key.startsWith("article:")),
  );
export type Story = z.infer<typeof row>;
const windowSchema = z.object({
  schema_version: z.literal("reading.feed.v1"),
  snapshot: token,
  today: day,
});
export const feed = windowSchema.extend({
  items: z.array(row).max(50),
  next_cursor: token.nullable(),
});
export const dates = windowSchema.extend({
  days: z.array(z.object({ day, count: whole })).max(50),
  next_before: day.nullable(),
});
export const projects = z.object({
  schema_version: z.literal("reading.projects.v1"),
  projects: z.array(z.object({ id, name: text, following: z.boolean() })),
});
const details = windowSchema.extend({
  item: row,
  original_title: text,
  daily_edition_id: id.nullish(),
  body: text,
  body_kind: z.enum([
    "original",
    "manual",
    "excerpt",
    "missing",
    "review",
    "unknown",
  ]),
  url: text,
  article_evidence: z
    .object({
      id,
      version: revision,
      saved_version: whole,
      project_id: id.nullable(),
      archived: z.boolean(),
      origin_ids: z.array(id),
      source: text,
      kind: text,
    })
    .nullish(),
  previous: link.nullable(),
  next: link.nullable(),
  return_key: key,
  entry_evidence: z
    .object({
      id,
      version: revision,
      body: z.object({ edition_id: id.nullable(), kind: text }),
      sources: z.array(
        z.object({ source: text, locator: text, relation: text }),
      ),
    })
    .nullable(),
});
export type Detail = z.infer<typeof details>;
export type Target = {
  link: LinkItem;
  scope: Scope;
  anchor: string;
  snapshot?: string;
  highlight?: { start: number; end: number; quote: string };
  originalEdition?: string;
};
export async function loadDetail(t: Target, s: AbortSignal) {
  const body = {
    ...t.scope,
    key: t.link.key,
    version: t.link.version,
    snapshot: t.snapshot,
    anchor: t.anchor,
  };
  const d = await post("reading/feed/detail", details, body, s);
  if (
    d.item.key !== body.key ||
    !matchesSection(t.scope, d.item) ||
    (t.scope.daily_only &&
      [d.previous, d.next].some((n) => n && !n.key.startsWith("article:"))) ||
    (d.item.daily_original?.report &&
      !d.article_evidence?.origin_ids.includes(
        d.item.daily_original.report.id,
      )) ||
    (d.daily_edition_id &&
      (!d.item.daily_original?.report ||
        d.item.daily_original.state !== "available")) ||
    (d.article_evidence && d.entry_evidence) ||
    d.previous?.key === d.item.key ||
    d.next?.key === d.item.key ||
    (!!d.previous && d.previous.key === d.next?.key) ||
    (!!d.article_evidence &&
      (d.article_evidence.id !== d.item.id ||
        d.article_evidence.version !== d.item.version ||
        d.article_evidence.archived)) ||
    d.item.version !== body.version ||
    d.return_key !== body.anchor ||
    (t.snapshot && d.snapshot !== t.snapshot) ||
    (d.entry_evidence &&
      (d.entry_evidence.id !== d.item.id ||
        d.entry_evidence.version !== d.item.version))
  )
    throw new ReadError("stale", 409);
  return d;
}

export const identity = z.object({ id, version: revision });
const span = z.object({
  start: whole,
  end: revision,
  quote: text.min(1).max(640),
});
const position = z.object({
  id,
  version: revision,
  edition_id: id,
  start: whole,
  end: revision,
});
export const pin = identity.extend({
  schema_version: z.literal("reading.v1"),
  reference: position,
  span,
  kind: z.enum(["original", "manual"]),
  current_version: revision,
});
export const place = identity.extend({ entry_id: id });
const pct = whole.max(10000);
export const locationInfo = z.object({
  schema_version: z.literal("reading.location.v1"),
  key,
  source_version: revision,
  visit_id: id.nullish(),
  visit_version: whole,
  visit_changed: z.boolean(),
  position: pct,
  previous_id: id.nullable(),
  previous_version: revision.nullable(),
  pin: pin.nullable(),
  place_changed: z.boolean(),
});
export type LocationInfo = z.infer<typeof locationInfo>;
export const visit = identity.extend({
  item: row,
  position: pct,
  changed: z.boolean(),
  updated_at: whole,
});
export const visits = z.object({
  schema_version: z.literal("reading.history.v1"),
  items: z.array(visit),
  next_before: id.nullable(),
});
export const note = identity.extend({
  thought: text,
  status: z.enum(["available", "removed", "unavailable"]),
  message: text,
  pin: pin.nullable(),
});
export const notes = z.array(identity.extend({ updated_at: whole }));
export const removed = z.object({ removed: z.literal(true) });
export const current = z.object({
  schema_version: z.literal("reading.space.v1"),
  version: revision,
  title: text,
  dialogue: identity
    .extend({
      schema_version: z.literal("companion.v1"),
      processing: z.literal("local"),
      pin,
      turns: z.array(
        z.object({
          id,
          number: revision,
          question: text,
          message: text,
          status: text,
          citation: span.nullable(),
        }),
      ),
      more: z.boolean(),
    })
    .nullable(),
});
export const sessions = z.object({
  schema_version: z.literal("reading.session.topics.v1"),
  version: revision,
  more: z.boolean(),
  items: z.array(
    identity.extend({
      title: text,
      current: z.boolean(),
      available: z.boolean(),
      first_question: text,
      latest_question: text,
      has_draft: z.boolean(),
    }),
  ),
});
const citation = position.extend({
  project_id: id.nullable(),
  title: text,
  quote: text.min(1).max(640),
});
export const answer = z.object({
  schema_version: z.literal("library.ask.v1"),
  status: z.enum(["evidence", "partial", "conflict", "empty", "clarify"]),
  message: text,
  queries: z.array(text).min(1).max(5),
  items: z.array(citation).max(6),
  truncated: z.boolean(),
});
export const origin = citation.extend({ body: text });
export type Cite = z.infer<typeof citation>;
export type Passage = { start: number; end: number; quote: string };
export type Active = z.infer<typeof current>;

export function get<T>(
  path: string,
  schema: z.ZodType<T>,
  signal?: AbortSignal,
) {
  return call("desk/" + path, schema, signal);
}
export function send<T>(
  path: string,
  schema: z.ZodType<T>,
  body: object,
  method: "POST" | "PUT" | "DELETE",
  signal?: AbortSignal,
) {
  return call("desk/" + path, schema, signal, method, body);
}
export function post<T>(
  path: string,
  schema: z.ZodType<T>,
  body: object,
  signal?: AbortSignal,
) {
  return send(path, schema, body, "POST", signal);
}
export function linkOnly(item: LinkItem) {
  return { key: item.key, version: item.version, title: item.title };
}
export function exact(body: string, p: Passage) {
  return (
    p.start >= 0 &&
    p.end > p.start &&
    p.end - p.start <= 320 &&
    Array.from(body).slice(p.start, p.end).join("") === p.quote &&
    p.quote.trim().length > 0
  );
}
export function selection(
  body: string,
  begin: number,
  finish: number,
): Passage | null {
  if (
    !Number.isInteger(begin) ||
    !Number.isInteger(finish) ||
    begin < 0 ||
    finish > body.length ||
    begin >= finish ||
    finish - begin > 640
  )
    return null;
  const quote = body.slice(begin, finish);
  const start = Array.from(body.slice(0, begin)).length;
  const p = { quote, start, end: start + Array.from(quote).length };
  return exact(body, p) ? p : null;
}
export function checkedReference(d: Detail, p: Passage) {
  const e = d.entry_evidence;
  if (
    !e?.body.edition_id ||
    e.id !== d.item.id ||
    e.version !== d.item.version ||
    !["original", "manual"].includes(d.body_kind) ||
    e.body.kind !== d.body_kind ||
    !exact(d.body, p)
  )
    throw new ReadError("stale", 409);
  return {
    reference: {
      id: e.id,
      version: e.version,
      edition_id: e.body.edition_id,
      start: p.start,
      end: p.end,
    },
    expected_quote: p.quote,
    confirm: true,
  };
}
export async function pinPassage(d: Detail, p: Passage) {
  const item = await post("reading/pins", identity, checkedReference(d, p));
  return { pin_id: item.id, pin_version: item.version };
}
export function entryTarget(item: z.infer<typeof pin>, title: string): Target {
  const ref = item.reference;
  const k = "entry:" + ref.id;
  return {
    scope: { section: "all", q: "" },
    anchor: k,
    link: { title, key: k, version: item.current_version },
    highlight: item.span,
    originalEdition: item.kind === "original" ? ref.edition_id : undefined,
  };
}
export function requestId() {
  return crypto.randomUUID().replaceAll("-", "");
}
export function externalLink(href: string): string | undefined {
  try {
    const u = new URL(href);
    if (["https:", "http:"].includes(u.protocol) && !u.username && !u.password)
      return u.href;
  } catch {
    return undefined;
  }
  return undefined;
}

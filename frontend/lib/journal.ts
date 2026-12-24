import { z } from "zod";
import { call, ReadError } from "./client";
import { editionSchema, matchesEdition, type EditionQuery } from "./editions";
import { deleted } from "./operations";

z.config({ jitless: true });
const id = z.string().regex(/^[a-f0-9]{32}$/);
const n = z.int().nonnegative(),
  version = n.min(1),
  stamp = n.max(253402300799999);
const text = z.string(),
  flag = z.boolean(),
  key = text.regex(/^(?:[a-f0-9]{32}|[a-z][a-z-]{1,30})$/);
const channel = z.enum([
  "official",
  "independent",
  "community",
  "practice",
  "unknown",
]);
const role = z.enum([
  "announcement",
  "benchmark",
  "feedback",
  "practice",
  "lead",
]);
const short = text.max(240).regex(/^[^\p{Cc}]*$/u);
const factSchema = z.object({
  scope: short,
  task: short,
  conditions: short,
  comparison: short,
  result: short,
  limitation: short,
});
const source = z.object({
  id,
  version,
  source: text,
  channel,
  kind: role,
  topic: text,
  title: text,
  url: text,
  excerpt: text,
  facts: factSchema,
  reviewed: flag,
  archived: flag,
  published_at: stamp,
  received_at: stamp,
  stated_date: flag,
  origin_ids: z.array(id),
  saved_version: n,
  project_id: id.nullable(),
});
const group = z
  .object({
    topic: text,
    label: text,
    evidence: z.array(source).min(1).max(16),
    gaps: z.array(text),
    suggestion: text,
    references: z.array(id),
    total: version,
  })
  .refine(
    (g) =>
      g.evidence.length <= g.total &&
      g.evidence.every((e) => e.topic === g.topic && !e.archived) &&
      g.references.every((k) => g.evidence.some((a) => a.id === k)),
  );
export const newsSchema = z.object({
  groups: z.array(group).max(8),
  total: n,
  offset: n,
  personalized: flag,
});
const line = text
  .min(1)
  .max(300)
  .regex(/^[^\p{Cc}]+$/u);
export const recipeSchema = z.object({
  title: line,
  applies: line,
  limit: line,
  steps: z.array(line).min(2).max(8),
  example: line,
  template: text.min(8).max(1200),
});
const method = recipeSchema.extend({
  key,
  source: text,
  url: text,
  terms: z.array(text),
  saved_version: n,
  project_id: id.nullable(),
  article_version: version.nullable(),
});
const methods = z.object({ items: z.array(method), note: text });
export const bookmarkSchema = z
  .object({
    target: key,
    version,
    title: text,
    excerpt: text,
    source: text,
    url: text,
    kind: z.enum(["method", "article", "recipe"]),
    project_id: id.nullable(),
    project_name: text.nullable(),
    method: method.nullable(),
    evidence: source.nullable(),
    updated_at: stamp,
  })
  .refine(
    (m) =>
      (m.method?.key ?? m.target) === m.target &&
      (m.evidence?.id ?? m.target) === m.target &&
      (m.kind === "article") === !m.method &&
      (m.kind === "method") === !m.evidence,
  );
const saved = z.object({
  items: z.array(bookmarkSchema).max(20),
  total: n,
  offset: n,
});
const topics = z.array(text.min(1).max(32)).max(6);
export const choicesSchema = z
  .object({
    prefer: topics,
    reduce: topics,
    days: n.max(30).nullable(),
    version: n,
    state: z.enum(["empty", "active", "paused"]),
    confirmed_at: stamp.nullable(),
    basis: text,
    default_days: n.max(30),
  })
  .refine((v) =>
    v.state === "empty"
      ? v.confirmed_at === null &&
        !v.prefer.length &&
        !v.reduce.length &&
        v.days === null
      : v.confirmed_at !== null && v.version > 0,
  );
const label = text.min(1).max(30);
const phone = z.object({
  id,
  label,
  created_at: stamp,
  expires_at: stamp,
  revoked_at: stamp.nullable(),
  state: z.enum(["active", "revoked", "expired"]),
});
const grant = z.object({
  id,
  label,
  expires_at: stamp,
  requested: flag,
  url: text.nullable(),
});
export const devicesSchema = z
  .object({
    mode: z.enum(["disabled", "preview", "relay", "trusted"]),
    url: text.nullable(),
    grant: grant.nullable(),
    devices: z.array(phone),
  })
  .refine((p) => {
    if (p.mode === "disabled") return !p.url && !p.grant;
    if (!p.url) return false;
    try {
      const u = new URL(p.url);
      if (
        u.origin !== p.url ||
        (p.mode === "preview"
          ? !/^http:\/\/localhost:[0-9]{1,5}$/.test(p.url)
          : u.protocol !== "https:")
      )
        return false;
      const g = p.grant;
      if (!g) return true;
      if (g.requested) return g.url === null;
      const prefix = p.url + "/#pair=" + g.id + ".";
      return (
        !!g.url &&
        g.url.startsWith(prefix) &&
        /^B[\w-]{86}$/.test(g.url.slice(prefix.length))
      );
    } catch {
      return false;
    }
  });

export type Evidence = z.infer<typeof source>;
export type Facts = Evidence["facts"];
export type Channel = Evidence["channel"];
export type Topic = z.infer<typeof group>;
export type Recipe = z.infer<typeof recipeSchema>;
export type Method = z.infer<typeof method>;
export type Bookmark = z.infer<typeof bookmarkSchema>;
export type Choices = z.infer<typeof choicesSchema>;
export type Devices = z.infer<typeof devicesSchema>;
export type Device = Devices["devices"][number];
type Entry = {
  project_id: string | null;
  version: number;
  article_version?: number | null;
  recipe?: Recipe;
};
type Review = {
  topic: string;
  kind: "announcement" | "benchmark" | "feedback";
  facts: Facts;
};
export type PrefInput = Pick<Choices, "prefer" | "reduce" | "days">;
function params(data: object) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(data))
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  return q.size ? "?" + q.toString() : "";
}
function get<T>(name: string, schema: z.ZodType<T>, signal: AbortSignal) {
  return call("journal/" + name, schema, signal);
}
function write<T>(
  name: string,
  method: "POST" | "PUT" | "DELETE",
  data: object,
  schema: z.ZodType<T>,
) {
  return call("journal/" + name, schema, undefined, method, {
    ...data,
    confirm: true,
  });
}
function check<T>(result: T, valid: boolean) {
  if (!valid) throw new ReadError("stale");
  return result;
}
export const journal = {
  async read(q: EditionQuery, s: AbortSignal) {
    const r = await get("briefs" + params(q), editionSchema, s);
    return check(r, matchesEdition(r, q));
  },
  async news(q: string, channel: Channel | "", offset: number, s: AbortSignal) {
    const page = await get(
      "news" + params({ q, channel, offset }),
      newsSchema,
      s,
    );
    return check(
      page,
      page.offset === offset && (!q.trim() || !page.personalized),
    );
  },
  topic: (id: string, offset: number, s: AbortSignal) =>
    get("news/" + id + params({ offset }), group, s),
  async review(e: Evidence, input: Review) {
    const result = await write(
      "news/" + e.id + "/evidence",
      "PUT",
      { ...input, version: e.version },
      source,
    );
    return check(
      result,
      result.id === e.id && result.version > e.version && result.reviewed,
    );
  },
  remove: (e: Evidence) =>
    write("news/" + e.id, "DELETE", { version: e.version }, deleted),
  methods: (q: string, s: AbortSignal) =>
    get("methods" + params({ q }), methods, s),
  async saved(q: string, project_id: string, offset: number, s: AbortSignal) {
    const p = await get(
      "bookmarks" + params({ q, project_id, offset }),
      saved,
      s,
    );
    return check(
      p,
      p.offset === offset &&
        (!project_id || p.items.every((m) => m.project_id === project_id)),
    );
  },
  async save(target: string, data: Entry) {
    const r = await write("bookmarks/" + target, "PUT", data, bookmarkSchema);
    return check(
      r,
      r.target === target &&
        r.version > data.version &&
        r.project_id === data.project_id,
    );
  },
  forget: (target: string, version: number) =>
    write("bookmarks/" + target, "DELETE", { version }, deleted),
  preferences: (s: AbortSignal) => get("preferences", choicesSchema, s),
  async choose(version: number, input: PrefInput) {
    const r = await write(
      "preferences",
      "PUT",
      { ...input, version },
      choicesSchema,
    );
    return check(r, r.version > version && r.state === "active");
  },
  async pause(version: number, paused: boolean) {
    const r = await write(
      "preferences/pause",
      "POST",
      { version, paused },
      choicesSchema,
    );
    return check(
      r,
      r.version > version && r.state === (paused ? "paused" : "active"),
    );
  },
  async clear(version: number) {
    const r = await write("preferences", "DELETE", { version }, choicesSchema);
    return check(r, r.version > version && r.state === "empty");
  },
  devices: (s: AbortSignal) => get("phones", devicesSchema, s),
  issue: (label: string) => write("phones/code", "POST", { label }, grant),
  qr: (id: string) => "/api/v1/journal/phones/qr/" + id + ".png",
  cancel: (grant_id: string) =>
    write("phones/code", "DELETE", { grant_id }, deleted),
  async approve(grant_id: string, digits: string) {
    const result = await write(
      "phones/confirm",
      "POST",
      { grant_id, digits },
      phone,
    );
    return check(result, result.id === grant_id && result.state === "active");
  },
  async revoke(id: string) {
    const result = await write("phones/" + id, "DELETE", {}, phone);
    return check(result, result.id === id && result.state === "revoked");
  },
};

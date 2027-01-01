import { z } from "zod";
import { intakeReceipt } from "./intake-window";
import { projectSchema, cardSchema, jobSchema } from "./contracts";
import { call, ReadError } from "./client";

export const uid = z.string().regex(/^[a-f0-9]{32}$/);
const total = z.int().nonnegative();
const time = total.max(253402300799999);
const version = z.int().positive();
const text = z.string();
const flag = z.boolean();
const proof = z.object({
  label: text,
  observed_at: time,
  source_id: uid.nullable(),
  kind: z.enum(["progress_file", "progress_drop", "manual"]),
});
const project = projectSchema.extend({
  version,
  linked: total,
  created_at: time,
  provenance: z.record(text, z.array(proof)),
});
const snapshot = project.pick({
  name: true,
  stage: true,
  next_step: true,
  due: true,
  risk: true,
  state: true,
});
const progress = snapshot.omit({ name: true, state: true });
const change = z.object({
  id: uid,
  project_id: uid,
  version,
  effective_at: time,
  evidence: z.array(proof),
  fields: progress
    .partial()
    .strict()
    .refine((value) => !!Object.keys(value).length),
  state: z.enum(["pending", "accepted", "edited", "ignored", "superseded"]),
});
export const projects = z.object({
  projects: z.array(project),
  today: z.iso.date(),
  horizon_days: total,
});
export const projectDetail = project
  .extend({
    changes: z.array(change),
    events: z.array(
      z.object({
        id: uid,
        action: text,
        created_at: time,
        evidence: z.array(proof),
        current: snapshot,
        previous: snapshot.nullable(),
      }),
    ),
  })
  .refine((p) => p.changes.every((c) => c.project_id === p.id));
export type Project = z.infer<typeof project>;
export type ProjectDetail = z.infer<typeof projectDetail>;
export type Change = z.infer<typeof change>;
export type Progress = z.infer<typeof progress>;
export type Proof = z.infer<typeof proof>;

const counts = z.object({
  checked: total,
  added: total,
  updated: total,
  duplicates: total,
  filtered: total,
  missing: total,
  removed: total,
  ignored: total,
  failed: total,
  issues: z.array(text),
});
export const run = z.object({
  window: intakeReceipt.nullish(),
  id: uid,
  source_id: uid,
  state: z.enum([
    "queued",
    "running",
    "done",
    "partial",
    "failed",
    "interrupted",
    "paused",
  ]),
  created_at: time,
  started_at: time.nullable(),
  finished_at: time.nullable(),
  stats: counts,
  reason: text,
  message: text,
});
const collectionPlan = z.discriminatedUnion("mode", [
  z.strictObject({ mode: z.literal("manual") }),
  z.strictObject({
    mode: z.literal("interval"),
    hours: z.int().min(1).max(9999),
  }),
  z.strictObject({
    mode: z.literal("fixed"),
    days: z
      .array(z.int().min(1).max(7))
      .min(1)
      .max(7)
      .refine((values) => new Set(values).size === values.length),
    times: z
      .array(z.string().regex(/^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/))
      .min(1)
      .max(1440)
      .refine((values) => new Set(values).size === values.length),
  }),
]);
export const source = z
  .object({
    id: uid,
    kind: z.enum([
      "orca",
      "grok",
      "orca_export",
      "grok_export",
      "reports",
      "progress_file",
      "progress_drop",
      "grok_daily",
      "grok_folder",
      "grok_file",
      "codex_history",
      "claude_history",
      "deepseek_history",
      "workbuddy_history",
      "qwen_history",
      "gemini_history",
      "ai_file",
      "ai_folder",
    ]),
    label: text,
    location: text,
    app_key: z
      .string()
      .regex(/^[a-z][a-z0-9_]{0,47}$/)
      .nullish(),
    project_id: uid.nullable(),
    version,
    enabled: flag,
    automatic: flag,
    managed_by_profile: z.boolean().optional(),
    profile_access: z.enum(["granted", "revoked"]).nullish(),
    schedule: collectionPlan.nullish(),
    next_collection_at: time.nullish(),
    last_attempt: time.nullable(),
    last_success: time.nullable(),
    recent: run.nullable(),
    collected: z
      .object({ total, answered: total })
      .refine((c) => c.answered <= c.total)
      .nullish(),
  })
  .refine(
    (s) =>
      (!s.recent || s.recent.source_id === s.id) &&
      (!s.automatic || s.enabled) &&
      (s.next_collection_at == null || s.automatic) &&
      (!s.schedule ||
        !s.enabled ||
        s.automatic === (s.schedule.mode !== "manual")) &&
      (!s.profile_access || !s.app_key) &&
      (s.profile_access !== "granted" || !!s.schedule) &&
      (s.profile_access !== "revoked" || !s.enabled),
  );
export const sources = z.array(source);
// Only the inline Finder thumbnail can be used. Never load a path or URL from the snapshot.
const thumbnail = z
  .string()
  .min(100)
  .max(45000)
  .regex(/^iVBORw0KGgoAAAANSUhEUgAAAFAAAABQ[A-Za-z0-9+/]+={0,2}$/)
  .nullish()
  .catch(null);
const scanLocation = z.enum(["system", "personal", "commands"]);
export type ScanLocation = z.infer<typeof scanLocation>;
export const discoveryView = z
  .object({
    version,
    scanned_at: time,
    scan_enabled: z.boolean().default(false),
    scan_locations: z.array(scanLocation).max(3).default([]),
    partial: flag,
    dismissed: flag,
    apps: z
      .array(
        z.object({
          key: z.string().regex(/^[a-z][a-z0-9_]{0,47}$/),
          title: text.min(1).max(64),
          icon: thumbnail,
          scope: text.min(1).max(300),
          native: z
            .enum([
              "orca",
              "grok_daily",
              "codex_history",
              "claude_history",
              "deepseek_history",
              "workbuddy_history",
              "qwen_history",
              "gemini_history",
            ])
            .nullable(),
        }),
      )
      .max(128),
  })
  .refine(
    (s) =>
      new Set(s.apps.map((a) => a.key)).size === s.apps.length &&
      new Set(s.scan_locations).size === s.scan_locations.length &&
      (!s.scan_enabled || s.scan_locations.length > 0),
  );
export type DiscoveryView = z.infer<typeof discoveryView>;
export type Candidate = DiscoveryView["apps"][number];
export const connection = z.object({
  version,
  sources: sources.min(1).max(12),
});
export const picked = z.object({ location: text.min(1) });
export type Run = z.infer<typeof run>;
export type Source = z.infer<typeof source>;
export type SourceKind = Source["kind"];

const edition = z.object({
  id: uid,
  title: text,
  category: cardSchema.shape.category,
  observed_at: time,
  reason: text,
  created_at: time,
});
export const editionBody = edition.extend({ body: text });
const card = cardSchema.extend({
  version,
  tags: z.array(text),
  favorite: flag,
  group_id: uid.nullable(),
  related: z.array(uid),
  published_at: time,
  sources: z.array(cardSchema.shape.sources.element.extend({ size: total })),
});
const versions = z.array(edition).max(100);
export const versionPage = z.object({
  id: uid,
  version,
  versions,
  has_earlier: flag,
});
export const entry = card.extend({
  body: text,
  versions,
  has_earlier: flag.optional(),
});
export const library = z.object({
  items: z.array(card),
  total,
  offset: total,
  available_tags: z.array(text),
});
export const uploaded = z.object({
  action: z.enum(["added", "updated", "duplicates", "removed", "ignored"]),
  entry: entry.nullable(),
});
export const deleted = z.object({ removed: z.literal(true) });
export type Entry = z.infer<typeof entry>;
export type Card = z.infer<typeof card>;
export type Page = z.infer<typeof library>;

export const settings = z
  .object({
    revision: text.min(1),
    base_url: text,
    model: text,
    has_key: flag,
    enabled: flag,
    metered_allowed: flag,
    chatgpt_model: text,
    deepseek_model: text,
  })
  .refine((s) => !s.enabled || Boolean(s.has_key && s.base_url && s.model));
const account = z.object({
  installed: flag,
  authenticated: flag.nullable(),
  plan: text.nullable(),
  model: text.nullable(),
  state: z.enum([
    "missing",
    "signed_out",
    "unknown",
    "available",
    "exhausted",
    "metered",
    "other_auth",
  ]),
  windows: z.array(
    z.object({
      minutes: version,
      used_percent: z.number().min(0).max(100),
      resets_at: total.max(253402300799).nullable(),
    }),
  ),
  wallets: z.array(
    z.object({
      kind: z.enum(["recharge", "bonus"]),
      currency: z.enum(["CNY", "USD"]),
      balance: text.regex(/^-?\d{1,12}\.\d{2}$/),
    }),
  ),
  checked_at: z.iso.datetime({ offset: true }),
  detail: text,
  version: text.nullable(),
});
export const accounts = z.object({
  chatgpt: account.extend({ provider: z.literal("chatgpt") }),
  deepseek: account.extend({ provider: z.literal("deepseek") }),
});
const category = z.enum(["public", "research", "project"]);
export const examples = z.array(
  z.object({ id: text, category, title: text, note: text }),
);
export type Account = z.infer<typeof account>;
export type Settings = z.infer<typeof settings>;
export type Example = z.infer<typeof examples>[number];
export type Category = z.infer<typeof category>;

export const task = jobSchema
  .safeExtend({
    revision: text.min(1),
    target: text.min(1),
    provider: z.enum(["local", "chatgpt", "deepseek", "api"]),
    categories: z.array(category).max(3),
    skipped: z.array(text),
    can_confirm: flag,
    materials: z.array(
      jobSchema.shape.materials.element.extend({
        category,
        ref: text.regex(/^[A-Z]\d{1,2}$/),
        text: text.min(1),
      }),
    ),
    usage: jobSchema.shape.usage.extend({
      attempted: flag,
      input_tokens: total.nullable(),
      output_tokens: total.nullable(),
      elapsed_ms: total,
      retries: total,
      first_ms: total.nullable(),
      warnings: total,
      request_id: text.regex(/^[a-zA-Z0-9_-]{1,128}$/).nullable(),
    }),
  })
  .refine((job) => {
    if (new Set(job.categories).size !== job.categories.length) return false;
    if (new Set(job.materials.map((m) => m.ref)).size !== job.materials.length)
      return false;
    if (
      job.can_confirm &&
      (job.state !== "waiting" ||
        job.provider === "local" ||
        !job.materials.length ||
        job.error ||
        !job.model)
    )
      return false;
    if (job.purpose === "connection")
      return (
        !job.categories.length &&
        job.provider !== "local" &&
        job.materials.length === 1 &&
        job.materials[0].ref === "T1" &&
        job.materials[0].category === "public"
      );
    return job.materials.every((m) => job.categories.includes(m.category));
  });
export const tasks = z.object({ jobs: z.array(task).max(15) });
export type Task = z.infer<typeof task>;

export function read<T>(
  path: string,
  schema: z.ZodType<T>,
  signal?: AbortSignal,
) {
  return call("desk/" + path, schema, signal);
}
export function write<T>(
  path: string,
  schema: z.ZodType<T>,
  method: "POST" | "PATCH" | "PUT" | "DELETE",
  data: object,
) {
  return call("desk/" + path, schema, undefined, method, data);
}
export function sameId<T extends { id: string }>(id: string, record: T): T {
  if (record.id !== id) throw new ReadError("stale");
  return record;
}
export async function byId<T extends { id: string }>(
  path: string,
  id: string,
  schema: z.ZodType<T>,
  signal?: AbortSignal,
) {
  if (!uid.safeParse(id).success) throw new ReadError("not_found", 404);
  return sameId(id, await read(path + "/" + id, schema, signal));
}
export function decision(record: { version: number }) {
  return { confirm: true as const, version: record.version };
}
export function pending(state: string) {
  return state === "queued" || state === "running";
}
export function isDaily(kind: SourceKind) {
  return ["grok_daily", "grok_folder", "grok_file"].includes(kind);
}
export function isMetered(provider: Task["provider"]) {
  return provider === "deepseek" || provider === "api";
}
export function canSend(
  job: Task,
  cfg: Settings,
  now: number,
  accepted: boolean,
) {
  if (
    job.state !== "waiting" ||
    !job.can_confirm ||
    job.error ||
    job.provider === "local" ||
    !job.materials.length ||
    now - job.created_at >= 30 * 60 * 1000 ||
    now < job.created_at - 5000
  )
    return false;
  if (isMetered(job.provider) && !(accepted && cfg.metered_allowed))
    return false;
  return (
    job.provider !== "api" ||
    (cfg.enabled && cfg.base_url === job.target && cfg.model === job.model)
  );
}

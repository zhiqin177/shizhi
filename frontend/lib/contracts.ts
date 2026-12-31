import { z } from "zod";

// Avoid a dynamic-code feature probe on pages protected by script-src.
z.config({ jitless: true });

const id = z.string().regex(/^[a-f0-9]{32}$/);
const count = z.int().nonnegative();
const stamp = count.max(253402300799999);
const text = z.string();
const date = z.iso.date();
const flag = z.boolean();
const category = z.enum(["question", "competitor", "investigation", "report"]);
const origin = z.enum([
  "orca",
  "grok",
  "reports",
  "grok_daily",
  "manual",
  "codex",
  "claude",
  "deepseek",
  "workbuddy",
  "qwen",
  "gemini",
  "ai",
]);
const evidence = z.object({
  label: text,
  observed_at: stamp,
  kind: z.enum(["progress_file", "progress_drop", "manual"]),
});
export const sessionSchema = z.object({ authenticated: flag });
export const workspaceSchema = z.object({
  demonstration: flag,
  first_use: flag.optional(),
  discovery_count: count.max(128).optional(),
  discovery_enabled: flag.optional(),
  discovery_prompt: z.int().positive().optional(),
});
export const healthSchema = z.object({ status: z.literal("ok") });
export const projectSchema = z.object({
  id,
  name: text,
  state: z.enum(["active", "candidate", "completed", "paused"]),
  stage: text,
  next_step: text,
  risk: text,
  due: date.nullable(),
  updated_at: stamp,
  pending: count,
  bucket: z
    .enum(["overdue", "today", "upcoming", "later", "undated"])
    .nullable(),
  provenance: z.record(text, z.array(evidence)),
});
export const projectList = z.object({
  projects: z.array(projectSchema),
  today: date,
});
export const cardSchema = z.object({
  id,
  title: text,
  category,
  excerpt: text,
  missing: text,
  corrected: flag,
  updated_at: stamp,
  created_at: stamp,
  project_ids: z.array(id),
  sources: z.array(
    z.object({ source: origin, locator: text, observed_at: stamp }),
  ),
});
export const detailSchema = cardSchema.extend({ body: text });
export const librarySchema = z.object({
  items: z.array(cardSchema),
  total: count,
});
export { readingSchema } from "./editions";
export type { Reading, Issue, Article } from "./editions";
const material = z.object({ ref: text, text });
const point = z.object({ text, refs: z.array(text).min(1) });
export const jobSchema = z
  .object({
    id,
    label: text,
    created_at: stamp,
    model: text,
    purpose: z.enum(["summary", "connection"]),
    state: z.enum([
      "local",
      "waiting",
      "queued",
      "running",
      "done",
      "fallback",
    ]),
    materials: z.array(material),
    local: z.array(point),
    summary: z.object({ items: z.array(point).min(1) }).nullable(),
    usage: z.object({
      structure: z.enum(["unchecked", "invalid", "omissions", "valid"]),
    }),
    error: z.object({ code: text }).nullable(),
  })
  .refine((job) => {
    const refs = new Set(job.materials.map((m) => m.ref));
    if (
      job.state === "done" &&
      (!job.summary || !["valid", "omissions"].includes(job.usage.structure))
    )
      return false;
    return [...job.local, ...(job.summary?.items ?? [])].every((p) =>
      p.refs.every((r) => refs.has(r)),
    );
  });
export const jobsSchema = z.object({ jobs: z.array(jobSchema) });

export type Project = z.infer<typeof projectSchema>;
export type Projects = z.infer<typeof projectList>;
export type Card = z.infer<typeof cardSchema>;
export type Detail = z.infer<typeof detailSchema>;
export type Library = z.infer<typeof librarySchema>;
export type Job = z.infer<typeof jobSchema>;

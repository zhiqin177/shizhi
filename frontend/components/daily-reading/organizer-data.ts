import { z } from "zod";
import { ReadError } from "@/lib/client";
import { journal } from "@/lib/journal";
import { feed, id, revision, get, post, type Story } from "@/lib/reader-data";

const count = z.int().nonnegative();
const line = z.string().min(1);
const signal = z.object({
  project_id: id,
  name: line,
  basis: z.enum(["linked", "name", "stage", "next_step"]),
  term: z.string(),
  saved_version: count,
});
export type ProjectSignal = z.infer<typeof signal>;
export const dailyFeed = feed
  .extend({
    project_signals: z.record(z.string(), signal).optional(),
  })
  .refine(({ items, project_signals }) =>
    Object.entries(project_signals ?? {}).every(([key, hint]) => {
      const row = items.find((i) => i.key === key);
      if (
        !row ||
        !key.startsWith("article:") ||
        row.favorite !== hint.saved_version > 0
      )
        return false;
      return hint.basis === "linked"
        ? row.favorite && row.project_ids?.[0] === hint.project_id
        : !!hint.term.trim() && !row.project_ids?.length;
    }),
  );

export async function saveToProject(row: Story, hint: ProjectSignal) {
  if (
    row.key !== "article:" + row.id ||
    row.project_ids?.length ||
    hint.basis === "linked" ||
    row.favorite !== hint.saved_version > 0
  )
    throw new ReadError("stale", 409);
  const saved = await journal.save(row.id, {
    version: hint.saved_version,
    article_version: row.version,
    project_id: hint.project_id,
  });
  if (saved.evidence?.version !== row.version || saved.evidence.archived)
    throw new ReadError("stale", 409);
  return saved;
}

const root = "home/organizer/";
const ref = z.string().regex(/^N(?:[1-9]|10)$/);
const source = z.object({
  ref,
  source: z.literal("article"),
  id,
  version: revision,
  title: line,
});
const material = z.object({
  ref,
  category: z.literal("public"),
  text: line.max(800),
});
const note = z.object({
  ref,
  lens: z.enum([
    "announcement",
    "benchmark",
    "feedback",
    "practice",
    "lead",
    "noise",
  ]),
  theme: line,
  headline: line,
  summary: line,
  why: line,
  check: line,
  quote: line,
});

export const runSchema = z
  .object({
    schema_version: z.literal("home.organizer.v1"),
    id,
    revision: id,
    target: z.literal("ChatGPT · Codex"),
    provider: z.literal("chatgpt"),
    model: z.string(),
    state: z.enum(["waiting", "queued", "running", "done", "fallback"]),
    created_at: count,
    approved_at: count.nullable(),
    finished_at: count.nullable(),
    materials: z.array(material).max(10),
    sources: z.array(source).max(10),
    summary: z.object({ items: z.array(note).min(1).max(10) }).nullable(),
    error: z.object({ code: line, message: line }).nullable(),
    usage: z.object({
      attempted: z.boolean(),
      structure: z.enum(["valid", "invalid", "unchecked", "omissions"]),
    }),
    can_confirm: z.boolean(),
  })
  .refine((r) => {
    const n = r.materials.length;
    const done = r.state === "done";
    const fallback = r.state === "fallback";
    if (
      r.can_confirm !== (r.state === "waiting") ||
      fallback !== !!r.error ||
      done !== !!r.summary ||
      (!fallback &&
        (!n || !r.model || (r.approved_at === null) !== r.can_confirm)) ||
      (done && (r.finished_at === null || r.usage.structure !== "valid")) ||
      (r.summary && r.summary.items.length !== n) ||
      r.sources.length !== n ||
      new Set(r.sources.map((s) => s.id)).size !== n
    )
      return false;
    return r.materials.every((m, i) => {
      const item = r.summary?.items[i];
      return (
        m.ref === "N" + (i + 1) &&
        r.sources[i].ref === m.ref &&
        (!item || (item.ref === m.ref && m.text.includes(item.quote)))
      );
    });
  });
export type Run = z.infer<typeof runSchema>;

export type Picked = Pick<Story, "key" | "version" | "id" | "corrected">;
export async function previewDaily(selected: Picked[]) {
  if (
    !selected.length ||
    selected.length > 10 ||
    new Set(selected.map((s) => s.id)).size !== selected.length ||
    selected.some((s) => s.corrected || s.key !== "article:" + s.id)
  )
    throw new ReadError("invalid_input", 422);
  // Never spread a feed item. It can contain the whole report, URLs and local associations.
  const items = selected.map(({ id, version }) => ({
    source: "article",
    id,
    version,
  }));
  const run = await post(root + "preview", runSchema, { items });
  if (
    run.sources.length !== items.length ||
    run.sources.some(
      (s, i) => s.id !== items[i].id || s.version !== items[i].version,
    )
  )
    throw new ReadError("stale", 409);
  return run;
}

function sameRun(previous: Run, next: Run) {
  if (
    next.id !== previous.id ||
    next.revision !== previous.revision ||
    next.model !== previous.model ||
    next.created_at !== previous.created_at ||
    (next.materials.length &&
      (next.materials.length !== previous.materials.length ||
        next.materials.some(
          (m, i) =>
            m.text !== previous.materials[i].text ||
            next.sources[i].id !== previous.sources[i].id ||
            next.sources[i].version !== previous.sources[i].version,
        )))
  )
    throw new ReadError("stale", 409);
  return next;
}

export async function confirmDaily(run: Run) {
  if (run.state !== "waiting" || !run.can_confirm)
    throw new ReadError("stale_preview", 409);
  const next = await post(root + run.id + "/confirm", runSchema, {
    confirm: true,
    revision: run.revision,
  });
  if (next.can_confirm) throw new ReadError("stale", 409);
  return sameRun(run, next);
}

export async function rereadDaily(run: Run, signal?: AbortSignal) {
  return sameRun(run, await get(root + run.id, runSchema, signal));
}

export async function latestDaily() {
  return (
    await get(root + "latest", z.object({ latest: runSchema.nullable() }))
  ).latest;
}

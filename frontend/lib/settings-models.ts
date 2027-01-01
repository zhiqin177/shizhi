import { z } from "zod";
import { ReadError } from "./client";
import { choice, models } from "./read-preferences";
import { get, send } from "./reader-data";
import type { ModelPreference } from "./model-task-targets";

const path = "settings/models";
export type Task = ModelPreference["task"];
export type Picked = ModelPreference["selected"];
export type ModelPatch = Partial<Record<Task, Picked>>;
const order = ["text", "vision", "retrieval", "rerank"] as const;
function complete(items: { task: Task }[]) {
  return (
    items.length === order.length &&
    order.every((key) => items.some((item) => item.task === key))
  );
}
const summary = z.object({
  schema_version: z.literal("model.summary.v1"),
  items: z
    .array(
      choice
        .pick({ task: true, selected: true })
        .extend({
          label: z.string(),
          review: z.boolean(),
          deferred: z.boolean(),
        }),
    )
    .refine(complete),
});
const catalog = models
  .extend({ revision: z.string().min(1).max(80) })
  .refine(
    (data) =>
      complete(data.items) &&
      data.items.every(
        (item) =>
          item.options.length > 0 &&
          new Set(item.options.map((o) => o.key)).size === item.options.length,
      ),
  );
export type Catalog = z.infer<typeof catalog>;
export function readSummary(signal: AbortSignal) {
  return get(path + "/summary", summary, signal);
}
export function readCatalog(signal: AbortSignal) {
  return get(path, catalog, signal);
}
export function reviewedChanges(data: Catalog, selection: ModelPatch) {
  const items = data.items.flatMap((row) => {
    const next = selection[row.task];
    if (
      next === undefined ||
      (next === row.selected && !row.needs_confirmation)
    )
      return [];
    if (!row.options.some((o) => o.key === next && o.selectable))
      throw new ReadError("model_not_ready", 409);
    return [{ task: row.task, version: row.version, choice: next }];
  });
  if (!items.length) throw new ReadError("stale", 409);
  return { items, revision: data.revision, confirm: true };
}
export async function saveCatalog(data: Catalog, selection: ModelPatch) {
  const body = reviewedChanges(data, selection);
  const reply = await send(path, catalog, body, "PUT");
  return verifySaved(body, reply);
}

export function verifySaved(body: ReturnType<typeof reviewedChanges>, reply:Catalog){
  if (
    reply.revision !== body.revision ||
    body.items.some((item) => {
      const row = reply.items.find((r) => r.task === item.task);
      return (
        !row ||
        row.selected !== item.choice ||
        row.version <= item.version ||
        row.needs_confirmation ||
        !row.options.some((o) => o.key === item.choice && o.selectable)
      );
    })
  )
    throw new ReadError("stale", 409);
  return reply;
}

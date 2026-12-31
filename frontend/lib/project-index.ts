import { z } from "zod";
import { ReadError } from "./client";
import { decision, read, uid, write } from "./operations";
import type { Summary } from "./project-reading";

const route = "reading/project-index";
const timestamp = z.int().nonnegative().max(253402300799999);
const label = z
  .string()
  .min(1)
  .regex(/^[^\p{Cc}\u2028\u2029]+$/u);
const unique = (items: { id: string }[]) =>
  new Set(items.map((item) => item.id)).size === items.length;
export const entry = z
  .strictObject({
    id: uid,
    name: label,
    strength: z.enum(["strong", "weak"]),
    signals: z.array(label),
    source_count: z.int().nonnegative(),
    latest_at: timestamp.nullable(),
    state: z.enum(["pending", "ignored", "linked", "missing"]),
    project_id: uid.nullable(),
    possible_ids: z.array(uid),
  })
  .refine(
    (row) =>
      row.state === "missing" ||
      (row.state === "linked") === (row.project_id !== null),
  );
export const directory = z.strictObject({
  id: uid,
  version: z.int().positive(),
  name: label,
  automatic: z.boolean(),
  checked_at: timestamp,
  issue: label.nullable(),
  overlap: z.boolean().optional(),
  entries: z.array(entry).refine(unique),
});
export const projectIndex = z.strictObject({
  roots: z.array(directory).refine(unique),
});
export type Directory = z.infer<typeof directory>;
export type Candidate = z.infer<typeof entry>;
export type Index = z.infer<typeof projectIndex>;

export function getIndex(signal?: AbortSignal) {
  return read(route, projectIndex, signal);
}

export function chooseDirectory(automatic: boolean) {
  // The native picker owns path selection. Never accept a path from the page.
  return write(route + "/choose", projectIndex, "POST", {
    confirm: true,
    automatic,
  });
}

type Change =
  { action: "refresh" | "revoke" } | { action: "schedule"; automatic: boolean };
export async function changeDirectory(root: Directory, change: Change) {
  if (!uid.safeParse(root.id).success) throw new ReadError("stale");
  const result = await write(
    route + "/" + root.id + "/" + change.action,
    projectIndex,
    "POST",
    {
      ...decision(root),
      ...(change.action === "schedule" && { automatic: change.automatic }),
    },
  );
  const next = result.roots.find((r) => r.id === root.id);
  if (
    change.action === "revoke"
      ? !!next
      : !next ||
        next.version < root.version ||
        (change.action === "schedule" && next.automatic !== change.automatic)
  )
    throw new ReadError("stale");
  return result;
}

export type Review =
  | { action: "ignore" | "restore" }
  | { action: "add"; weakConfirmed: boolean; separate: boolean }
  | {
      action: "bind";
      weakConfirmed: boolean;
      project: Pick<Summary, "id" | "version">;
    };

export async function reviewCandidate(
  root: Directory,
  entryId: string,
  review: Review,
) {
  const row = root.entries.find((item) => item.id === entryId);
  if (
    !uid.safeParse(root.id).success ||
    !row ||
    row.state !== (review.action === "restore" ? "ignored" : "pending")
  )
    throw new ReadError("stale");
  const weak =
    row.strength === "weak" &&
    (review.action === "bind" || review.action === "add");
  if (weak && review.weakConfirmed !== true)
    throw new ReadError("invalid_input", 422);
  const possibleCopy = row.possible_ids.length > 0;
  if (review.action === "add" && review.separate !== possibleCopy)
    throw new ReadError("stale");
  const result = await write(
    route + "/" + root.id + "/review",
    projectIndex,
    "POST",
    {
      ...decision(root),
      action: review.action,
      entry_id: row.id,
      ...(weak && { weak_confirmed: true }),
      ...(review.action === "bind" && {
        project_id: review.project.id,
        project_version: review.project.version,
      }),
      ...(review.action === "add" && review.separate && { separate: true }),
    },
  );
  const next = result.roots.find((r) => r.id === root.id);
  const updated = next?.entries.find((e) => e.id === row.id);
  const state =
    review.action === "ignore"
      ? "ignored"
      : review.action === "restore"
        ? "pending"
        : "linked";
  if (
    !next ||
    next.version <= root.version ||
    updated?.state !== state ||
    (review.action === "bind" && updated.project_id !== review.project.id)
  )
    throw new ReadError("stale");
  return result;
}

// Include missing folders so a temporarily inaccessible directory does not
// silently release an existing association.
export function unbound(index: Index, projects: Summary[]) {
  const linked = new Set(
    index.roots.flatMap((root) => root.entries.map((row) => row.project_id)),
  );
  return projects.filter((p) => !linked.has(p.id));
}

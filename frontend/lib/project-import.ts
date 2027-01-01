import { z } from "zod";
import { ReadError } from "./client";
import { uid, write } from "./operations";
import {
  groupSelection,
  hintReceipt,
  type ProjectHints,
} from "./project-hints";

export type ImportScope =
  "follow_selected_once" | "follow_separately_once" | "save_candidate_once";

const result = z.strictObject({
  hint_ids: z
    .array(z.string().regex(/^[a-zA-Z0-9_-]{43}$/))
    .min(1)
    .max(128),
  status: z.enum([
    "added",
    "existing",
    "inactive",
    "candidate",
    "registered",
    "container",
    "missing",
    "unavailable",
    "limited",
    "weak",
    "similar",
    "ignored",
    "changed",
  ]),
  project_id: uid.nullable(),
});
const receipt = z.strictObject({
  schema_version: z.literal("project.import.v1"),
  results: z.array(result).min(1).max(128),
});
export type ImportResult = z.infer<typeof result>;

function stale(): never {
  throw new ReadError("stale", 409);
}

export async function importSelected(
  hints: ProjectHints,
  ids: string[],
  scope: ImportScope = "follow_selected_once",
): Promise<ImportResult[]> {
  if (scope !== "follow_selected_once" && ids.length !== 1) stale();
  const selected = groupSelection(hints, ids);
  const { results } = await write(
    "reading/project-index/import",
    receipt,
    "POST",
    {
      confirm: true,
      scope,
      selected,
    },
  );

  // A merged result must account for every selected reference exactly once.
  // A name-only hint can never certify a folder or join another selection.
  const pool = new Map(
    hints.groups.flatMap((g) => g.items.map((i) => [i.id, i] as const)),
  );
  const outstanding = new Set(ids);
  const linked = new Set<string>();
  for (const row of results) {
    const hasProject = ["added", "existing", "inactive", "candidate"].includes(
      row.status,
    );
    if (
      hasProject !== !!row.project_id ||
      (row.status === "candidate" && scope !== "save_candidate_once") ||
      (row.status === "added" && scope === "save_candidate_once") ||
      ((row.status === "similar" || row.status === "container") &&
        scope !== "follow_selected_once") ||
      (row.status === "registered" && row.hint_ids.length !== 1)
    )
      stale();
    if (row.project_id) {
      if (linked.has(row.project_id)) stale();
      linked.add(row.project_id);
    }
    for (const id of row.hint_ids) {
      const item = pool.get(id);
      if (
        !item ||
        !outstanding.delete(id) ||
        (item.evidence === "registered") !== (row.status === "registered")
      )
        stale();
    }
  }
  if (outstanding.size) stale();
  return results;
}

// An application can refer to a collection rather than to a single project.
// Only the previously returned container handle can be expanded, on request.
export async function contentsOf(hints: ProjectHints, id: string) {
  const parent = hints.groups
    .flatMap((g) => g.items)
    .find((item) => item.id === id);
  if (!parent || parent.evidence !== "workspace") stale();
  const children = await write(
    "reading/project-index/contents",
    hintReceipt,
    "POST",
    {
      confirm: true,
      scope: "inspect_contents_once",
      selected: groupSelection(hints, [id]),
    },
  );
  const [source] = children.providers;
  const prior = new Set(hints.groups.flatMap((g) => g.items.map((i) => i.id)));
  if (
    children.providers.length !== 1 ||
    source.source_id !== parent.source_id ||
    source.version !== parent.version ||
    source.app !== parent.app ||
    source.label !== parent.app_label ||
    children.partial ||
    children.matched_count > 128 ||
    source.status !== (children.matched_count ? "found" : "empty") ||
    children.groups.some((g) =>
      g.items.some((i) => i.evidence !== "workspace" || prior.has(i.id)),
    )
  )
    stale();
  return children;
}

export function joined(row: ImportResult) {
  return row.status === "added" || row.status === "existing";
}

import { z } from "zod";
import { ReadError } from "./client";
import { decision, read, uid, write } from "./operations";
import { directory, entry, projectIndex } from "./project-index";

const route = "reading/project-index";
const unique = (rows: { id: string }[]) =>
  new Set(rows.map((row) => row.id)).size === rows.length;
const choice = entry.safeExtend({
  parent_name: z
    .string()
    .min(1)
    .max(100)
    .regex(/^[^/\\\p{Cc}\u2028\u2029]+$/u),
  source_count: z.int().positive(),
  batch_block: z
    .enum(["handled", "unavailable", "overlap", "weak", "similar"])
    .nullable(),
});
const root = directory.extend({
  entries: z.array(choice).refine(unique),
});
export const choices = z.strictObject({ roots: z.array(root).refine(unique) });
export type Choice = z.infer<typeof choice>;
export type ChoiceRoot = z.infer<typeof root>;
export type Filter = Choice["state"] | "all";

export function getChoices(signal?: AbortSignal) {
  return read(route + "/choices", choices, signal);
}
export function getPending(signal?: AbortSignal) {
  return read(
    route + "/pending",
    z.strictObject({ count: z.int().nonnegative() }),
    signal,
  );
}

export function eligible(root: ChoiceRoot, row: Choice) {
  return (
    !root.issue &&
    !root.overlap &&
    row.state === "pending" &&
    row.strength === "strong" &&
    !row.possible_ids.length &&
    row.batch_block === null
  );
}

export function filterChoices(
  root: ChoiceRoot,
  filter: Filter,
  query: string,
  limit: number,
  selected: ReadonlySet<string>,
) {
  const search = query.trim().normalize("NFKC").toLowerCase();
  // Keep the server's stable time/name/identity order, even for identical timestamps.
  const rows = root.entries.filter(
    (row) =>
      (filter === "all" || row.state === filter) &&
      [row.name, row.parent_name].some((text) =>
        text.normalize("NFKC").toLowerCase().includes(search),
      ),
  );
  const visible = rows.slice(0, limit);
  const available = rows.filter((row) => eligible(root, row));
  const picked = available.filter((row) => selected.has(row.id));
  const visibleIds = new Set(visible.map((row) => row.id));
  return {
    rows,
    visible,
    available,
    picked,
    hidden: picked.filter((row) => !visibleIds.has(row.id)).length,
    individual:
      rows.filter((row) => row.state === "pending").length - available.length,
  };
}

export async function addCandidates(root: ChoiceRoot, ids: string[]) {
  const selected = new Set(ids);
  const rows = root.entries.filter((row) => selected.has(row.id));
  if (
    !uid.safeParse(root.id).success ||
    !ids.length ||
    ids.length > 128 ||
    selected.size !== ids.length ||
    rows.length !== ids.length ||
    rows.some((row) => !eligible(root, row) || !uid.safeParse(row.id).success)
  )
    throw new ReadError("stale");
  const index = await write(
    route + "/" + root.id + "/add-candidates",
    projectIndex,
    "POST",
    {
      ...decision(root),
      entry_ids: ids,
    },
  );
  const next = index.roots.find((r) => r.id === root.id);
  const linked = next?.entries.filter(
    (row) => selected.has(row.id) && row.state === "linked",
  );
  if (
    !next ||
    next.version !== root.version + 1 ||
    !linked ||
    linked.length !== ids.length ||
    new Set(linked.map((row) => row.project_id)).size !== ids.length
  )
    throw new ReadError("stale");
  return index;
}

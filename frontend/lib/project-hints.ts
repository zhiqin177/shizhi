import { z } from "zod";
import { ReadError } from "./client";
import { confirmedSources, onceRequest, type Choice } from "./first-use";
import type { IntakeChoice } from "./intake-window";
import {
  connection,
  decision,
  uid,
  write,
  type DiscoveryView,
  type Source,
} from "./operations";
import { eligible, type ChoiceRoot } from "./project-choices";

const endpoint = "reading/project-index";
const stamp = z.int().nonnegative().max(253402300799999).nullable();
const token = z.string().regex(/^[a-zA-Z0-9_-]{43}$/);
const label = z
  .string()
  .min(1)
  .max(240)
  .regex(/^[^/\\\p{Cc}\u2028\u2029]+$/u);
const reference = {
  source_id: uid,
  version: z.int().positive(),
  app: z.string().regex(/^[a-z][a-z0-9_]{0,47}$/),
};
const provider = z.strictObject({
  ...reference,
  label,
  status: z.enum(["found", "empty", "unsupported", "partial", "unavailable"]),
});
const hint = z.strictObject({
  ...reference,
  id: token,
  app_label: label,
  label,
  evidence: z.enum(["workspace", "registered"]),
  latest_at: stamp,
});
function distinct(list: string[]) {
  return list.length === new Set(list).size;
}
function stale(): never {
  throw new ReadError("stale", 409);
}
export const hintReceipt = z
  .strictObject({
    schema_version: z.literal("project.hints.v1"),
    groups: z
      .array(
        z.strictObject({
          name: label,
          latest_at: stamp,
          items: z.array(hint).min(1).max(512),
        }),
      )
      .max(512),
    providers: z.array(provider).min(1).max(12),
    partial: z.boolean(),
    matched_count: z.int().nonnegative(),
    omitted_count: z.int().nonnegative(),
    selection_limit: z.literal(128),
  })
  .refine((value) => {
    const items = value.groups.flatMap((g) => g.items);
    const byId = new Map(value.providers.map((s) => [s.source_id, s]));
    return (
      items.length <= 512 &&
      distinct(items.map((row) => row.id)) &&
      value.matched_count === items.length + value.omitted_count &&
      (value.partial ||
        (!value.omitted_count &&
          !value.providers.some(
            (p) => p.status === "partial" || p.status === "unavailable",
          ))) &&
      byId.size === value.providers.length &&
      distinct(value.providers.map((s) => s.app)) &&
      items.every((item) => {
        const src = byId.get(item.source_id);
        return (
          src &&
          src.version === item.version &&
          src.app === item.app &&
          src.label === item.app_label &&
          (src.status === "found" || src.status === "partial")
        );
      })
    );
  });
export type ProjectHints = z.infer<typeof hintReceipt>;
export type Hint = z.infer<typeof hint>;

// Match the backend's native source grant. An installed product, an upload
// or a paused import does not confer the right to inspect project metadata.
export function grantForProjects(s: Source) {
  return (
    s.enabled &&
    !!s.app_key &&
    s.profile_access == null &&
    !s.location &&
    s.project_id === null &&
    (s.kind.endsWith("_history") || s.kind === "orca")
  );
}
export function checkedHints(receipt: ProjectHints, grants: Source[]) {
  if (
    grants.length !== receipt.providers.length ||
    !distinct(grants.map((g) => g.id)) ||
    !grants.every(
      (g) =>
        g.enabled &&
        g.project_id === null &&
        !g.location &&
        g.profile_access == null &&
        receipt.providers.some(
          (p) =>
            p.source_id === g.id &&
            p.version === g.version &&
            p.app === g.app_key,
        ),
    )
  )
    stale();
  return receipt;
}
export async function collectAndRecognize(
  view: DiscoveryView,
  choices: Choice[],
  range: IntakeChoice,
) {
  if (choices.some((c) => c.mode !== "native")) stale();
  // Exactly one consented connection. A missing project capability on an
  // older reply must never trigger a second collection.
  const reply = await write(
    "discovery/connect",
    connection.extend({ projects: hintReceipt.optional() }),
    "POST",
    {
      ...onceRequest(view, choices, range),
      recognize_projects: true,
    },
  );
  const rows = confirmedSources(view, choices, reply, range);
  return {
    rows,
    projects: reply.projects && checkedHints(reply.projects, rows),
  };
}
export async function recognizeGrants(grants: Source[]) {
  if (
    !grants.length ||
    grants.length > 12 ||
    !distinct(grants.map((s) => s.id)) ||
    !grants.every(grantForProjects)
  )
    stale();
  const hints = await write(endpoint + "/recognize", hintReceipt, "POST", {
    confirm: true,
    scope: "selected_projects_once",
    sources: grants.map((s) => ({ source_id: s.id, version: s.version })),
  });
  return checkedHints(hints, grants);
}
export function groupSelection(hints: ProjectHints, ids: string[]) {
  const pool = new Map(
    hints.groups.flatMap((g) => g.items.map((row) => [row.id, row] as const)),
  );
  const grouped = new Map<
    string,
    { source_id: string; version: number; ids: string[] }
  >();
  if (!ids.length || ids.length > hints.selection_limit || !distinct(ids))
    stale();
  for (const id of ids) {
    const row = pool.get(id);
    if (!row) stale();
    const { source_id, version } = row;
    const block = grouped.get(source_id) ?? { source_id, version, ids: [] };
    block.ids.push(id);
    grouped.set(source_id, block);
  }
  return [...grouped.values()];
}

export const matchReceipt = z.strictObject({
  root_id: uid,
  version: z.int().positive(),
  matches: z
    .array(
      z.strictObject({
        entry_id: uid,
        hint_ids: z.array(token).min(1).max(128),
        review: z.enum(["eligible", "individual", "linked", "unavailable"]),
      }),
    )
    .max(128),
  unmatched: z.array(token).max(128),
});
export type Matches = z.infer<typeof matchReceipt>;

export async function matchSelected(
  root: ChoiceRoot,
  hints: ProjectHints,
  ids: string[],
) {
  if (!uid.safeParse(root.id).success) stale();
  const selected = groupSelection(hints, ids);
  const result = await write(
    endpoint + "/" + root.id + "/match",
    matchReceipt,
    "POST",
    { ...decision(root), selected },
  );
  const received = [
    ...result.matches.flatMap((r) => r.hint_ids),
    ...result.unmatched,
  ];
  if (
    result.root_id !== root.id ||
    result.version !== root.version ||
    !distinct(result.matches.map((r) => r.entry_id)) ||
    !distinct(received) ||
    received.length !== ids.length ||
    !ids.every((id) => received.includes(id))
  )
    stale();
  const workspaces = new Map(
    hints.groups.flatMap((group) =>
      group.items
        .filter((row) => row.evidence === "workspace")
        .map((row) => [row.id, row.source_id] as const),
    ),
  );
  for (const m of result.matches) {
    const item = root.entries.find((row) => row.id === m.entry_id);
    // A registration without a workspace is never proof of identity. Each
    // source contributes at most one exact reference to the same directory.
    const sources = m.hint_ids.map((id) => workspaces.get(id) ?? stale());
    if (
      !item ||
      !distinct(sources) ||
      item.state === "ignored" ||
      item.state === "missing"
    )
      stale();
    const expected = eligible(root, item)
      ? "eligible"
      : item.state === "linked"
        ? "linked"
        : item.batch_block === "weak" || item.batch_block === "similar"
          ? "individual"
          : "unavailable";
    if (m.review !== expected) stale();
  }
  return result;
}

// Never split a same-name group because another application's timestamp
// falls between its rows. A search selects only the rows actually shown.
export function filterHints(data: ProjectHints, query: string) {
  const text = query.normalize("NFKC").trim().toLowerCase();
  if (!text) return data.groups;
  return data.groups
    .map((g) => ({
      ...g,
      items: g.items.filter((row) =>
        [g.name, row.label, row.app_label].some((value) =>
          value.normalize("NFKC").toLowerCase().includes(text),
        ),
      ),
    }))
    .filter((g) => !!g.items.length);
}
export function toggleBatch(ids: string[], visible: string[], limit = 128) {
  const choices = new Set(visible);
  if (visible.every((id) => ids.includes(id)))
    return ids.filter((id) => !choices.has(id));
  if (ids.length > limit) stale();
  return [...new Set([...ids, ...visible])].slice(0, limit);
}

import { z } from "zod";
import { ReadError } from "./client";
import {
  decision,
  picked,
  projectDetail,
  read,
  source,
  sources,
  uid,
  write,
} from "./operations";
import { eligible, getChoices, type ChoiceRoot } from "./project-choices";
import {
  chooseDirectory,
  changeDirectory,
  projectIndex,
} from "./project-index";
import type { Summary } from "./project-reading";

const api = "reading/project-index";
const timestamp = z.int().nonnegative().max(253402300799999);
export const timeOfDay = z.string().regex(/^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/);
const activity = z.strictObject({
  project_id: uid,
  activity: z.enum(["changed", "unchanged", "unknown", "missing"]),
  latest_at: timestamp.nullable(),
});
function distinct(ids: string[]) {
  return ids.length === new Set(ids).size;
}
const plan = z
  .strictObject({
    id: uid,
    version: z.int().positive(),
    mode: z.enum(["manual", "interval", "daily"]),
    at: timeOfDay.nullable(),
    checked_at: timestamp,
    attempted_at: timestamp,
    next_check: timestamp.nullable(),
    issue: z.string().nullable(),
    pending_count: z.int().nonnegative(),
    activities: z.array(activity),
  })
  .refine(
    (r) =>
      (r.mode === "daily") === (r.at !== null) &&
      (r.mode === "manual") === (r.next_check === null) &&
      distinct(r.activities.map((a) => a.project_id)),
  );
export const dailyStatus = z
  .strictObject({
    roots: z.array(plan).max(12),
    new_entry_ids: z.array(uid),
  })
  .refine(
    (d) =>
      distinct(d.roots.map((r) => r.id)) &&
      distinct(d.new_entry_ids) &&
      d.new_entry_ids.length <=
        d.roots.reduce((n, r) => n + r.pending_count, 0),
  );
export type ProjectStatus = z.infer<typeof dailyStatus>;
export type DailyPlan = z.infer<typeof plan>;
export type SourceActivity = z.infer<typeof activity>;
function stale(): never {
  throw new ReadError("stale", 409);
}

export function getDaily(signal?: AbortSignal) {
  return read(api + "/daily", dailyStatus, signal);
}
export async function setDaily(current: DailyPlan, at: string | null) {
  if (
    !uid.safeParse(current.id).success ||
    (at !== null && !timeOfDay.safeParse(at).success)
  )
    stale();
  const saved = await write(
    api + "/" + current.id + "/daily",
    dailyStatus,
    "POST",
    { ...decision(current), at },
  );
  const next = saved.roots.find((r) => r.id === current.id);
  if (
    !next ||
    next.version !== current.version + 1 ||
    next.at !== at ||
    next.mode !== (at === null ? "manual" : "daily")
  )
    stale();
  return saved;
}
export function describePlan(row: DailyPlan) {
  if (row.mode === "daily") return "每天 " + row.at + " 检查工作区";
  return row.mode === "manual" ? "手动检查" : "每 30 分钟检查";
}

// Compare the authenticated choice receipt and the follow-up read. Never
// default to the first directory if another application just enrolled one.
export async function inspectWorkspace(
  known: ChoiceRoot[],
  current?: ChoiceRoot,
) {
  const reply = current
    ? await changeDirectory(current, { action: "refresh" })
    : await chooseDirectory(false);
  const added = reply.roots.filter((r) => !known.some((k) => k.id === r.id));
  const chosen = current
    ? reply.roots.find((r) => r.id === current.id)
    : added.length === 1
      ? added[0]
      : undefined;
  if (
    !chosen ||
    (!current && chosen.automatic) ||
    (current &&
      (chosen.version !== current.version + 1 ||
        chosen.automatic !== current.automatic))
  )
    stale();
  const choices = await getChoices();
  const root = choices.roots.find((r) => r.id === chosen.id);
  if (
    !root ||
    root.version !== chosen.version ||
    root.name !== chosen.name ||
    root.checked_at !== chosen.checked_at ||
    root.automatic !== chosen.automatic
  )
    stale();
  return { root, roots: choices.roots };
}

export async function followProjects(
  root: ChoiceRoot,
  ids: string[],
  at: string | null,
) {
  const rows = root.entries.filter((row) => ids.includes(row.id));
  if (
    !uid.safeParse(root.id).success ||
    ids.length < 1 ||
    ids.length > 128 ||
    !distinct(ids) ||
    rows.length !== ids.length ||
    !rows.every(
      (row) => eligible(root, row) && uid.safeParse(row.id).success,
    ) ||
    (at !== null && !timeOfDay.safeParse(at).success)
  )
    stale();
  const result = await write(
    api + "/" + root.id + "/follow",
    projectIndex,
    "POST",
    {
      ...decision(root),
      entry_ids: ids,
      follow: true,
      daily_at: at,
    },
  );
  const saved = result.roots.find((row) => row.id === root.id);
  // One version for the transactional batch and another only when scheduling.
  if (
    !saved ||
    saved.version !== root.version + (at === null ? 1 : 2) ||
    saved.automatic !== (at !== null || root.automatic)
  )
    stale();
  const projects = rows.map((row) => {
    const item = saved.entries.find((r) => r.id === row.id);
    if (
      !item ||
      item.name !== row.name ||
      item.state !== "linked" ||
      !item.project_id
    )
      stale();
    return item.project_id;
  });
  if (!distinct(projects)) stale();
  return projects;
}

function projectName(name: string) {
  const title = name.trim();
  if (!title || [...title].length > 100 || /\p{Cc}/u.test(title))
    throw new ReadError("invalid_input", 422);
  return title;
}

export async function saveCandidate(name: string) {
  const title = projectName(name);
  const saved = await write("projects", projectDetail, "POST", {
    confirm: true,
    name: title,
    follow: false,
  });
  if (saved.name !== title || saved.state !== "candidate") stale();
  return saved;
}

// The browser only receives a short-lived, session-bound reference and the
// selected leaf's display name. Never store the reference in history or storage.
const folderPreview = z.strictObject({
  schema_version: z.literal("project.folder.v1"),
  id: uid,
  name: z.string().min(1).max(100),
  folder: z
    .string()
    .min(1)
    .max(100)
    .regex(/^[^/\\\p{Cc}\u2028\u2029]+$/u),
  strength: z.enum(["strong", "weak"]),
  source_count: z.int().positive(),
});
export type FolderPreview = z.infer<typeof folderPreview>;

export async function chooseManualFolder(name: string) {
  const title = projectName(name);
  const proof = await write(api + "/manual/preview", folderPreview, "POST", {
    confirm: true,
    name: title,
  });
  if (proof.name !== title) stale();
  return proof;
}

export async function forgetManualFolder(id: string) {
  if (!uid.safeParse(id).success) stale();
  return write(
    api + "/manual/cancel",
    z.strictObject({ discarded: z.boolean() }),
    "POST",
    { id, confirm: true },
  );
}

const verifiedProject = projectDetail.safeExtend({
  folder_check: z.object({
    state: z.literal("verified"),
    verified_at: timestamp,
  }),
});
export async function confirmManualFolder(proof: FolderPreview) {
  if (!folderPreview.safeParse(proof).success || proof.strength !== "strong")
    stale();
  const saved = await write(api + "/manual/confirm", verifiedProject, "POST", {
    id: proof.id,
    name: proof.name,
    confirm: true,
  });
  if (
    saved.name !== proof.name ||
    saved.state !== "active" ||
    !saved.events.some((e) => e.action === "folder_verified")
  )
    stale();
  return saved;
}

export async function progressSources(signal?: AbortSignal) {
  const result = await read("sources", sources, signal);
  // Don't retain locations, unrelated sources or sync receipts in the list.
  return result
    .filter((s) => s.kind === "progress_file" && s.project_id)
    .map((s) => ({
      project: s.project_id!,
      name: s.location.split("/").at(-1) || s.label,
      active: s.enabled,
      automatic: s.automatic,
      at: s.next_collection_at,
    }));
}
export function pickProgress() {
  return write("sources/pick", picked, "POST", { kind: "progress_file" });
}
export async function grantProgress(
  project: Summary,
  location: string,
  at: string,
) {
  if (
    !uid.safeParse(project.id).success ||
    !project.following ||
    project.state !== "active" ||
    !location.trim() ||
    !timeOfDay.safeParse(at).success
  )
    stale();
  const days = [1, 2, 3, 4, 5, 6, 7];
  const reply = await write("sources", source, "POST", {
    confirm: true,
    kind: "progress_file",
    location,
    project_id: project.id,
    schedule: { mode: "fixed", days, times: [at] },
  });
  const plan = reply.schedule;
  if (
    reply.project_id !== project.id ||
    reply.kind !== "progress_file" ||
    !reply.enabled ||
    !reply.automatic ||
    reply.location !== location ||
    plan?.mode !== "fixed" ||
    plan.times.length !== 1 ||
    plan.times[0] !== at ||
    plan.days.join(",") !== days.join(",") ||
    !reply.next_collection_at
  )
    stale();
  return reply.next_collection_at;
}

export function isProjectEmpty(
  projects: Pick<Summary, "following">[] | undefined,
) {
  return !!projects && !projects.some((p) => p.following);
}
export type NamedPlan = DailyPlan & { name: string; overlap: boolean };
export type SavedChecks = {
  roots: NamedPlan[];
  arrivals: { id: string; name: string }[];
  earlier: string[];
};
// Only display status and directory names from the same saved versions. A
// simultaneous refresh or revocation must not relabel a plan or a new arrival.
export function joinChecks(
  status: ProjectStatus,
  choices: ChoiceRoot[],
): SavedChecks {
  if (choices.length !== status.roots.length) stale();
  const fresh = new Set(status.new_entry_ids);
  const arrivals: SavedChecks["arrivals"] = [];
  const earlier: string[] = [];
  const roots = status.roots.map((plan) => {
    const root = choices.find((r) => r.id === plan.id);
    if (
      !root ||
      root.version !== plan.version ||
      root.automatic !== (plan.mode !== "manual") ||
      root.checked_at !== plan.checked_at
    )
      stale();
    const pending = root.entries.filter((e) => e.state === "pending");
    if (pending.length !== plan.pending_count) stale();
    for (const { id, name } of pending) {
      if (fresh.has(id)) arrivals.push({ id, name });
      else earlier.push(id);
    }
    return { ...plan, name: root.name, overlap: !!root.overlap };
  });
  if (
    arrivals.length !== fresh.size ||
    !distinct([...arrivals.map((a) => a.id), ...earlier])
  )
    stale();
  return { roots, arrivals, earlier };
}
export async function readChecks(signal: AbortSignal) {
  const saved = await getDaily(signal);
  const roots = saved.roots.length ? (await getChoices(signal)).roots : [];
  return joinChecks(saved, roots);
}

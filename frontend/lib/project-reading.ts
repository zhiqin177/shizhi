import { z } from "zod";
import { call, ReadError } from "./client";
import {
  decision,
  projectDetail,
  projects,
  sameId,
  uid,
  write,
  type Change,
  type Progress,
} from "./operations";

const root = "desk/reading/projects";
const pageSize = 20;
const scopeVersion = z.string().regex(/^[a-f0-9]{64}$/);
const summary = projects.shape.projects.element
  .extend({
    folder_check: z
      .discriminatedUnion("state", [
        z.object({
          state: z.literal("verified"),
          verified_at: z.int().positive().max(253402300799999),
        }),
        z.object({
          state: z.enum(["candidate", "legacy"]),
          verified_at: z.null(),
        }),
      ])
      .optional(),
    following: z.boolean(),
    recorded_status: z.enum(["working", "settled", "finished"]).nullable(),
    intro: z.string(),
    intro_version: z.int().nonnegative(),
  })
  .refine(
    (p) =>
      p.following === (p.state === "active" || p.state === "completed") &&
      (p.state !== "completed" || p.recorded_status === "finished") &&
      (p.state !== "active" || p.recorded_status !== "finished"),
  );

function unique(rows: { id: string }[]) {
  return rows.length === new Set(rows.map((row) => row.id)).size;
}

export const portfolio = z.object({
  schema_version: z.literal("reading.projects.v1"),
  today: z.iso.date(),
  projects: z.array(summary).refine(unique),
});

export const timeline = z
  .object({
    schema_version: z.literal("reading.timeline.v1"),
    project: summary,
    changes: projectDetail.shape.changes.refine(unique),
    scope_versions: z.object({ progress: scopeVersion, due: scopeVersion }),
    events: projectDetail.shape.events.max(pageSize).refine(unique),
    next_before: uid.nullable(),
  })
  .refine(
    (t) =>
      t.project.pending === t.changes.length &&
      t.changes.every(
        (c) => c.project_id === t.project.id && c.state === "pending",
      ) &&
      (t.next_before === null || t.next_before === t.events.at(-1)?.id),
  );

export type Summary = z.infer<typeof summary>;
export type Timeline = z.infer<typeof timeline>;
export type Status = NonNullable<Summary["recorded_status"]>;
export type Scope = keyof Timeline["scope_versions"];

export const statusLabels: Record<Status, string> = {
  working: "在做",
  settled: "暂时完成",
  finished: "完成",
};

export function followedGroups(projects: Summary[]) {
  const followed = projects.filter((p) => p.following);
  return [
    {
      title: "已跟进",
      items: followed.filter((p) => p.recorded_status !== "finished"),
    },
    {
      title: "已完成 · 保留跟进，不再提醒",
      items: followed.filter((p) => p.recorded_status === "finished"),
    },
  ].filter((group) => group.items.length);
}

export const folderNotice =
  "请选择这个项目自己的根文件夹。只检查文件夹及非空源文件的元数据，在本机保留用于去重的稳定标识，不读取代码、不保存路径和文件名，也不持续扫描。无需 PRD。";

export function needsFolder(p: Summary) {
  return !!p.folder_check && p.folder_check.state !== "verified";
}

export function folderLabel(p: Summary) {
  switch (p.folder_check?.state) {
    case "verified":
      return "文件夹已核验";
    case "candidate":
      return "文件夹待核验";
    case "legacy":
      return "旧记录 · 文件夹待补核";
  }
}

export async function verifyFolder(p: Summary) {
  const next = await call(
    root + "/" + p.id + "/verify",
    timeline,
    undefined,
    "POST",
    decision(p),
  );
  const saved = sameId(p.id, next.project);
  if (
    saved.folder_check?.state !== "verified" ||
    saved.version <= p.version ||
    saved.state !== p.state ||
    saved.recorded_status !== p.recorded_status ||
    saved.name !== p.name ||
    saved.stage !== p.stage ||
    saved.due !== p.due ||
    saved.next_step !== p.next_step ||
    saved.risk !== p.risk
  )
    throw new ReadError("stale");
  return next;
}

export function getPortfolio(signal?: AbortSignal) {
  return call(root, portfolio, signal);
}

export async function getTimeline(
  id: string,
  signal?: AbortSignal,
  before?: string,
) {
  if (!uid.safeParse(id).success) throw new ReadError("not_found", 404);
  if (before !== undefined && !uid.safeParse(before).success)
    throw new ReadError("stale");
  const page = await call(
    root + "/" + id + "/timeline",
    timeline,
    signal,
    "POST",
    {
      limit: pageSize,
      ...(before && { before }),
    },
  );
  sameId(id, page.project);
  return page;
}

export async function earlierTimeline(page: Timeline) {
  if (!page.next_before) throw new ReadError("stale");
  const older = await getTimeline(page.project.id, undefined, page.next_before);
  const events = [...page.events, ...older.events];
  if (
    older.project.version !== page.project.version ||
    older.project.intro_version !== page.project.intro_version ||
    older.scope_versions.progress !== page.scope_versions.progress ||
    older.scope_versions.due !== page.scope_versions.due ||
    !older.events.length ||
    !unique(events) ||
    older.events[0].created_at > page.events.at(-1)!.created_at
  )
    throw new ReadError("stale");
  return { ...page, events, next_before: older.next_before };
}

export type Choice =
  | { action: "follow"; following: boolean }
  | { action: "status"; status: Status }
  | { action: "accept" | "ignore"; scope: Scope; change_id: string }
  | { action: "record"; scope: Scope; progress: Partial<Progress> }
  | {
      action: "edit";
      scope: Scope;
      change_id: string;
      progress: Partial<Progress>;
    };

export function scopedFields(scope: Scope, change?: Change) {
  const fields =
    scope === "due"
      ? (["due"] as const)
      : (["stage", "next_step", "risk"] as const);
  return fields.filter((k) => !change || Object.hasOwn(change.fields, k));
}

// Scope versions bind both a proposal and any competing evidence visible to
// the reader. Never retry a choice against a newer timeline without review.
export async function decideProject(page: Timeline, choice: Choice) {
  const p = page.project;
  if ("scope" in choice) {
    const change =
      "change_id" in choice
        ? page.changes.find((c) => c.id === choice.change_id)
        : undefined;
    const fields = scopedFields(choice.scope, change);
    if (("change_id" in choice && !change) || !fields.length)
      throw new ReadError("stale");
    if ("progress" in choice) {
      const keys = Object.keys(choice.progress);
      if (!keys.length || keys.some((k) => !fields.some((key) => key === k)))
        throw new ReadError("invalid_input", 422);
    }
  }
  const next = await call(
    root + "/" + p.id + "/decision",
    timeline,
    undefined,
    "POST",
    {
      ...choice,
      ...decision(p),
      ...("scope" in choice && {
        scope_version: page.scope_versions[choice.scope],
      }),
    },
  );
  sameId(p.id, next.project);
  if (
    next.project.version <= p.version ||
    (choice.action === "follow" &&
      next.project.following !== choice.following) ||
    (choice.action === "status" &&
      next.project.recorded_status !== choice.status) ||
    ("scope" in choice &&
      (next.project.following !== p.following ||
        next.project.recorded_status !== p.recorded_status ||
        (choice.scope === "progress"
          ? next.project.due !== p.due
          : scopedFields("progress").some((k) => next.project[k] !== p[k]))))
  )
    throw new ReadError("stale");
  return next;
}

export async function saveIntro(p: Summary, intro: string) {
  const saved = await call(
    root + "/" + p.id + "/intro",
    summary,
    undefined,
    "PUT",
    {
      intro,
      project_version: p.version,
      intro_version: p.intro_version,
      confirm: true,
    },
  );
  sameId(p.id, saved);
  if (
    saved.version !== p.version ||
    saved.intro_version <= p.intro_version ||
    saved.intro !== intro
  )
    throw new ReadError("stale");
}

// Names live on the original project. Never include the schedule or state in this PATCH.
export async function renameProject(p: Summary, name: string) {
  const saved = await write("projects/" + p.id, projectDetail, "PATCH", {
    name,
    ...decision(p),
  });
  sameId(p.id, saved);
  if (saved.version <= p.version || saved.name !== name)
    throw new ReadError("stale");
}

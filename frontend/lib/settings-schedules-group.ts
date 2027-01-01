import { z } from "zod";
import { ReadError } from "./client";
import { source, uid, write } from "./operations";
import { dailyStatus, timeOfDay } from "./project-daily";
import { samePlan } from "./source-plan";
import { type AccessReview, type Plan } from "./tool-access";
import {
  commitSchedule,
  planLabel,
  previewSchedule,
  projectTarget,
  sourceTarget,
  type Target,
} from "./settings-schedules";

export const titles = {
  questions: "研究问答",
  news: "每日资讯",
  reports: "报告文件",
  progress: "项目进度文件",
  projects: "在研项目",
} as const;

export function category(row: Target): keyof typeof titles {
  if ("root" in row) return "projects";
  const kind = row.entry.kind;
  if (kind === "reports") return "reports";
  if (kind === "progress_file" || kind === "progress_drop") return "progress";
  return row.kind === "news" ? "news" : "questions";
}

export function grouped(rows: Target[]) {
  return Object.keys(titles)
    .map((key) => rows.filter((row) => category(row) === key))
    .filter((members) => members.length);
}

export function record(row: Target) {
  return "entry" in row ? row.entry : row.root;
}

export function selectionKey(rows: Target[]) {
  return rows
    .map((row) =>
      [
        record(row).id,
        record(row).version,
        "entry" in row && row.tool?.version,
      ].join(":"),
    )
    .join(",");
}

export function sameTiming(a: Plan | null, b: Plan | null) {
  return b ? samePlan(a, b) : a === null;
}

export function currentPlan(rows: Target[]) {
  const active = rows.filter((r) => !r.blocked);
  const first = active[0];
  if (!first)
    return {
      label: rows.every((r) => r.blocked === rows[0].blocked)
        ? rows[0].blocked!
        : "查看状态",
    };
  const plan = first.plan;
  if (!active.every((r) => sameTiming(plan, r.plan)))
    return { label: "频率不一" };
  return {
    plan,
    label: plan
      ? planLabel(plan)
      : "root" in first
        ? "每 30 分钟"
        : "原有自动计划",
  };
}

export type Timing = Plan | null;
export type ScheduleChange = {
  row: Target;
  plan: Timing;
  review?: AccessReview;
};

function stale(): never {
  throw new ReadError("stale", 409);
}

function workspaceAt(plan: Timing) {
  if (plan === null) return "interval";
  if (plan.mode === "manual") return null;
  if (
    plan.mode !== "fixed" ||
    plan.days.join() !== "1,2,3,4,5,6,7" ||
    plan.times.length !== 1 ||
    !timeOfDay.safeParse(plan.times[0]).success
  )
    stale();
  return plan.times[0];
}

const receipt = z.strictObject({
  schema_version: z.literal("source.schedules.v1"),
  category: z.enum(["questions", "news", "reports", "progress"]),
  items: z
    .array(
      z.strictObject({
        id: uid,
        version: z.int().positive(),
        schedule: source.shape.schedule.unwrap().unwrap(),
        next_collection_at: source.shape.next_collection_at.unwrap(),
        profile_version: z.int().positive().nullable(),
      }),
    )
    .min(1)
    .max(128),
});

// Include matching, active rows for version checks. The server preserves their
// existing clock and version. Paused or revoked grants never enter a request.
function validate(changes: ScheduleChange[]) {
  if (
    !changes.length ||
    !changes.some(({ row, plan }) => !sameTiming(row.plan, plan))
  )
    stale();
  const group = category(changes[0].row);
  if (changes.length > (group === "projects" ? 12 : 128)) stale();
  const ids = new Set<string>();
  for (const { row, plan } of changes) {
    const id = record(row).id;
    if (
      !uid.safeParse(id).success ||
      ids.has(id) ||
      category(row) !== group ||
      row.blocked
    )
      stale();
    ids.add(id);
    if ("root" in row) workspaceAt(plan);
    else {
      const current = sourceTarget(row.entry, row.tool);
      if (!plan || current.blocked || !sameTiming(row.plan, current.plan))
        stale();
    }
  }
  return group;
}

export function needsReview({ row, plan }: ScheduleChange) {
  return "entry" in row && !!row.tool && !sameTiming(row.plan, plan);
}

export async function previewGroup(changes: ScheduleChange[]) {
  validate(changes);
  const result: ScheduleChange[] = [];
  for (const item of changes) {
    if (!needsReview(item)) result.push(item);
    else {
      if (!item.plan) stale();
      const review = await previewSchedule(item.row, item.plan);
      if (!review) stale();
      result.push({ ...item, review });
    }
  }
  return result;
}

async function saveWorkspaces(changes: ScheduleChange[]) {
  const items = changes.map(({ row, plan, review }) => {
    if (!("root" in row) || review) stale();
    return {
      id: row.root.id,
      version: row.root.version,
      at: workspaceAt(plan),
    };
  });
  const saved = await write(
    "reading/project-index/daily/group",
    dailyStatus,
    "POST",
    {
      schema_version: "project.schedules.v1",
      confirm: true,
      items,
    },
  );
  return changes.map(({ row, plan }) => {
    if (!("root" in row)) stale();
    const next = saved.roots.find((item) => item.id === row.root.id);
    if (
      !next ||
      next.version !== row.root.version + Number(!sameTiming(row.plan, plan))
    )
      stale();
    const updated = projectTarget({ ...row.root, ...next });
    if (!sameTiming(updated.plan, plan)) stale();
    return updated;
  });
}

export async function saveGroup(
  changes: ScheduleChange[],
  single: boolean,
): Promise<Target[]> {
  const group = validate(changes);
  if (single && changes.length !== 1) stale();
  // The original one-workspace route only supports daily/manual. The
  // versioned group endpoint also accepts a single undo to the old interval.
  if (single && !(group === "projects" && changes[0].plan === null)) {
    const { row, plan, review } = changes[0];
    if (changes.length !== 1 || !plan) stale();
    return [await commitSchedule(row, plan, review ?? null)];
  }
  if (group === "projects") return saveWorkspaces(changes);
  const items = changes.map((change) => {
    const { row, plan, review } = change;
    if (!("entry" in row) || !plan || !!review !== needsReview(change)) stale();
    const item = {
      id: row.entry.id,
      version: row.entry.version,
      schedule: plan,
    };
    if (!review) {
      if (!row.tool) return item;
      return {
        ...item,
        proof: {
          profile_id: row.tool.id,
          version: row.tool.version,
          preview_id: null,
        },
      };
    }
    const { profile_id, version, preview_id, action, schedule } =
      review.details;
    if (
      profile_id !== row.tool?.id ||
      version !== row.tool.version ||
      action !== "schedule" ||
      !samePlan(schedule, plan)
    )
      stale();
    return { ...item, proof: { profile_id, version, preview_id } };
  });
  const saved = await write("settings/source-schedules", receipt, "POST", {
    schema_version: "source.schedules.v1",
    category: group,
    confirm: true,
    items,
  });
  if (saved.category !== group || saved.items.length !== changes.length)
    stale();
  return changes.map(({ row, plan }, i) => {
    if (!("entry" in row) || !plan) stale();
    const { entry, tool } = row;
    const item = saved.items[i];
    const delta = Number(!samePlan(row.plan, plan));
    const automatic = plan.mode !== "manual";
    if (
      item.id !== entry.id ||
      item.version !== entry.version + delta ||
      item.profile_version !== (tool ? tool.version + delta : null) ||
      !samePlan(item.schedule, plan) ||
      automatic !== (item.next_collection_at !== null)
    )
      stale();
    if (!delta) return row;
    return sourceTarget(
      {
        ...entry,
        version: item.version,
        schedule: plan,
        automatic,
        next_collection_at: item.next_collection_at,
      },
      tool && {
        ...tool,
        version: tool.version + delta,
        source_version: item.version,
        schedule: plan,
      },
    );
  });
}

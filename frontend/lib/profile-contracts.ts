import { z } from "zod";
import { ReadError } from "./client";
import { decision, read, run, uid, write, type Source } from "./operations";

export const purposes = {
  research: "研究问答",
  progress: "项目进度",
  reports: "资讯报告",
};
export const sourceKind = {
  research: "ai_file",
  progress: "progress_file",
  reports: "reports",
} as const;
const purpose = z.enum(["research", "progress", "reports"]);
const version = z.int().positive();
const application = z.string().regex(/^[a-z][a-z0-9_]{0,47}$/);
const title = z
  .string()
  .min(1)
  .refine((s) => [...s].length <= 32 && !/[\p{Cc}\p{Cf}]/u.test(s));
const statement = z.string().min(1).max(500);
const instant = z.int().min(0).max(253402300799999);
const ascending = <T extends number | string>(values: T[]) =>
  values.every((value, index) => !index || value > values[index - 1]);

export const scheduleSchema = z.discriminatedUnion("mode", [
  z.strictObject({ mode: z.literal("manual") }),
  z.strictObject({
    mode: z.literal("interval"),
    hours: z.int().min(1).max(9999),
  }),
  z.strictObject({
    mode: z.literal("fixed"),
    days: z.array(z.int().min(1).max(7)).min(1).max(7).refine(ascending),
    times: z
      .array(z.string().regex(/^(?:[01]\d|2[0-3]):[0-5]\d$/))
      .min(1)
      .max(1440)
      .refine(ascending),
  }),
]);
export type Plan = z.infer<typeof scheduleSchema>;
export const weekdays = [
  "周日",
  "周一",
  "周二",
  "周三",
  "周四",
  "周五",
  "周六",
];
export function displayDays(plan: Plan) {
  return plan.mode === "fixed"
    ? plan.days.map((day) => (day === 7 ? 0 : day))
    : [];
}
export function fixedPlan(days: number[], times: string) {
  if (!days.every((day) => Number.isInteger(day) && day >= 0 && day <= 6))
    return undefined;
  return scheduleSchema.safeParse({
    mode: "fixed",
    days: days.map((day) => (day === 0 ? 7 : day)).sort((a, b) => a - b),
    times: times
      .trim()
      .split(/[，、,\s]+/u)
      .sort(),
  }).data;
}
export function planText(plan: Plan) {
  if (plan.mode === "manual") return "仅手动收件";
  if (plan.mode === "interval") return "每 " + plan.hours + " 小时";
  const days =
    plan.days.length === 7
      ? "每天"
      : displayDays(plan)
          .map((day) => weekdays[day])
          .join("、");
  return days + " " + plan.times.join("、") + "（上海时间）";
}

const preview = z.object({
  schema_version: z.literal("app.classification.v1"),
  preview_id: z.string().regex(/^[a-f0-9]{64}$/),
  name: title,
  purpose,
  scope: statement,
  basis: statement,
  impact: statement,
  schedule: scheduleSchema,
});
export const profile = z
  .object({
    schema_version: z.literal("app.profile.v1"),
    id: uid,
    version,
    name: title,
    purpose,
    app: application.nullable(),
    scope: statement,
    schedule: scheduleSchema,
    readable: z.boolean(),
    collecting: z.boolean(),
    source_id: uid.nullable(),
    source_version: version.nullable(),
    project_id: uid.nullable(),
  })
  .refine(
    (row) =>
      row.readable === (row.source_id !== null) &&
      row.readable === (row.source_version !== null) &&
      (!row.collecting || row.readable) &&
      (row.project_id !== null) ===
        (row.readable && row.purpose === "progress"),
  );
export const profileList = z.array(profile).refine((rows) => {
  const ids = rows.flatMap((row) => (row.source_id ? [row.source_id] : []));
  const keys = rows.flatMap((row) => (row.app ? [row.app] : []));
  return (
    new Set(rows.map((row) => row.id)).size === rows.length &&
    new Set(ids).size === ids.length &&
    new Set(keys).size === keys.length
  );
});
const previewTimes = z
  .object({
    as_of: instant,
    timezone: z.literal("Asia/Shanghai"),
    schedule: scheduleSchema,
    next_runs: z.array(instant).max(3).refine(ascending),
  })
  .refine(
    (result) =>
      result.next_runs.length === (result.schedule.mode === "manual" ? 0 : 3) &&
      result.next_runs.every((time) => time > result.as_of),
  );

export type Profile = z.infer<typeof profile>;
export type Purpose = Profile["purpose"];
export type ClassificationTarget =
  | { kind: "manual" }
  | { kind: "discovery"; key: string; title: string; version: number }
  | { kind: "edit"; row: Profile };
const root = "discovery/profiles";
export function listProfiles(signal?: AbortSignal) {
  return read(root, profileList, signal);
}

function check(ok: boolean) {
  if (!ok) throw new ReadError("stale");
}
function samePlan(a: Plan, b: Plan) {
  return JSON.stringify(a) === JSON.stringify(b);
}
export async function previewClassification(
  target: ClassificationTarget,
  name: string,
  purpose: Purpose,
) {
  const input = {
    name: name.trim(),
    purpose,
    ...(target.kind === "discovery" && {
      app: target.key,
      discovery_version: target.version,
    }),
    ...(target.kind === "edit" && {
      profile_id: target.row.id,
      version: target.row.version,
    }),
  };
  const info = await write(root + "/preview", preview, "POST", input);
  check(
    info.name === input.name &&
      info.purpose === input.purpose &&
      (target.kind === "edit"
        ? samePlan(info.schedule, target.row.schedule)
        : info.schedule.mode === "manual"),
  );
  return { input, info, target };
}
export type Review = Awaited<ReturnType<typeof previewClassification>>;
export async function confirmClassification({ input, info, target }: Review) {
  const saved = await write(root + "/confirm", profile, "POST", {
    ...input,
    preview_id: info.preview_id,
    confirm: true,
  });
  const expectedApp =
    target.kind === "manual"
      ? null
      : target.kind === "edit"
        ? target.row.app
        : target.key;
  check(
    saved.name === input.name &&
      saved.purpose === input.purpose &&
      saved.app === expectedApp &&
      !saved.readable &&
      !saved.collecting &&
      samePlan(saved.schedule, info.schedule) &&
      saved.scope === info.scope &&
      (target.kind !== "edit" ||
        (saved.id === target.row.id && saved.version > target.row.version)),
  );
  return saved;
}

export async function previewSchedule(schedule: Plan) {
  const result = await write("collection/preview", previewTimes, "POST", {
    schedule,
  });
  check(samePlan(schedule, result.schedule));
  return result;
}
export type ScheduleReview = Awaited<ReturnType<typeof previewSchedule>>;

export type Change =
  | {
      field: "permission";
      enabled: true;
      location: string;
      project?: { id: string; version: number };
    }
  | { field: "permission"; enabled: false }
  | { field: "collection"; enabled: boolean }
  | { field: "schedule"; schedule: Plan };

export async function changeProfile(row: Profile, change: Change) {
  const grant = change.field === "permission" && change.enabled ? change : null;
  if (grant)
    check(!row.readable && (row.purpose === "progress") === !!grant.project);
  if (change.field === "collection")
    check(row.readable && row.collecting !== change.enabled);
  const result = await write(
    root + "/" + row.id + "/" + change.field,
    profile,
    "PUT",
    {
      ...decision(row),
      ...(change.field === "schedule"
        ? { schedule: change.schedule }
        : { enabled: change.enabled }),
      ...(grant && { location: grant.location }),
      ...(grant?.project && {
        project_id: grant.project.id,
        project_version: grant.project.version,
      }),
    },
  );
  check(
    result.id === row.id &&
      result.version > row.version &&
      result.app === row.app &&
      result.name === row.name &&
      result.purpose === row.purpose &&
      result.scope === row.scope &&
      samePlan(
        result.schedule,
        change.field === "schedule" ? change.schedule : row.schedule,
      ),
  );
  if (change.field === "permission") {
    check(
      result.readable === change.enabled &&
        !result.collecting &&
        result.project_id === (grant?.project?.id ?? null),
    );
  } else {
    check(
      result.source_id === row.source_id &&
        result.project_id === row.project_id &&
        (result.source_version ?? 0) >= (row.source_version ?? 0) &&
        result.collecting ===
          (change.field === "collection" ? change.enabled : row.collecting),
    );
  }
  return result;
}

export function matchesProfile(row: Profile, source: Source) {
  return (
    source.id === row.source_id &&
    source.version === row.source_version &&
    source.kind === sourceKind[row.purpose] &&
    source.enabled === row.collecting &&
    source.automatic === (row.collecting && row.schedule.mode !== "manual") &&
    source.project_id === row.project_id &&
    source.app_key == null &&
    source.managed_by_profile !== false
  );
}
export async function collectOnce(row: Profile, source: Source) {
  check(row.collecting && matchesProfile(row, source));
  const task = await write(
    "sources/" + source.id + "/sync",
    run,
    "POST",
    decision(source),
  );
  check(task.source_id === source.id);
  return task;
}

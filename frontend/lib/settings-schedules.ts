import { z } from "zod";
import { ReadError } from "./client";
import {
  decision,
  isDaily,
  pending,
  read,
  source,
  sources,
  write,
  type Source,
} from "./operations";
import { samePlan, planText } from "./source-plan";
import {
  toolKinds,
  profile,
  previewOperation,
  saveOperation,
  type Tool,
  type AccessReview,
  type Plan,
} from "./tool-access";
import { timeOfDay, type NamedPlan, setDaily } from "./project-daily";

export type PlanKind = "questions" | "news" | "projects";
export function dailyPlan(times: string[], weekdays = false): Plan {
  return {
    mode: "fixed",
    days: weekdays ? [1, 2, 3, 4, 5] : [1, 2, 3, 4, 5, 6, 7],
    times,
  };
}
const hours = (hours: number): Plan => ({ mode: "interval", hours });
export function presets(kind: PlanKind): Plan[] {
  const at = (...numbers: number[]) =>
    numbers.map((h) => dailyPlan([String(h).padStart(2, "0") + ":00"]));
  const weekday = dailyPlan(["09:00"], true);
  const options =
    kind === "questions"
      ? [...[1, 2, 4, 6, 12].map(hours), ...at(9), weekday]
      : kind === "news"
        ? [
            hours(6),
            ...at(7, 9, 12, 18),
            weekday,
            dailyPlan(["09:00", "18:00"]),
          ]
        : at(7, 8, 9, 12, 18, 21, 22);
  return [{ mode: "manual" }, ...options];
}
export function planLabel(p: Plan) {
  if (p.mode === "manual") return "手动";
  if (p.mode === "interval") return planText(p);
  const days =
    p.days.length === 7
      ? "每天"
      : p.days.join() === "1,2,3,4,5"
        ? "工作日"
        : "";
  if (!days || p.times.length > 2) return "自定计划";
  return days + " " + p.times.join(" 和 ");
}
export type Target =
  | {
      kind: PlanKind;
      name: string;
      plan: Plan | null;
      entry: Source;
      tool?: Tool;
      blocked?: string;
    }
  | {
      kind: "projects";
      name: string;
      plan: Plan | null;
      root: NamedPlan;
      blocked?: string;
    };
function stale(): never {
  throw new ReadError("stale", 409);
}
export function sourceTarget(entry: Source, tool?: Tool): Target {
  const uncertain =
    entry.profile_access === undefined &&
    !!entry.schedule &&
    !entry.app_key &&
    ["ai_file", "reports", "progress_file"].includes(entry.kind);
  const matches =
    tool &&
    entry.profile_access === "granted" &&
    tool.readable &&
    tool.source_id === entry.id &&
    toolKinds[tool.purpose] === entry.kind &&
    tool.source_version === entry.version &&
    tool.collecting === entry.enabled &&
    tool.project_id === entry.project_id &&
    samePlan(entry.schedule, tool.schedule);
  const blocked =
    entry.profile_access === "revoked"
      ? "已撤销"
      : uncertain || ((tool || entry.profile_access) && !matches)
        ? "需重新核对"
        : !entry.enabled
          ? "已暂停"
          : entry.recent && pending(entry.recent.state)
            ? "正在同步"
            : undefined;
  return {
    kind: isDaily(entry.kind) ? "news" : "questions",
    name: tool?.name ?? entry.label,
    plan: entry.schedule ?? (entry.automatic ? null : { mode: "manual" }),
    entry,
    tool,
    blocked,
  };
}
export async function scheduleTargets(signal: AbortSignal) {
  const entries = await read("sources", sources, signal);
  const tools = entries.some((s) => s.profile_access === "granted")
    ? await read("discovery/profiles", z.array(profile), signal)
    : [];
  const linked = new Map<string, Tool>();
  for (const tool of tools)
    if (tool.source_id) {
      if (linked.has(tool.source_id)) stale();
      linked.set(tool.source_id, tool);
    }
  if (new Set(entries.map((e) => e.id)).size !== entries.length) stale();
  return entries.map((row) => sourceTarget(row, linked.get(row.id)));
}
export function projectTarget(root: NamedPlan): Target {
  return {
    kind: "projects",
    name: root.name,
    plan: root.at
      ? dailyPlan([root.at])
      : root.mode === "manual"
        ? { mode: "manual" }
        : null,
    root,
  };
}
export async function previewSchedule(row: Target, plan: Plan) {
  if (row.blocked) stale();
  if ("entry" in row && row.tool)
    return previewOperation(row.tool, { action: "schedule", schedule: plan });
  return null;
}
export async function commitSchedule(
  row: Target,
  plan: Plan,
  review: AccessReview | null,
) {
  if (row.blocked || samePlan(row.plan, plan)) stale();
  if ("root" in row) {
    if (
      plan.mode !== "manual" &&
      (plan.mode !== "fixed" ||
        plan.days.join() !== "1,2,3,4,5,6,7" ||
        plan.times.length !== 1 ||
        !timeOfDay.safeParse(plan.times[0]).success)
    )
      stale();
    const result = await setDaily(
      row.root,
      plan.mode === "manual" ? null : plan.times[0],
    );
    const updated = result.roots.find((r) => r.id === row.root.id);
    if (!updated) stale();
    return projectTarget({ ...row.root, ...updated });
  }
  const { entry, tool } = row;
  if (!entry.enabled || sourceTarget(entry, tool).blocked) stale();
  if (tool) {
    if (
      !review ||
      review.details.action !== "schedule" ||
      !samePlan(review.details.schedule, plan)
    )
      stale();
    const saved = await saveOperation(tool, review);
    if (
      !saved.source_version ||
      saved.source_version <= entry.version ||
      saved.collecting !== entry.enabled ||
      saved.source_id !== entry.id ||
      saved.project_id !== entry.project_id ||
      saved.purpose !== tool.purpose ||
      !saved.readable ||
      !samePlan(saved.schedule, plan)
    )
      stale();
    return sourceTarget(
      {
        ...entry,
        version: saved.source_version,
        schedule: saved.schedule,
        automatic: saved.schedule.mode !== "manual",
      },
      saved,
    );
  }
  if (entry.profile_access || review) stale();
  const accepted = await write("sources/" + entry.id, source, "PATCH", {
    ...decision(entry),
    enabled: true,
    schedule: plan,
  });
  if (
    accepted.id !== entry.id ||
    accepted.version <= entry.version ||
    accepted.kind !== entry.kind ||
    accepted.project_id !== entry.project_id ||
    accepted.location !== entry.location ||
    accepted.profile_access !== entry.profile_access ||
    (accepted.app_key ?? null) !== (entry.app_key ?? null) ||
    !accepted.enabled ||
    accepted.automatic !== (plan.mode !== "manual") ||
    !samePlan(accepted.schedule, plan)
  )
    stale();
  return sourceTarget(accepted);
}

import { z } from "zod";
import { call, ReadError } from "./client";
import type { ProjectChoice } from "./skill-builtin";

const id = z.string().regex(/^[0-9a-f]{32}$/);
const digest = z.string().regex(/^[0-9a-f]{64}$/);
const version = z.number().int().positive();
const role = z.enum(["specialist", "coordinator", "orca"]);
const target = z.string().regex(/^[a-zA-Z0-9_-]{3,80}$/);
const receiver = z.strictObject({ role, target, project_id: id.nullable() });
const address = {
  role,
  target: target.nullable(),
  project_id: id.nullable(),
  version,
  notice: z.string(),
  sent: z.literal(false),
};
const card = z.strictObject({
  ...address,
  id,
  skill: z.string(),
  state: z.enum(["draft", "queued"]),
});
const delivery = z.strictObject({
  ...address,
  task_id: id,
  schema_version: z.literal("skill.delivery.v1"),
  binding: digest.nullable(),
  state: z.enum(["draft", "queued", "received"]),
  instruction: z.string().min(1),
});
const piece = z.strictObject({
  id,
  task_id: id,
  binding: digest,
  part: version,
  total: version.nullable(),
  quote: z.string().min(1),
  locator: z.string().min(1),
});
const receipt = z.strictObject({
  duplicate: z.boolean(),
  progress: z
    .object({
      complete: z.boolean(),
      conflicts: z.number(),
      received: z.number(),
      total: z.number().nullable(),
    })
    .nullable(),
});
const removed = z.strictObject({ removed: z.literal(true) });
export type Recipient = z.infer<typeof receiver>;
export type Task = z.infer<typeof card>;
export type Delivery = z.infer<typeof delivery>;
export type Piece = z.infer<typeof piece>;
export type Scope = {
  skill: string;
  version: number;
  custom?: { id: string; version: number };
  project?: ProjectChoice;
  subject?: string;
};
const boxes = "desk/settings/skills/receivers";
const tasks = "desk/skill-tasks";
const base = (task: string) => tasks + "/" + id.parse(task) + "/delivery";
function check(value: boolean) {
  if (!value) throw new ReadError("stale", 409);
}
export function permitted(scope: Scope, box: Recipient) {
  if (scope.skill === "project-progress")
    return (
      box.role === "orca" &&
      !!scope.project &&
      scope.project.id === box.project_id
    );
  return (
    [
      "model-evaluation",
      "ai-products",
      "pm-practice",
      "open-technology",
    ].includes(scope.skill) &&
    !box.project_id &&
    (box.role === "specialist" || (!scope.custom && box.role === "coordinator"))
  );
}
export const receivers = (signal: AbortSignal) =>
  call(boxes, z.array(receiver), signal);
export const list = (offset: number, signal: AbortSignal) =>
  call(tasks + "?offset=" + offset, z.array(card).max(50), signal);
export async function draft(scope: Scope, box: Recipient, signal: AbortSignal) {
  check(permitted(scope, box));
  const data = {
    role: box.role,
    target: box.target,
    confirm: true,
    ...(scope.project
      ? {
          project_id: scope.project.id,
          project_version: scope.project.version,
          public_only: false,
        }
      : { public_only: true }),
  };
  const result = scope.custom
    ? await call(
        "desk/settings/skills/" + id.parse(scope.custom.id) + "/delivery-draft",
        delivery,
        signal,
        "POST",
        {
          ...data,
          version: scope.custom.version,
          skill_version: scope.version,
        },
      )
    : await call(boxes + "/draft", delivery, signal, "POST", {
        ...data,
        skill: scope.skill,
        version: scope.version,
        subject: scope.subject,
      });
  check(
    result.state === "draft" &&
      !!result.binding &&
      result.target === box.target &&
      result.role === box.role &&
      result.project_id === box.project_id,
  );
  return result;
}
export async function open(card: Task, signal: AbortSignal) {
  const view = await call(base(card.id), delivery, signal);
  check(
    view.task_id === card.id &&
      view.role === card.role &&
      view.target === card.target &&
      view.project_id === card.project_id,
  );
  return view;
}
export async function queue(view: Delivery, signal: AbortSignal) {
  check(view.state === "draft" && !!view.binding);
  const result = await call(base(view.task_id), delivery, signal, "POST", {
    confirm: true,
    binding: view.binding,
    version: view.version,
  });
  check(
    result.state !== "draft" &&
      result.task_id === view.task_id &&
      result.binding === view.binding &&
      result.instruction === view.instruction,
  );
  return result;
}
export const revoke = (task: Task, signal: AbortSignal) =>
  call(tasks + "/" + task.id, removed, signal, "DELETE", {
    version: task.version,
    confirm: true,
  });
export const pending = (view: Delivery, signal: AbortSignal) =>
  call(base(view.task_id) + "/incoming", z.array(id).max(100), signal);
export async function inspect(
  view: Delivery,
  slot: string,
  signal: AbortSignal,
) {
  const result = await call(
    base(view.task_id) + "/incoming/" + id.parse(slot),
    piece,
    signal,
  );
  check(result.id === slot && result.task_id === view.task_id);
  return result;
}
export function review(row: Piece, keep: boolean, signal: AbortSignal) {
  const path = base(row.task_id) + "/incoming/" + row.id;
  const decision = { binding: row.binding, confirm: true };
  return keep
    ? call(path, receipt, signal, "POST", decision)
    : call(path, removed, signal, "DELETE", decision);
}

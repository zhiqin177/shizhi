// A tool is a classified local source, never an executable or a remote endpoint.
import { z } from "zod";
import { samePlan } from "./source-plan";
import { ReadError } from "./client";
import { decision, run, source, uid, write } from "./operations";

const version = z.int().positive();
const token = z.string().regex(/^[a-f0-9]{64}$/);
const plan = source.shape.schedule.unwrap().unwrap();
const purpose = z.enum(["research", "reports", "progress"]);
const name = z.string().min(1).max(32);
const scope = z.string().min(1);
const approval = { name, purpose, scope, schedule: plan };
const base = "discovery/profiles/";
export const toolKinds = {
  research: "ai_file",
  reports: "reports",
  progress: "progress_file",
} as const;

export const profile = z
  .strictObject({
    schema_version: z.literal("app.profile.v1"),
    id: uid,
    version,
    ...approval,
    app: z
      .string()
      .regex(/^[a-z][a-z0-9_]{0,47}$/)
      .nullable(),
    readable: z.boolean(),
    collecting: z.boolean(),
    source_id: uid.nullable(),
    source_version: version.nullable(),
    project_id: uid.nullable(),
  })
  .refine(
    (p) =>
      p.readable === (p.source_id !== null) &&
      p.readable === (p.source_version !== null) &&
      (p.readable && p.purpose === "progress") === (p.project_id !== null) &&
      (!p.collecting || p.readable),
  );
export type Tool = z.infer<typeof profile>;
export type Plan = Tool["schedule"];
export type Purpose = Tool["purpose"];

const classification = z.strictObject({
  schema_version: z.literal("app.classification.v1"),
  ...approval,
  preview_id: token,
  impact: z.string().min(1),
  basis: z.string().min(1),
});
const access = z.strictObject({
  schema_version: z.literal("app.access.v1"),
  ...approval,
  profile_id: uid,
  version,
  preview_id: token,
  action: z.enum(["grant", "start", "pause", "revoke", "schedule"]),
  target: z.string().min(1),
  project: z.string().min(1).nullable(),
  impact: z.string().min(1),
});
type Addition = { name: string; purpose: Purpose } & (
  | { app: string; discovery_version: number }
  | { app?: never; discovery_version?: never }
);
export type Operation =
  | {
      action: "grant";
      location: string;
      project_id?: string;
      project_version?: number;
    }
  | { action: "start" | "pause" | "revoke" }
  | { action: "schedule"; schedule: Plan };

function check(value: boolean): asserts value {
  if (!value) throw new ReadError("stale", 409);
}

export async function previewAddition(input: Addition) {
  const details = await write(base + "preview", classification, "POST", input);
  check(
    details.name === input.name &&
      details.purpose === input.purpose &&
      details.schedule.mode === "manual",
  );
  return { input, details };
}
export type AdditionReview = Awaited<ReturnType<typeof previewAddition>>;

export async function saveAddition({ input, details }: AdditionReview) {
  const saved = await write(base + "confirm", profile, "POST", {
    ...input,
    preview_id: details.preview_id,
    confirm: true,
  });
  check(
    saved.name === input.name &&
      saved.purpose === input.purpose &&
      saved.app === (input.app ?? null) &&
      saved.scope === details.scope &&
      !saved.readable &&
      !saved.collecting &&
      saved.schedule.mode === "manual",
  );
  return saved;
}

export async function previewOperation(tool: Tool, operation: Operation) {
  const input = { profile_id: tool.id, version: tool.version, operation };
  const details = await write(base + "access/preview", access, "POST", input);
  check(
    details.profile_id === tool.id &&
      details.version === tool.version &&
      details.name === tool.name &&
      details.purpose === tool.purpose &&
      details.scope === tool.scope &&
      details.action === operation.action &&
      samePlan(
        details.schedule,
        operation.action === "schedule" ? operation.schedule : tool.schedule,
      ),
  );
  return { input, details };
}
export type AccessReview = Awaited<ReturnType<typeof previewOperation>>;

export async function saveOperation(
  tool: Tool,
  { input, details }: AccessReview,
) {
  const op = input.operation;
  check(
    input.profile_id === tool.id &&
      input.version === tool.version &&
      op.action === details.action,
  );
  const saved = await write(base + "access/confirm", profile, "POST", {
    ...input,
    preview_id: details.preview_id,
    confirm: true,
  });
  const expectedCollecting =
    op.action === "start" || (op.action === "schedule" && tool.collecting);
  check(
    saved.id === tool.id &&
      saved.version > tool.version &&
      saved.name === tool.name &&
      saved.app === tool.app &&
      saved.scope === tool.scope &&
      saved.purpose === tool.purpose &&
      saved.readable === (op.action !== "revoke") &&
      saved.collecting === expectedCollecting &&
      samePlan(saved.schedule, details.schedule),
  );
  if (op.action === "grant")
    check(saved.project_id === (op.project_id ?? null));
  else if (op.action !== "revoke")
    check(
      saved.source_id === tool.source_id &&
        saved.project_id === tool.project_id,
    );
  return saved;
}

export async function runTool(tool: Tool) {
  check(
    tool.readable &&
      tool.collecting &&
      !!tool.source_id &&
      !!tool.source_version &&
      uid.safeParse(tool.source_id).success,
  );
  const result = await write(
    "sources/" + tool.source_id + "/sync",
    run,
    "POST",
    decision({ version: tool.source_version }),
  );
  check(result.source_id === tool.source_id);
  return result;
}

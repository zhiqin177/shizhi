import { z } from "zod";
import { call, ReadError } from "./client";
import { sameId, uid } from "./operations";
import type { Summary } from "./project-reading";

const route = "desk/reading/project-purpose/";
const single = z
  .string()
  .regex(/^[^\p{Cc}\u2028\u2029]+$/u)
  .refine((line) => !!line.trim());
const briefText = single.refine((s) => s === s.trim() && [...s].length <= 300);
const preview = z
  .strictObject({
    id: uid,
    name: single,
    brief: briefText,
    provider: z.enum(["chatgpt", "deepseek", "api"]),
    target: single,
    model: single,
    metered: z.boolean(),
    expires_at: z.int().positive().max(253402300799999),
  })
  .refine((plan) => plan.metered === (plan.provider !== "chatgpt"));
const result = z
  .strictObject({
    id: uid,
    status: z.enum(["pending", "done", "failed", "cancelled"]),
    intro: single.refine((s) => [...s].length <= 500).nullable(),
  })
  .refine((r) => (r.status === "done") === (r.intro !== null));
type Project = Pick<Summary, "id" | "name" | "version" | "folder_check">;
export type PurposePlan = Awaited<ReturnType<typeof previewPurpose>>;
export type PurposeResult = z.infer<typeof result>;

function request(project: Project, brief: string) {
  if (project.folder_check?.state !== "verified")
    throw new ReadError("project_unverified", 409);
  if (!briefText.safeParse(brief).success)
    throw new ReadError("invalid_input", 422);
  // Only the manually supplied public brief and the project reference.
  return { project_id: project.id, project_version: project.version, brief };
}

export async function previewPurpose(project: Project, brief: string) {
  const scope = request(project, brief);
  const plan = await call(route + "preview", preview, undefined, "POST", scope);
  if (
    plan.expires_at <= Date.now() ||
    plan.name !== project.name ||
    plan.brief !== scope.brief
  )
    throw new ReadError("stale_preview", 409);
  return {
    ...plan,
    project_id: scope.project_id,
    project_version: scope.project_version,
  };
}

function ticket(project: Project, plan: PurposePlan) {
  if (
    plan.name !== project.name ||
    plan.project_id !== project.id ||
    plan.project_version !== project.version
  )
    throw new ReadError("stale_preview", 409);
  return { ...request(project, plan.brief), id: plan.id };
}

export async function confirmPurpose(
  project: Project,
  plan: PurposePlan,
  approved: boolean,
  paid: boolean,
) {
  if (
    approved !== true ||
    paid !== plan.metered ||
    plan.expires_at <= Date.now()
  )
    throw new ReadError("stale_preview", 409);
  return sameId(
    plan.id,
    await call(route + "confirm", result, undefined, "POST", {
      ...ticket(project, plan),
      confirm: true,
      public_only: true,
      accept_metered: paid,
    }),
  );
}

export async function readPurpose(
  project: Project,
  plan: PurposePlan,
  signal?: AbortSignal,
) {
  return sameId(
    plan.id,
    await call(route + "result", result, signal, "POST", ticket(project, plan)),
  );
}

export async function cancelPurpose(plan: PurposePlan) {
  const reply = sameId(
    plan.id,
    await call(route + "cancel", result, undefined, "POST", {
      id: plan.id,
      confirm: true,
    }),
  );
  if (reply.status !== "cancelled") throw new ReadError("stale");
  return reply;
}

import { z } from "zod";
import { ReadError } from "./client";
import { id, post, revision } from "./reader-data";
import { proposal, skill } from "./read-preferences";

const path = "settings/skills/model/";
const line = z
  .string()
  .trim()
  .min(1)
  .max(400)
  .regex(/^[^\p{Cc}<>]+$/u);
const schema = z.literal("skill.author.v1");
export const plan = z
  .strictObject({
    schema_version: schema,
    id,
    skill: skill.shape.skill,
    skill_version: revision,
    brief: line.max(200),
    title: line,
    target: line,
    model: line,
    provider: z.enum(["chatgpt", "deepseek", "api"]),
    metered: z.boolean(),
    preference_version: revision,
    expires_at: z.number().int().positive(),
  })
  .refine(
    (p) =>
      p.metered === (p.provider !== "chatgpt") &&
      (p.provider === "api"
        ? /^https:\/\/[^\s@?#]+$/u.test(p.target)
        : p.target ===
          (p.provider === "chatgpt" ? "ChatGPT 订阅" : "DeepSeek Harness")),
  );
const result = z
  .strictObject({
    schema_version: schema,
    id,
    status: z.enum(["pending", "failed", "cancelled", "done"]),
    proposal: proposal.strict().nullable(),
  })
  .refine((v) =>
    v.status === "done"
      ? v.proposal?.source === "assistant"
      : v.proposal === null,
  );
export type Plan = z.infer<typeof plan>;
export type Intent = Pick<Plan, "skill" | "skill_version" | "brief">;

export async function reviewIntent(
  data: Intent,
  title: string,
  signal: AbortSignal,
) {
  const r = await post(path + "preview", plan, data, signal);
  if (
    r.brief !== data.brief ||
    r.skill !== data.skill ||
    r.skill_version !== data.skill_version ||
    r.title !== title ||
    r.expires_at <= Date.now()
  )
    throw new ReadError("stale");
  return r;
}

export async function stopWriting(key: string) {
  const r = await post(path + "cancel", result, {
    id: id.parse(key),
    confirm: true,
  });
  if (r.id !== key || r.status !== "cancelled") throw new ReadError("stale");
}

function delay(signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    function abort() {
      clearTimeout(timer);
      reject(new ReadError("stale"));
    }
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", abort);
      resolve();
    }, 750);
    if (signal.aborted) abort();
    else signal.addEventListener("abort", abort, { once: true });
  });
}

// Only the explicit approval submits. Polls can read the result but cannot resubmit it.
export async function requestDraft(
  p: Plan,
  attest: boolean,
  acceptMetered: boolean,
  signal: AbortSignal,
) {
  if (
    !attest ||
    acceptMetered !== p.metered ||
    p.expires_at <= Date.now() ||
    signal.aborted
  )
    throw new ReadError("stale");
  const body = {
    id: p.id,
    skill: p.skill,
    skill_version: p.skill_version,
    brief: p.brief,
  };
  const queued = await post(
    path + "confirm",
    result,
    {
      ...body,
      confirm: true,
      public_only: true,
      accept_metered: acceptMetered,
    },
    signal,
  );
  if (queued.id !== p.id || queued.status !== "pending")
    throw new ReadError("stale");
  const until = Math.min(p.expires_at, Date.now() + 210000);
  while (Date.now() < until) {
    await delay(signal);
    const next = await post(path + "result", result, body, signal);
    if (signal.aborted || next.id !== p.id) throw new ReadError("stale");
    if (next.status === "pending") continue;
    if (next.status === "done" && next.proposal?.draft.skill === p.skill)
      return next.proposal;
    throw new ReadError("author_failed");
  }
  throw new ReadError("timeout");
}

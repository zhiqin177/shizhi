import { z } from "zod";
import { call, ReadError } from "@/lib/client";
import {
  validQuestion,
  type Dialogue,
  type Lookup,
  type Turn,
} from "./contracts";

const route = "desk/reading/companion/model/";
const header = {
  schema_version: z.literal("companion.model.v1"),
  id: z.string().regex(/^[a-f0-9]{32}$/),
  binding: z.string().regex(/^[a-f0-9]{64}$/),
};
const ref = z.string().regex(/^E[1-6]$/);
const text = z
  .string()
  .min(1)
  .max(640)
  .refine((s) => !!s.trim() && [...s].length <= 320);
const preview = z
  .strictObject({
    ...header,
    provider: z.enum(["chatgpt", "deepseek", "api"]),
    model: z.string().regex(/^[a-zA-Z0-9][a-zA-Z0-9._:/@+-]{0,127}$/),
    target: z.string().min(1).max(384),
    metered: z.boolean(),
    max_calls: z.literal(1),
    max_output_tokens: z.int().min(256).max(4096).nullable(),
    expires_at: z.int().positive(),
    instruction: z.string().min(1).max(2000),
    materials: z
      .array(z.strictObject({ ref: z.union([z.literal("Q"), ref]), text }))
      .min(2)
      .max(7),
  })
  .refine(
    (p) =>
      p.metered === (p.provider !== "chatgpt") &&
      p.metered === (p.max_output_tokens !== null) &&
      (p.provider === "chatgpt"
        ? p.target === "ChatGPT 订阅"
        : p.provider === "deepseek"
          ? p.target === "DeepSeek Harness"
          : /^https:\/\/[a-z0-9.-]+(?::\d+)?(?:\/[a-zA-Z0-9._~-]+)*$/.test(
              p.target,
            )),
  );
const interpretation = z.strictObject({
  answer: z
    .string()
    .min(1)
    .max(800)
    .refine((s) => !!s.trim() && [...s].length <= 400),
  citations: z
    .array(z.strictObject({ ref, quote: text }))
    .min(1)
    .max(6),
});
const result = z
  .strictObject({
    ...header,
    status: z.enum(["pending", "done", "unsupported", "failed", "cancelled"]),
    interpretation: interpretation.nullable(),
  })
  .refine((r) => (r.status === "done") === !!r.interpretation);
export type ModelPlan = z.infer<typeof preview>;
export type ModelReply = z.infer<typeof interpretation>;
export type Evidence =
  | { kind: "turn"; version: number; dialogue: Dialogue; turn: Turn }
  | { kind: "library"; answer: Lookup };

function check(ok: unknown): asserts ok {
  if (!ok) throw new ReadError("stale_preview", 409);
}
export function selection(evidence: Evidence) {
  if (evidence.kind === "turn") {
    const { turn, dialogue } = evidence;
    if (
      !turn.citation ||
      !["selected", "excerpt"].includes(turn.status) ||
      turn.origin_kind !== "original" ||
      dialogue.pin.kind !== "original" ||
      !dialogue.turns.some(
        (e) =>
          e.id === turn.id &&
          e.number === turn.number &&
          e.question === turn.question &&
          e.citation?.quote === turn.citation?.quote,
      )
    )
      return null;
    return {
      question: turn.question,
      quotes: [{ hit: turn, quote: turn.citation.quote }],
    };
  }
  const { answer } = evidence;
  if (answer.status !== "evidence" || answer.truncated || !answer.items.length)
    return null;
  return {
    question: answer.queries[0],
    quotes: answer.items.map((hit) => ({ hit, quote: hit.quote })),
  };
}

export async function previewModel(
  signal: AbortSignal,
  evidence: Evidence,
  selected: number[],
) {
  const source = selection(evidence);
  check(
    source &&
      validQuestion(source.question) &&
      selected.length &&
      selected.every(
        (n, i) =>
          Number.isSafeInteger(n) &&
          n >= 0 &&
          n < source.quotes.length &&
          (!i || n > selected[i - 1]),
      ),
  );
  const request =
    evidence.kind === "turn"
      ? {
          kind: "turn",
          session_version: evidence.version,
          dialogue_id: evidence.dialogue.id,
          dialogue_version: evidence.dialogue.version,
          turn_id: evidence.turn.id,
          number: evidence.turn.number,
          entry_version: evidence.dialogue.pin.current_version,
        }
      : {
          kind: "library",
          question: source.question,
          selected,
          items: evidence.answer.items.map(
            ({ id, edition_id, version, start, end }) => ({
              id,
              edition_id,
              version,
              start,
              end,
            }),
          ),
        };
  const plan = await call(route + "preview", preview, signal, "POST", {
    source: request,
  });
  const [question, ...quotes] = plan.materials;
  check(
    plan.expires_at > Date.now() &&
      question.ref === "Q" &&
      question.text === source.question &&
      selected.length === quotes.length &&
      selected.every(
        (n, i) =>
          quotes[i].ref === "E" + (n + 1) &&
          quotes[i].text === source.quotes[n].quote,
      ),
  );
  return plan;
}

function ticket({ id, binding }: ModelPlan) {
  return { id, binding };
}
async function action(
  plan: ModelPlan,
  name: string,
  extra: object,
  signal?: AbortSignal,
) {
  const r = await call(route + name, result, signal, "POST", {
    ...ticket(plan),
    ...extra,
  });
  check(r.id === plan.id && r.binding === plan.binding);
  if (r.interpretation) {
    const refs = r.interpretation.citations;
    check(
      new Set(refs.map((c) => c.ref)).size === refs.length &&
        refs.every((c) =>
          plan.materials.some((m) => m.ref === c.ref && m.text === c.quote),
        ),
    );
  }
  return r;
}
export async function confirmModel(
  signal: AbortSignal,
  plan: ModelPlan,
  approved: boolean,
  paid: boolean,
) {
  check(
    approved === true && paid === plan.metered && plan.expires_at > Date.now(),
  );
  const r = await action(
    plan,
    "confirm",
    { confirm: true, public_only: approved, accept_metered: paid },
    signal,
  );
  check(r.status === "pending");
}
export function readModel(signal: AbortSignal, plan: ModelPlan) {
  return action(plan, "result", {}, signal);
}
export async function cancelModel(plan: ModelPlan) {
  const r = await action(plan, "cancel", { confirm: true });
  check(r.status === "cancelled");
}

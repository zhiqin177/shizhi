import { z } from "zod";
import { call, ReadError } from "@/lib/client";
import { lookupSchema, validQuestion } from "./contracts";

const id = z.string().regex(/^[a-f0-9]{32}$/);
const digest = z.string().regex(/^[a-f0-9]{64}$/);
const version = z.int().positive();
const provider = z.enum(["local", "api", "chatgpt", "deepseek"]);
const ref = z.strictObject({ id, version });
const item = ref.extend({ label: z.string().min(1).max(640) });
const model = z
  .strictObject({
    provider,
    label: z.string(),
    model: z.string(),
    target: z.string(),
    ready: z.boolean(),
    metered: z.boolean(),
    reason: z.string(),
  })
  .refine(
    (m) =>
      m.metered === ["api", "deepseek"].includes(m.provider) &&
      (!m.ready || !!m.target),
  );
const skill = z.strictObject({
  skill: z.enum([
    "model-evaluation",
    "ai-products",
    "research-recall",
    "project-progress",
    "pm-practice",
    "open-technology",
  ]),
  version,
  draft_id: id.nullable(),
  draft_version: version.nullable(),
  enabled: z.boolean(),
  name: z.string().min(1),
  route: z.enum(["local", "specialist", "orca"]),
  scope: z.string(),
  fixed_question: z.string().min(1).max(720).nullable(),
});
const options = z
  .strictObject({
    schema_version: z.literal("companion.input.v1"),
    revision: digest,
    models: z.array(model).length(4),
    skills: z.array(skill).max(106),
    more_skills: z.boolean(),
  })
  .refine(
    (v) =>
      new Set(v.models.map((m) => m.provider)).size === 4 &&
      v.models[0].provider === "local" &&
      v.models[0].ready,
  );
const sources = z.strictObject({
  items: z.array(item).max(100),
  more: z.boolean(),
});
const upload = z.strictObject({
  id,
  filename: z.string(),
  size: version,
  expires_at: version,
});
const quote = z.strictObject({
  ref: z.string().regex(/^E[1-6]$/),
  text: z.string().min(1).max(640),
});
const preview = z.strictObject({
  id,
  binding: digest,
  expires_at: version,
  destination: model,
  quotes: z.array(quote).max(6),
  instruction: z.string(),
  partial: z.boolean(),
});
const response = z.strictObject({
  id,
  provider,
  model: z.string(),
  kind: z.enum([
    "general",
    "grounded",
    "insufficient",
    "local",
    "skill",
    "project",
    "research",
  ]),
  answer: z.string(),
  quotes: z.array(quote).max(6),
  partial: z.boolean(),
  lookup: lookupSchema.nullable(),
});
export type InputOptions = z.infer<typeof options>;
export type InputModel = z.infer<typeof model>;
export type InputItem = z.infer<typeof item>;
export type InputSkill = z.infer<typeof skill>;
export type InputFile = z.infer<typeof upload>;
export type InputPreview = z.infer<typeof preview>;
export type InputResponse = z.infer<typeof response>;
export type Draft = {
  revision: string;
  provider: InputModel["provider"];
  question: string;
  pin?: z.infer<typeof ref>;
  attachment?: string;
  project?: z.infer<typeof ref>;
  skill?: Pick<InputSkill, "skill" | "version" | "draft_id" | "draft_version">;
};

// Recognise mentions after Chinese text and punctuation, not inside an email.
export function canMention(before: string) {
  return !/[a-zA-Z0-9._%+@＠-]$/u.test(before);
}

const root = "desk/reading/companion/input";
export const readInputs = (s: AbortSignal) => call(root, options, s);
export const readSources = (which: "projects" | "pins", s: AbortSignal) =>
  call(root + "/" + which, sources, s);
export const releaseFile = (key: string) =>
  call(
    root + "/remove",
    z.strictObject({ removed: z.literal(true) }),
    undefined,
    "POST",
    { id: key, confirm: true },
  );

function check(ok: unknown): asserts ok {
  if (!ok) throw new ReadError("stale", 409);
}

export async function attachFile(file: File, signal: AbortSignal) {
  if (!file.size) throw new ReadError("empty", 422);
  if (file.size > 5 * 1024 * 1024) throw new ReadError("too_large", 413);
  if (!/\.(?:txt|md|markdown|pdf|docx)$/iu.test(file.name))
    throw new ReadError("unsafe_file", 422);
  const bytes = new Uint8Array(await file.arrayBuffer());
  try {
    signal.throwIfAborted();
    const parts = [];
    for (let i = 0; i < bytes.length; i += 8192)
      parts.push(String.fromCharCode(...bytes.subarray(i, i + 8192)));
    const result = await call(root + "/file", upload, signal, "POST", {
      filename: file.name,
      content: btoa(parts.join("")),
    });
    check(result.filename === file.name.normalize("NFC"));
    return result;
  } finally {
    bytes.fill(0);
  }
}

export async function prepare(
  draft: Draft,
  choice: InputModel,
  signal: AbortSignal,
) {
  check(
    validQuestion(draft.question) &&
      choice.ready &&
      choice.provider === draft.provider,
  );
  const plan = await call(root + "/preview", preview, signal, "POST", draft);
  verifyScope(draft, choice, plan);
  return plan;
}

function verifyScope(draft: Draft, choice: InputModel, plan: InputPreview) {
  const actual = plan.destination;
  check(
    choice.ready &&
      choice.provider === draft.provider &&
      actual.provider === choice.provider &&
      actual.model === choice.model &&
      actual.ready &&
      actual.target === choice.target &&
      actual.metered === choice.metered &&
      !!plan.instruction === !!draft.skill &&
      !!plan.quotes.length === !!(draft.pin || draft.attachment) &&
      plan.quotes.every((q, i) => q.ref === "E" + (i + 1)),
  );
}

// Enter can arrive before the debounced local preview. Resolve that exact
// draft now, without waiting for a second send or watching a later render.
// Only the server-bound selection can be dispatched. No destination fallback.
export async function sendDraft(
  draft: Draft,
  choice: InputModel,
  prepared: InputPreview | undefined,
  signal: AbortSignal,
) {
  const selection = prepared ?? (await prepare(draft, choice, signal));
  signal.throwIfAborted();
  verifyScope(draft, choice, selection);
  return submit(draft, selection, signal);
}

// The click or Enter submits only the materials selected above the input.
// Recheck on both sides. A failed or ambiguous request never causes an automatic retry.
export async function submit(
  draft: Draft,
  plan: InputPreview,
  signal: AbortSignal,
) {
  const { id, binding, expires_at, destination } = plan;
  check(
    draft.provider === destination.provider &&
      destination.ready &&
      validQuestion(draft.question),
  );
  const value = await call(root + "/send", response, signal, "POST", {
    id,
    binding,
    expires_at,
    draft,
    accept_metered: destination.metered,
    public_only: draft.provider !== "local",
    confirm: true,
  });
  check(
    value.id === id &&
      value.provider === draft.provider &&
      value.model === destination.model &&
      value.partial === plan.partial &&
      value.quotes.every((q) =>
        plan.quotes.some((p) => p.ref === q.ref && p.text === q.text),
      ) &&
      (value.kind === "research") === !!value.lookup &&
      (value.kind !== "grounded" || value.quotes.length > 0) &&
      (draft.provider === "local"
        ? ["research", "project", "skill", "local"]
        : plan.quotes.length
          ? ["grounded", "insufficient"]
          : ["general"]
      ).includes(value.kind),
  );
  return value;
}

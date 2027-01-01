import { z } from "zod";
import { call, ReadError } from "@/lib/client";
import {
  selectable,
  serviceFor,
  serviceName,
  taskFor,
  validCustomUrl,
  type ModelHub,
  type ServiceId,
} from "@/lib/model-hub";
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

/** A saved preference only names a candidate. No extra call until this
 * attachment's preview, question, service, task and price have been reviewed. */
export type OrderTask = "retrieval" | "rerank";
export type OrderPermit = {
  route: {
    task: OrderTask;
    service: ServiceId;
    model: string;
    target: string;
    revision: string;
  };
  title: string;
  source: string;
  binding: string;
};

export function canOrder(draft?: Draft, plan?: InputPreview) {
  return !!(
    draft?.provider === "api" &&
    draft.attachment &&
    !draft.project &&
    !draft.pin &&
    plan?.destination.provider === "api" &&
    plan.destination.ready &&
    plan.destination.metered &&
    plan.quotes.length >= 2 &&
    plan.quotes.length <= 6
  );
}
export function orderPermit(
  hub: ModelHub,
  task: OrderTask,
  draft: Draft,
  plan: InputPreview,
): OrderPermit {
  check((task === "retrieval" || task === "rerank") && canOrder(draft, plan));
  const selection = taskFor(hub, task);
  check(
    !selection.fallback &&
      selection.service !== "local" &&
      selectable(hub, selection),
  );
  const account = serviceFor(hub, selection.service);
  check(account.has_key && validCustomUrl(account.base_url));
  return {
    route: {
      task,
      service: account.id,
      model: selection.model,
      target: account.base_url,
      revision: hub.revision,
    },
    title: serviceName(hub, account.id),
    source: JSON.stringify(draft),
    binding: plan.binding,
  };
}
export function currentOrder(
  permit: OrderPermit,
  draft?: Draft,
  plan?: InputPreview,
) {
  return (
    canOrder(draft, plan) &&
    permit.source === JSON.stringify(draft) &&
    permit.binding === plan?.binding
  );
}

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
  permit?: OrderPermit,
) {
  if (permit) {
    check(prepared && currentOrder(permit, draft, prepared));
    verifyScope(draft, choice, prepared);
    const ordered = { ...draft, order: permit.route };
    // The server binds both destinations. A second local preview must have
    // exactly the same visible excerpts as the one the reader opted into.
    const selected = await prepare(ordered, choice, signal);
    signal.throwIfAborted();
    check(
      selected.partial === prepared.partial &&
        selected.instruction === prepared.instruction &&
        selected.quotes.length === prepared.quotes.length &&
        selected.quotes.every(
          (q, i) =>
            q.ref === prepared.quotes[i].ref &&
            q.text === prepared.quotes[i].text,
        ),
    );
    return dispatch(ordered, selected, signal, true);
  }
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
  return dispatch(draft, plan, signal, false);
}
async function dispatch(
  draft: Draft,
  plan: InputPreview,
  signal: AbortSignal,
  ordered: boolean,
) {
  const { id, binding, expires_at, destination } = plan;
  const hasOrder = "order" in draft;
  check(ordered === hasOrder && (!ordered || canOrder(draft, plan)));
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
    ...(ordered ? { accept_order_metered: true } : {}),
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

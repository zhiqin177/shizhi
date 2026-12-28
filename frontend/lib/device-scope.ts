import { z } from "zod";
import { call, ReadError } from "./client";
import { uid } from "./operations";
import type { Timeline } from "./project-reading";

const revision = z.int().positive();
const token = z.string().regex(/^[0-9a-f]{64}$/);
const field = (max: number, required = false) =>
  z
    .string()
    .refine((s) => (!required || s.trim().length > 0) && [...s].length <= max);
const day = z.iso.date().refine((s) => !s.startsWith("0000"));
export const logDay = z.union([
  day,
  z.string().refine((s) => {
    const parts = /^([0-9]{1,2}) ?月 ?([0-9]{1,2}) ?日$/.exec(s);
    return (
      !!parts &&
      day.safeParse(
        "2000-" + parts[1].padStart(2, "0") + "-" + parts[2].padStart(2, "0"),
      ).success
    );
  }),
]);

// These are the only fields the paired phone may read. In particular, a blank
// date must survive a round trip even when the source has a deadline.
export const progressCard = z.strictObject({
  alias: field(32, true),
  glyph: z.enum(["layers", "voice", "folder"]).optional(),
  stage: field(24),
  latest: field(140, true),
  next: field(120),
  updated: z.union([
    z.literal(""),
    z
      .string()
      .refine(
        (s) =>
          day.safeParse(s.slice(0, 10)).success &&
          /^T(?:[01]\d|2[0-3]):[0-5]\d$/.test(s.slice(10)),
      ),
  ]),
  due: z.union([z.literal(""), day]),
  history: z.array(z.tuple([logDay, field(64, true)])).max(5),
});
const options = z.object({
  public_news: z.boolean(),
  research: z.boolean(),
  projects: z.boolean(),
});
const source = { source_id: uid, source_version: revision };
const intro = z.int().nonnegative();
const summary = z.strictObject({
  ...source,
  id: uid,
  kind: z.enum(["research", "projects"]),
  summary: field(140, true),
});
export const scopeSchema = z
  .strictObject({
    schema_version: z.literal("phone.scope.v1"),
    ...options.shape,
    legacy: z.boolean(),
    version: revision,
    summaries: z.array(summary).max(20),
  })
  .refine((data) => data.summaries.every((s) => !data.legacy && data[s.kind]));
export const approvalsSchema = z.strictObject({
  schema_version: z.literal("phone.progress.v1"),
  version: revision,
  items: z
    .array(
      z.strictObject({
        ...source,
        id: uid,
        intro_version: intro,
        progress: progressCard,
      }),
    )
    .max(20),
});
const preview = { preview_id: token, replaces: z.boolean() };
export const summaryPreview = z.strictObject({
  schema_version: z.literal("phone.summary.preview.v1"),
  ...preview,
  title: z.enum(["研究摘要", "项目摘要"]),
  summary: field(140, true),
});
export const progressPreview = z.strictObject({
  schema_version: z.literal("phone.progress.preview.v1"),
  ...preview,
  progress: progressCard,
});
export type Options = z.infer<typeof options>;
export type ProgressCard = z.infer<typeof progressCard>;
export type Shared =
  z.infer<typeof summary> | z.infer<typeof approvalsSchema>["items"][number];
export type DeviceScope = z.infer<typeof scopeSchema> & {
  deviceId: string;
  items: z.infer<typeof approvalsSchema>["items"];
};
export type Source =
  | {
      kind: "research";
      id: string;
      version: number;
    }
  | {
      kind: "projects";
      id: string;
      version: number;
      intro_version: number;
      scope_versions: Timeline["scope_versions"];
    };

function check(valid: boolean): asserts valid {
  if (!valid) throw new ReadError("stale");
}

function base(id: string) {
  check(uid.safeParse(id).success);
  return "journal/phones/" + id + "/scope";
}

export async function getDeviceScope(
  deviceId: string,
  signal?: AbortSignal,
): Promise<DeviceScope> {
  const root = base(deviceId);
  const scope = await call(root, scopeSchema, signal);
  let items: DeviceScope["items"] = [];
  if (!scope.legacy && scope.projects) {
    const saved = await call(root + "/progress", approvalsSchema, signal);
    check(saved.version === scope.version);
    items = saved.items;
  }
  const rows: Shared[] = [...scope.summaries, ...items];
  const sources = new Set(
    rows.map((s) => ("kind" in s ? s.kind : "projects") + s.source_id),
  );
  check(
    rows.length <= 20 &&
      sources.size === rows.length &&
      new Set(rows.map((s) => s.id)).size === rows.length,
  );
  return { ...scope, deviceId, items };
}

function decision(scope: DeviceScope) {
  return { version: scope.version, confirm: true };
}

export async function saveOptions(scope: DeviceScope, choice: Options) {
  const selected = options.parse(choice);
  const keys = ["public_news", "research", "projects"] as const;
  const changed = keys.filter((key) => selected[key] !== scope[key]);
  // Switching off legacy access must never grant a new category in the same request.
  check(
    scope.legacy ? keys.every((key) => !selected[key]) : changed.length === 1,
  );
  const setting = scope.legacy ? "upgrade" : changed[0];
  const result = await call(
    base(scope.deviceId) + "/setting",
    scopeSchema,
    undefined,
    "PUT",
    {
      ...decision(scope),
      setting,
      enabled: setting === "upgrade" ? false : selected[setting],
    },
  );
  check(
    !result.legacy &&
      result.version === scope.version + 1 &&
      result.public_news === selected.public_news &&
      result.research === selected.research &&
      result.projects === selected.projects,
  );
}

export async function withdraw(scope: DeviceScope, id: string) {
  check(
    uid.safeParse(id).success &&
      [...scope.summaries, ...scope.items].some((s) => s.id === id),
  );
  const result = await call(
    base(scope.deviceId) + "/summaries/" + id,
    scopeSchema,
    undefined,
    "DELETE",
    decision(scope),
  );
  check(
    !result.legacy &&
      result.version > scope.version &&
      !result.summaries.some((s) => s.id === id),
  );
}

function matches(a: ProgressCard, b: ProgressCard) {
  return (
    a.alias === b.alias &&
    a.glyph === b.glyph &&
    a.stage === b.stage &&
    a.updated === b.updated &&
    a.next === b.next &&
    a.due === b.due &&
    a.latest === b.latest &&
    JSON.stringify(a.history) === JSON.stringify(b.history)
  );
}

// Build the request from the selected revisions, never from a whole project
// or library result. Confirmations use exactly the same immutable snapshot.
export async function previewCard(
  scope: DeviceScope,
  selected: Source,
  draft: string | ProgressCard,
) {
  check(
    !scope.legacy && scope[selected.kind] && uid.safeParse(selected.id).success,
  );
  const root = base(scope.deviceId);
  const shared = {
    version: scope.version,
    source_id: selected.id,
    source_version: selected.version,
    intro_version: selected.kind === "projects" ? selected.intro_version : 0,
  };
  const replaces =
    scope.summaries.some(
      (s) => s.kind === selected.kind && s.source_id === selected.id,
    ) ||
    (selected.kind === "projects" &&
      scope.items.some((s) => s.source_id === selected.id));
  if (typeof draft === "string") {
    const body = { ...shared, kind: selected.kind, summary: draft.trim() };
    const proof = await call(
      root + "/summaries/preview",
      summaryPreview,
      undefined,
      "POST",
      body,
    );
    check(
      proof.summary === body.summary &&
        proof.replaces === replaces &&
        proof.title ===
          (selected.kind === "projects" ? "项目摘要" : "研究摘要"),
    );
    return { kind: "summary" as const, deviceId: scope.deviceId, body, proof };
  }
  check(selected.kind === "projects");
  const body = {
    ...shared,
    scope_versions: {
      progress: selected.scope_versions.progress,
      due: selected.scope_versions.due,
    },
    progress: progressCard.parse(draft),
  };
  const proof = await call(
    root + "/progress/preview",
    progressPreview,
    undefined,
    "POST",
    body,
  );
  check(matches(proof.progress, body.progress) && proof.replaces === replaces);
  return { kind: "progress" as const, deviceId: scope.deviceId, body, proof };
}

export type Preview = Awaited<ReturnType<typeof previewCard>>;

export async function confirmCard(
  scope: DeviceScope,
  review: Preview,
  showDue: boolean,
) {
  check(
    review.deviceId === scope.deviceId &&
      review.body.version === scope.version &&
      !scope.legacy,
  );
  const root = base(scope.deviceId);
  const consent = { ...decision(scope), preview_id: review.proof.preview_id };
  if (review.kind === "summary") {
    const { body, proof } = review;
    check(scope[body.kind] && body.summary === proof.summary);
    const next = await call(
      root + "/summaries/confirm",
      scopeSchema,
      undefined,
      "POST",
      { ...body, ...consent },
    );
    check(
      !next.legacy &&
        next.version > scope.version &&
        next.summaries.some(
          (s) =>
            s.source_id === body.source_id &&
            s.source_version === body.source_version &&
            s.kind === body.kind &&
            s.summary === proof.summary,
        ),
    );
  } else {
    const { body, proof } = review;
    check(
      scope.projects &&
        matches(body.progress, proof.progress) &&
        (!proof.progress.due || showDue),
    );
    const next = await call(
      root + "/progress",
      approvalsSchema,
      undefined,
      "POST",
      { ...body, ...consent },
    );
    check(
      next.version > scope.version &&
        next.items.some(
          (s) =>
            s.source_id === body.source_id &&
            s.source_version === body.source_version &&
            s.intro_version === body.intro_version &&
            matches(s.progress, proof.progress),
        ),
    );
  }
}

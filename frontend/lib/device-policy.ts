// Owner desktop only. The reader never receives these handles, source labels or revisions.
import { z } from "zod";
import { projectsSchema, type ProgressCard } from "@/phone/progress/contract";
import { call, ReadError } from "./client";
import { uid } from "./operations";
import {
  deviceScopeSchema,
  readBoundScope,
  savedProgress,
} from "./reading-access";

const version = z.int().positive();
const token = z.string().regex(/^[0-9a-f]{64}$/);
const text = (limit: number) =>
  z.string().refine((v) => !!v.trim() && [...v].length <= limit);
const title = text(300);
const card = projectsSchema.shape.items.element;
const candidate = z.strictObject({
  id: uid,
  version,
  title,
  intro_version: z.int().nonnegative(),
  updated_at: z.int().nonnegative().max(253402300799999),
});
const candidates = z.strictObject({
  schema_version: z.literal("phone.candidates.v1"),
  version,
  kind: z.enum(["research", "projects", "public_news"]),
  offset: z.int().nonnegative(),
  more: z.boolean(),
  items: z.array(candidate).max(12),
});
const revisionPair = z.strictObject({ progress: token, due: token });
const selection = z.strictObject({
  schema_version: z.literal("phone.progress.selection.v1"),
  version,
  source_id: uid,
  source_version: version,
  intro_version: z.int().nonnegative(),
  scope_versions: revisionPair,
});
const preview = { preview_id: token, replaces: z.boolean() };
const summaryPreview = z.strictObject({
  schema_version: z.literal("phone.summary.preview.v1"),
  ...preview,
  title: z.enum(["研究摘要", "项目摘要"]),
  summary: text(140),
});
const progressPreview = z.strictObject({
  schema_version: z.literal("phone.progress.preview.v1"),
  ...preview,
  progress: card,
});
const copySlot = z.union([
  z.strictObject({ article_id: uid, article_version: version, title }),
  z.strictObject({
    article_id: uid,
    article_version: z.null(),
    title: z.null(),
  }),
]);
const copies = z.strictObject({
  schema_version: z.literal("phone.copies.v1"),
  version,
  items: z.array(copySlot).max(20),
});
const copyPreview = z.strictObject({
  schema_version: z.literal("phone.copy.preview.v1"),
  ...preview,
  version,
  article_id: uid,
  article_version: version,
  title,
  text: text(8192),
  approved: z.boolean(),
});
const copyResult = z.strictObject({
  schema_version: z.literal("phone.copy.result.v1"),
  version,
  article_id: uid,
  approved: z.boolean(),
});

export type Candidate = z.infer<typeof candidate>;
export type Setting = z.infer<typeof candidates>["kind"];
export type Mode = Setting | "progress";
export type DevicePolicy = Awaited<ReturnType<typeof readPolicy>>;
export type CopyTarget = { id: string; version: number; title: string };
export type Revisions = z.infer<typeof revisionPair>;
export type Slot =
  | DevicePolicy["summaries"][number]
  | DevicePolicy["progress"][number]
  | DevicePolicy["copies"][number];

function check(valid: boolean): asserts valid {
  if (!valid) throw new ReadError("stale", 409);
}
function path(phoneId: string) {
  check(uid.safeParse(phoneId).success);
  return "journal/phones/" + phoneId + "/scope";
}
function enabled(scope: DevicePolicy, key: Setting) {
  check(!scope.legacy && scope[key]);
}
function decision(scope: DevicePolicy) {
  return { version: scope.version, confirm: true };
}

export async function readPolicy(phoneId: string, signal: AbortSignal) {
  const scope = await readBoundScope(phoneId, signal);
  const saved =
    !scope.legacy && scope.public_news
      ? await call(path(phoneId) + "/copies", copies, signal)
      : null;
  if (saved) {
    check(
      saved.version === scope.version &&
        new Set(saved.items.map((i) => i.article_id)).size ===
          saved.items.length,
    );
  }
  return { ...scope, copies: saved?.items ?? [] };
}

export async function changeSetting(
  scope: DevicePolicy,
  setting: Setting | "upgrade",
) {
  check(scope.legacy === (setting === "upgrade"));
  const next = setting === "upgrade" ? false : !scope[setting];
  const saved = await call(
    path(scope.phoneId) + "/setting",
    deviceScopeSchema,
    undefined,
    "PUT",
    {
      ...decision(scope),
      setting,
      enabled: next,
    },
  );
  check(!saved.legacy && saved.version === scope.version + 1);
  for (const key of ["research", "projects", "public_news"] as const) {
    check(
      saved[key] ===
        (setting === "upgrade" ? false : key === setting ? next : scope[key]),
    );
  }
}

export async function readCandidates(
  scope: DevicePolicy,
  kind: Setting,
  query: string,
  offset: number,
  signal: AbortSignal,
) {
  enabled(scope, kind);
  const page = await call(
    path(scope.phoneId) + "/candidates",
    candidates,
    signal,
    "POST",
    {
      kind,
      query,
      offset,
      version: scope.version,
    },
  );
  check(
    page.kind === kind &&
      page.version === scope.version &&
      page.offset === offset &&
      page.items.every((i) => kind === "projects" || i.intro_version === 0) &&
      new Set(page.items.map((i) => i.id)).size === page.items.length,
  );
  return page;
}
function source(scope: DevicePolicy, item: Candidate) {
  return {
    version: scope.version,
    source_id: item.id,
    source_version: item.version,
    intro_version: item.intro_version,
  };
}
export async function readRevisions(
  scope: DevicePolicy,
  item: Candidate,
  signal: AbortSignal,
) {
  enabled(scope, "projects");
  const request = source(scope, item);
  const result = await call(
    path(scope.phoneId) + "/progress/versions",
    selection,
    signal,
    "POST",
    request,
  );
  check(
    result.version === scope.version &&
      result.source_id === item.id &&
      result.source_version === item.version &&
      result.intro_version === item.intro_version,
  );
  return result.scope_versions;
}

export function existing(scope: DevicePolicy, mode: Mode, id: string) {
  if (mode === "public_news")
    return scope.copies.find((i) => i.article_id === id);
  const kind = mode === "research" ? "research" : "projects";
  return (
    scope.summaries.find((i) => i.kind === kind && i.source_id === id) ??
    (kind === "projects"
      ? scope.progress.find((i) => i.source_id === id)
      : undefined)
  );
}

// Return a closure over the checked, exact draft. Editing unmounts or drops this
// review, so a later click cannot silently re-preview, retarget, or merge fields.
export async function reviewSummary(
  scope: DevicePolicy,
  kind: "research" | "projects",
  item: Candidate,
  summary: string,
) {
  enabled(scope, kind);
  const request = { ...source(scope, item), kind, summary };
  const url = path(scope.phoneId) + "/summaries";
  const result = await call(
    url + "/preview",
    summaryPreview,
    undefined,
    "POST",
    request,
  );
  check(
    result.summary === summary &&
      result.title === (kind === "research" ? "研究摘要" : "项目摘要") &&
      result.replaces === !!existing(scope, kind, item.id),
  );
  return {
    ...result,
    confirm: async () => {
      const saved = await call(
        url + "/confirm",
        deviceScopeSchema,
        undefined,
        "POST",
        {
          ...request,
          confirm: true,
          preview_id: result.preview_id,
        },
      );
      check(
        saved.version === scope.version + 1 &&
          !saved.legacy &&
          saved[kind] &&
          saved.summaries.some(
            (i) =>
              i.kind === kind &&
              i.source_id === item.id &&
              i.source_version === item.version &&
              i.summary === summary,
          ),
      );
    },
  };
}

export async function reviewProgress(
  scope: DevicePolicy,
  item: Candidate,
  versions: Revisions,
  progress: ProgressCard,
) {
  enabled(scope, "projects");
  const request = {
    ...source(scope, item),
    scope_versions: revisionPair.parse(versions),
    progress: card.parse(progress),
  };
  const url = path(scope.phoneId) + "/progress";
  const result = await call(
    url + "/preview",
    progressPreview,
    undefined,
    "POST",
    request,
  );
  check(
    JSON.stringify(result.progress) === JSON.stringify(request.progress) &&
      result.replaces === !!existing(scope, "progress", item.id),
  );
  return {
    ...result,
    confirm: async () => {
      const saved = await call(url, savedProgress, undefined, "POST", {
        ...request,
        confirm: true,
        preview_id: result.preview_id,
      });
      check(
        saved.version === scope.version + 1 &&
          saved.items.some(
            (i) =>
              i.source_id === item.id &&
              i.source_version === item.version &&
              i.intro_version === item.intro_version &&
              JSON.stringify(i.progress) === JSON.stringify(request.progress),
          ),
      );
    },
  };
}

export async function reviewCopy(
  scope: DevicePolicy,
  item: CopyTarget,
  signal: AbortSignal,
) {
  enabled(scope, "public_news");
  const request = {
    version: scope.version,
    article_id: item.id,
    article_version: item.version,
  };
  const url = path(scope.phoneId) + "/copies";
  const result = await call(
    url + "/preview",
    copyPreview,
    signal,
    "POST",
    request,
  );
  const old = scope.copies.find((i) => i.article_id === item.id);
  check(
    result.version === scope.version &&
      result.article_id === item.id &&
      result.article_version === item.version &&
      result.title === item.title &&
      result.approved === !!old?.title &&
      result.replaces === (old?.title === null),
  );
  return {
    ...result,
    confirm: async () => {
      check(!result.approved);
      const saved = await call(url, copyResult, undefined, "POST", {
        ...request,
        confirm: true,
        preview_id: result.preview_id,
      });
      check(
        saved.article_id === item.id &&
          saved.version === scope.version + 1 &&
          saved.approved,
      );
    },
  };
}

export async function withdraw(scope: DevicePolicy, slot: Slot) {
  if ("article_id" in slot) {
    enabled(scope, "public_news");
    check(scope.copies.some((i) => i.article_id === slot.article_id));
    const saved = await call(
      path(scope.phoneId) + "/copies/" + slot.article_id,
      copyResult,
      undefined,
      "DELETE",
      decision(scope),
    );
    check(
      !saved.approved &&
        saved.article_id === slot.article_id &&
        saved.version === scope.version + 1,
    );
    return;
  }
  enabled(scope, "kind" in slot ? slot.kind : "projects");
  check([...scope.summaries, ...scope.progress].some((i) => i.id === slot.id));
  const saved = await call(
    path(scope.phoneId) + "/summaries/" + slot.id,
    deviceScopeSchema,
    undefined,
    "DELETE",
    decision(scope),
  );
  check(
    saved.version === scope.version + 1 &&
      !saved.legacy &&
      !saved.summaries.some((i) => i.id === slot.id),
  );
}

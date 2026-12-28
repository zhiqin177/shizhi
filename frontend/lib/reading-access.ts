// The permissions overview only projects saved grants. No paths, source
// contents, pairing URLs or approval tokens are kept in the snapshot.
import { z } from "zod";
import { projectsSchema } from "@/phone/progress/contract";
import { call, ReadError } from "./client";
import { devicesSchema } from "./journal";
import { discoveryView, read, source, uid } from "./operations";
import { permissions } from "./read-preferences";
import { samePlan } from "./source-plan";
import { profile, toolKinds } from "./tool-access";

const version = z.int().positive();
const classification = z.array(
  z.object({
    id: uid,
    kind: source.shape.kind,
    version,
    enabled: z.boolean(),
    profile_access: source.shape.profile_access,
    project_id: source.shape.project_id.optional(),
    schedule: source.shape.schedule,
    recent: source.shape.recent.optional(),
  }),
);
function check(ok: boolean) {
  if (!ok) throw new ReadError("stale", 409);
}
function category(kind: z.infer<typeof source>["kind"]) {
  if (kind === "progress_file" || kind === "progress_drop") return "progress";
  if (["reports", "grok_daily", "grok_file", "grok_folder"].includes(kind))
    return "reports";
  return "research";
}

export async function readAccess(signal: AbortSignal) {
  const [groups, apps, origins] = await Promise.all([
    read("reading/space/permissions", permissions, signal),
    read("discovery/profiles", z.array(profile), signal),
    read("sources", classification, signal),
  ]);
  const rights = [
    ...groups.allowed.map((r) => ({ ...r, allowed: true })),
    ...groups.blocked.map((r) => ({ ...r, allowed: false })),
  ];
  const rows = new Map(rights.map((r) => [r.key, r]));
  const kinds = new Map(origins.map((r) => ["source." + r.id, r]));
  const profiles = new Map(
    apps.map((p) => [
      p.source_id ? "source." + p.source_id : "profile." + p.id,
      p,
    ]),
  );
  check(
    rows.size === rights.length &&
      kinds.size === origins.length &&
      profiles.size === apps.length,
  );
  // The three reads can straddle a permission change. Never mix two grants.
  for (const [key, app] of profiles) {
    const src = kinds.get(key);
    check(
      rows.get(key)?.allowed === app.readable &&
        (!app.readable ||
          (src?.version === app.source_version &&
            src.enabled === app.collecting &&
            src.kind === toolKinds[app.purpose] &&
            src.profile_access === "granted" &&
            src.project_id === app.project_id &&
            samePlan(src.schedule, app.schedule) &&
            (!src.recent || src.recent.source_id === app.source_id))),
    );
  }
  const sources = rights
    .filter((p) => /^(?:profile|source)\./.test(p.key))
    .map((p) => {
      const app = profiles.get(p.key);
      const src = kinds.get(p.key);
      check(!!app || (!!src && src.enabled === p.allowed));
      return {
        ...p,
        purpose: app?.purpose ?? (src ? category(src.kind) : undefined),
        detail: app?.scope,
      };
    });
  const tools = apps.map((tool) => ({
    tool,
    recent: tool.source_id
      ? kinds.get("source." + tool.source_id)?.recent
      : null,
  }));
  return { rights, sources, tools };
}
export type Access = Awaited<ReturnType<typeof readAccess>>;

// This reads the last saved location groups. It never calls scan or rescan.
export function readDiscovery(signal: AbortSignal) {
  return read(
    "discovery",
    discoveryView.transform(({ scan_enabled, scan_locations }) => ({
      scan_enabled,
      scan_locations,
    })),
    signal,
  );
}

const shared = z.strictObject({
  id: uid,
  source_id: uid,
  source_version: version,
  kind: z.enum(["research", "projects"]),
  summary: z
    .string()
    .min(1)
    .refine((s) => [...s].length <= 140 && !!s.trim()),
});
export const deviceScopeSchema = z
  .strictObject({
    schema_version: z.literal("phone.scope.v1"),
    version,
    legacy: z.boolean(),
    public_news: z.boolean(),
    research: z.boolean(),
    projects: z.boolean(),
    summaries: z.array(shared).max(20),
  })
  .refine((s) => s.summaries.every((item) => !s.legacy && s[item.kind]));
export const savedProgress = z.strictObject({
  schema_version: z.literal("phone.progress.v1"),
  version,
  items: z
    .array(
      z.strictObject({
        id: uid,
        source_id: uid,
        source_version: version,
        intro_version: z.int().nonnegative(),
        progress: projectsSchema.shape.items.element,
      }),
    )
    .max(20),
});

export async function readDevices(signal: AbortSignal) {
  const { mode, devices } = await call("journal/phones", devicesSchema, signal);
  check(
    new Set(devices.map((d) => d.id)).size === devices.length &&
      devices.every((d) => (d.revoked_at !== null) === (d.state === "revoked")),
  );
  return { mode, devices };
}

export async function readBoundScope(phoneId: string, signal: AbortSignal) {
  check(uid.safeParse(phoneId).success);
  const path = "journal/phones/" + phoneId + "/scope";
  const s = await call(path, deviceScopeSchema, signal);
  const saved =
    !s.legacy && s.projects
      ? await call(path + "/progress", savedProgress, signal)
      : null;
  if (saved) check(saved.version === s.version);
  const items = saved?.items ?? [];
  const combined = [...s.summaries, ...items];
  check(
    combined.length <= 20 &&
      new Set(combined.map((item) => item.id)).size === combined.length &&
      new Set(
        combined.map(
          (item) => ("kind" in item ? item.kind : "projects") + item.source_id,
        ),
      ).size === combined.length &&
      new Set(items.map((item) => item.progress.alias)).size === items.length,
  );
  return { ...s, progress: items, phoneId };
}

export async function readScope(phoneId: string, signal: AbortSignal) {
  const s = await readBoundScope(phoneId, signal);
  return {
    legacy: s.legacy,
    publicNews: s.public_news,
    research: s.research,
    projects: s.projects,
    summaries: s.summaries.map(({ id, kind, summary }) => ({
      id,
      kind,
      summary,
    })),
    progress: s.progress.map((item) => item.progress),
  };
}
export type DeviceView = Awaited<ReturnType<typeof readScope>>;

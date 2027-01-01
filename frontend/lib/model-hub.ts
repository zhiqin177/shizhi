import { z } from "zod";
import { ReadError } from "./client";
import { read, write } from "./operations";
import { endpoint, validModel } from "./settings-connection";

const route = "settings/model-hub";
// Only existing configurations can have a legacy id. New connections are
// independent even when two users' accounts share a host and catalog.
const idPattern = /^s_[0-9a-f]{32}$/;
export const serviceLimit = 32;
export function newServiceId(): ServiceId {
  return `s_${crypto.randomUUID().replaceAll("-", "")}`;
}
export const purposes = [
  "chat",
  "text",
  "vision",
  "retrieval",
  "rerank",
  "voice_input",
  "voice_output",
] as const;
export type ServiceId =
  `s_${string}` | "aihubmix" | "bailian" | "ark" | "custom";
export type Purpose = (typeof purposes)[number];
export type Selection = {
  task: Purpose;
  service: ServiceId | "local";
  model: string;
};
export type ModelDraft = Partial<Record<Purpose, Selection>>;
export type Manual = { id: string; task: Purpose };

export const service = z.custom<ServiceId>(
  (id) =>
    typeof id === "string" &&
    (idPattern.test(id) || /^(?:aihubmix|bailian|ark|custom)$/.test(id)),
);
const purpose = z.enum(purposes);
const version = z.string().regex(/^[0-9a-f]{32}$/);
const ticket = z.string().regex(/^[0-9a-f]{64}$/);
const unique = (values: string[]) => new Set(values).size === values.length;
const tasks = z.array(purpose).max(purposes.length).refine(unique);
const identifier = z.string().regex(validModel);
const model = z
  .strictObject({
    id: identifier,
    tasks,
    verified: tasks,
    denied: tasks,
    manual: z.boolean(),
    extra: tasks.default([]),
  })
  .refine(
    (item) =>
      item.verified.every(
        (t) => item.tasks.includes(t) && !item.denied.includes(t),
      ) &&
      item.denied.every((t) => item.tasks.includes(t)) &&
      item.extra.every((t) => item.tasks.includes(t)),
  );
const directory = z
  .array(model)
  .max(4160)
  .refine((rows) => unique(rows.map((m) => m.id)));
export const serviceRecord = z
  .strictObject({
    id: service,
    name: z.string().min(1).max(384),
    base_url: z.string().max(384),
    has_key: z.boolean(),
    enabled: z.boolean(),
    models: directory,
  })
  .refine((s) => (!s.enabled || s.has_key) && (!s.has_key || !!s.base_url));
const local = z.strictObject({
  id: identifier,
  label: z.string().min(1),
  selectable: z.boolean(),
});
const assignment = z.strictObject({
  task: purpose,
  service: z.union([z.literal("local"), service]),
  model: identifier,
  local_options: z
    .array(local)
    .min(1)
    .refine((rows) => unique(rows.map((r) => r.id))),
  fallback: z.boolean(),
});
export type HubModel = z.infer<typeof model>;
export type HubService = z.infer<typeof serviceRecord>;
export type HubTask = z.infer<typeof assignment>;
const snapshot = z.strictObject({
  schema_version: z.literal("model.hub.v1"),
  revision: version,
  config_revision: version,
  metered_allowed: z.boolean(),
  services: z.array(serviceRecord).max(serviceLimit),
  tasks: z.array(assignment).length(purposes.length),
});
export type ModelHub = z.infer<typeof snapshot>;
const catalog = z.strictObject({
  schema_version: z.literal("model.catalog.v1"),
  revision: version,
  service,
  models: directory.refine(
    (rows) =>
      rows.length > 0 &&
      rows.length <= 4096 &&
      rows.every((row) => !row.manual),
  ),
  ticket,
});
export type ModelCatalog = z.infer<typeof catalog>;

function stale(): never {
  throw new ReadError("stale", 409);
}
export function serviceFor(hub: ModelHub, id: ServiceId) {
  return hub.services.find((s) => s.id === id) ?? stale();
}
export function serviceName(hub: ModelHub, id: ServiceId) {
  const current = serviceFor(hub, id);
  const peers = hub.services.filter((item) => item.name === current.name);
  if (peers.length < 2) return current.name;
  // Keep duplicate labels distinct even if the shortest suffix collides.
  let n = 5;
  while (
    n < id.length &&
    peers.some((s) => s.id !== id && s.id.slice(-n) === id.slice(-n))
  )
    n++;
  return current.name + " · " + id.slice(-n);
}
export function editingService(hub: ModelHub, id: ServiceId): HubService {
  const current = hub.services.find((s) => s.id === id);
  if (current) return current;
  if (!idPattern.test(id) || hub.services.length >= serviceLimit) stale();
  return {
    id,
    name: "",
    base_url: "",
    has_key: false,
    enabled: false,
    models: [],
  };
}
export function taskFor(hub: ModelHub, task: Purpose) {
  return hub.tasks.find((t) => t.task === task) ?? stale();
}
export function statusFor(
  model: HubModel,
  task: Purpose,
): "verified" | "denied" | "pending" | "unavailable" {
  if (!model.tasks.includes(task)) return "unavailable";
  if (model.denied.includes(task)) return "denied";
  return model.verified.includes(task) ? "verified" : "pending";
}
export function sameSelection(a: Selection, b: Selection) {
  return a.task === b.task && a.service === b.service && a.model === b.model;
}
export function selectable(hub: ModelHub, item: Selection) {
  if (item.service === "local")
    return taskFor(hub, item.task).local_options.some(
      (x) => x.id === item.model && x.selectable,
    );
  const s = hub.services.find((x) => x.id === item.service);
  return (
    hub.metered_allowed &&
    !!s?.enabled &&
    s.models.some(
      (m) => m.id === item.model && statusFor(m, item.task) === "verified",
    )
  );
}

// The model id alone is not an authorization. A catalog containing the same id under
// two providers or two tasks must never confer verification across that boundary.
const hubSchema = snapshot.refine(
  (hub) =>
    unique(hub.services.map((s) => s.id)) &&
    unique(hub.tasks.map((t) => t.task)) &&
    hub.tasks.every(
      (row) =>
        selectable(hub, row) && (!row.fallback || row.service === "local"),
    ),
);
export function readHub(signal: AbortSignal) {
  return read(route, hubSchema, signal);
}
export function localDraft(hub: ModelHub): ModelDraft {
  const next: ModelDraft = {};
  for (const { task, local_options } of hub.tasks) {
    if (!local_options[0].selectable) stale();
    next[task] = { task, service: "local", model: local_options[0].id };
  }
  return next;
}
export function changes(hub: ModelHub, draft: ModelDraft): Selection[] {
  const items: Selection[] = [];
  for (const row of hub.tasks) {
    const item = draft[row.task];
    if (!item) continue;
    if (item.task !== row.task || !selectable(hub, item)) stale();
    if (!row.fallback && sameSelection(item, row)) continue;
    items.push({ task: row.task, service: item.service, model: item.model });
  }
  return items;
}
export function keepValid(hub: ModelHub, draft: ModelDraft): ModelDraft {
  const next: ModelDraft = {};
  for (const choice of Object.values(draft)) {
    if (choice && selectable(hub, choice)) next[choice.task] = choice;
  }
  return next;
}
export async function saveChoices(hub: ModelHub, draft: ModelDraft) {
  const items = changes(hub, draft);
  if (!items.length) stale();
  const next = await write(route + "/choices", hubSchema, "PUT", {
    revision: hub.revision,
    confirm: true,
    items,
  });
  if (
    next.revision === hub.revision ||
    next.metered_allowed !== hub.metered_allowed
  )
    stale();
  for (const row of hub.tasks) {
    const pick = items.find((item) => item.task === row.task);
    const reply = taskFor(next, row.task);
    if (!sameSelection(reply, pick ?? row) || (pick && reply.fallback)) stale();
  }
  return next;
}

export function matches(query: string, ...parts: string[]) {
  const normalize = (value: string) =>
    value
      .normalize("NFKC")
      .toLowerCase()
      .replace(/[\s._/:+-]+/g, "");
  return query
    .trim()
    .split(/\s+/)
    .every((term) =>
      parts.some((part) => normalize(part).includes(normalize(term))),
    );
}
export function forPurpose(hub: ModelHub, task: Purpose, query = "") {
  return hub.services.flatMap((provider) => {
    if (!provider.enabled) return [];
    const { id } = provider;
    const name = serviceName(hub, id);
    return provider.models.flatMap((model) => {
      const status = statusFor(model, task);
      if (
        status === "unavailable" ||
        !matches(query, name, provider.base_url, model.id)
      )
        return [];
      return [{ service: id, name, task, model: model.id, status }];
    });
  });
}

export type Remote = Omit<Selection, "service"> & { service: ServiceId };
export async function verifyChoice(hub: ModelHub, item: Remote) {
  if (!hub.metered_allowed) throw new ReadError("probe_confirmation", 403);
  const provider = serviceFor(hub, item.service);
  const target = provider.models.find((m) => m.id === item.model);
  if (
    !provider.enabled ||
    !target ||
    !target.tasks.includes(item.task) ||
    target.verified.includes(item.task)
  )
    throw new ReadError("model_not_ready", 409);
  const next = await write(route + "/verify", hubSchema, "POST", {
    revision: hub.revision,
    confirm: true,
    request_id: crypto.randomUUID().replaceAll("-", ""),
    accept_metered: true,
    service: item.service,
    model: item.model,
    task: item.task,
  });
  const updated = serviceFor(next, item.service);
  const model = updated.models.find((m) => m.id === item.model);
  if (
    next.revision === hub.revision ||
    !updated.enabled ||
    updated.base_url !== provider.base_url ||
    !model ||
    (!model.denied.includes(item.task) &&
      !model.verified.includes(item.task)) ||
    next.metered_allowed !== hub.metered_allowed ||
    hub.tasks.some((row) => !sameSelection(row, taskFor(next, row.task)))
  )
    stale();
  return next;
}

export type Connection = {
  name?: string;
  base_url: string;
  api_key: string;
  enabled: boolean;
};
export function matchesStored(s: HubService, draft: Connection) {
  return s.has_key && !!s.base_url && s.base_url === endpoint(draft.base_url);
}
export function manualModels(s: HubService): Manual[] {
  return s.models.flatMap((m) =>
    (m.manual ? m.tasks : m.extra).map((task) => ({ id: m.id, task })),
  );
}
// The draft previews extra tasks, but can only display verification returned
// for this exact saved task on this exact service. The server rechecks it.
export function directoryDraft(
  rows: HubModel[],
  manual: Manual[],
  original: HubModel[],
) {
  const items = new Map<string, HubModel>();
  for (const record of rows) {
    if (record.manual) continue;
    const tasks = record.tasks.filter((t) => !record.extra.includes(t));
    items.set(record.id, {
      ...record,
      tasks,
      extra: [],
      verified: record.verified.filter((t) => tasks.includes(t)),
      denied: record.denied.filter((t) => tasks.includes(t)),
    });
  }
  for (const row of manual) {
    const item =
      items.get(row.id) ??
      ({
        id: row.id,
        tasks: [],
        manual: true,
        extra: [],
        verified: [],
        denied: [],
      } as HubModel);
    if (item.tasks.includes(row.task)) continue;
    const previous = original.find((m) => m.id === row.id);
    items.set(row.id, {
      ...item,
      tasks: [...item.tasks, row.task],
      extra: item.manual ? [] : [...item.extra, row.task],
      verified: previous?.verified.includes(row.task)
        ? [...item.verified, row.task]
        : item.verified,
      denied: previous?.denied.includes(row.task)
        ? [...item.denied, row.task]
        : item.denied,
    });
  }
  return items;
}
export function validCustomUrl(base: string) {
  if (
    !/^https:\/\/[a-z\d-]+(?:\.[a-z\d-]+)*\.[a-z]{2,63}(?::\d+)?(?:\/[\w.~-]+)*$/i.test(
      base,
    ) ||
    /\/\.{1,2}(?:\/|$)/.test(base) ||
    base.length > 384 ||
    !URL.canParse(base)
  )
    return false;
  const u = new URL(base);
  return (
    u.port !== "0" &&
    !u.hostname
      .split(".")
      .some(
        (part) =>
          part.length > 63 || part.startsWith("-") || part.endsWith("-"),
      ) &&
    !/\.(?:local|lan|internal|localhost|home|arpa)$/i.test(u.hostname)
  );
}
function connectionFields(hub: ModelHub, id: ServiceId, draft: Connection) {
  const provider = editingService(hub, id);
  const name = draft.name?.trim() ?? provider.name;
  if (name && !/^[\u4e00-\u9fffA-Za-z0-9 ._+()（）·-]{1,48}$/u.test(name))
    throw new ReadError("invalid_input", 422);
  const base_url = endpoint(draft.base_url);
  if (!validCustomUrl(base_url)) throw new ReadError("invalid_endpoint", 422);
  const api_key = draft.api_key.trim();
  if (api_key && (!/^[!-~]{5,1024}$/.test(api_key) || /["'\\]/.test(api_key)))
    throw new ReadError("invalid_input", 422);
  if (!api_key && !matchesStored(provider, draft))
    throw new ReadError("key_required", 422);
  if (
    (api_key && (base_url.includes(api_key) || name.includes(api_key))) ||
    /^sk-[a-z0-9_-]{8,}/i.test(name)
  )
    throw new ReadError("secret_in_metadata", 422);
  return {
    revision: hub.revision,
    service: id,
    name,
    base_url,
    api_key,
    confirm: true,
  };
}
export async function readDirectory(
  hub: ModelHub,
  id: ServiceId,
  draft: Connection,
) {
  const body = connectionFields(hub, id, draft);
  const next = await write(route + "/catalog", catalog, "POST", body);
  if (
    next.service !== id ||
    next.revision !== hub.revision ||
    (body.api_key && next.models.some((m) => m.id.includes(body.api_key)))
  )
    stale();
  return next;
}

export type ServiceChange = {
  id: ServiceId;
  draft: Connection;
  listing?: ModelCatalog;
  manual?: Manual[];
  clear?: boolean;
};

export async function storeService(hub: ModelHub, change: ServiceChange) {
  const { id, draft, listing, manual, clear = false } = change;
  const s = editingService(hub, id);
  const connection = clear
    ? {
        revision: hub.revision,
        confirm: true,
        service: id,
        name: "",
        base_url: s.base_url,
        api_key: "",
      }
    : connectionFields(hub, id, draft);
  if (clear && !s.has_key) stale();
  if (!clear) {
    if (
      listing &&
      (listing.service !== id || listing.revision !== hub.revision)
    )
      stale();
    if (
      manual &&
      (manual.length > 64 ||
        !unique(manual.map((m) => m.id + ":" + m.task)) ||
        manual.some(
          (m) => !validModel.test(m.id) || !purposes.includes(m.task),
        ))
    )
      throw new ReadError("invalid_input", 422);
    if (
      connection.api_key &&
      manual?.some((m) => m.id.includes(connection.api_key))
    )
      throw new ReadError("secret_in_metadata", 422);
    if (
      (!matchesStored(s, draft) ||
        connection.api_key ||
        (draft.enabled && !s.enabled && !s.models.length)) &&
      !listing &&
      !manual?.length
    )
      throw new ReadError("model_not_ready", 409);
  }
  const next = await write(route + "/service", hubSchema, "PUT", {
    ...connection,
    enabled: !clear && draft.enabled,
    clear,
    ...(!clear && listing ? { ticket: listing.ticket } : {}),
    ...(!clear && manual
      ? { manual: manual.map(({ id, task }) => ({ id, task })) }
      : {}),
  });
  const saved = next.services.find((item) => item.id === id);
  const otherIds = (state: ModelHub) =>
    state.services
      .filter((s) => s.id !== id)
      .map((s) => s.id)
      .sort()
      .join(",");
  if (otherIds(hub) !== otherIds(next)) stale();
  for (const before of hub.tasks) {
    const after = taskFor(next, before.task);
    // Saving a service must never switch a task to another cloud.
    if (after.service !== "local" && !sameSelection(before, after)) stale();
    if (
      before.service !== "local" &&
      before.service !== id &&
      !sameSelection(before, after)
    )
      stale();
    if (
      before.service === id &&
      after.service === "local" &&
      after.model !== after.local_options[0].id
    )
      stale();
  }
  if (
    next.revision === hub.revision ||
    next.metered_allowed !== hub.metered_allowed ||
    (clear
      ? !!saved
      : !saved?.has_key ||
        (!!connection.name && saved.name !== connection.name) ||
        saved.enabled !== draft.enabled ||
        saved.base_url !==
          new URL(connection.base_url).toString().replace(/\/$/, ""))
  )
    stale();
  return next;
}

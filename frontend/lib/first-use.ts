import { ReadError } from "./client";
import {
  connection,
  decision,
  discoveryView,
  pending,
  run,
  write,
  byId,
  type Candidate,
  type DiscoveryView,
  type Run,
  type ScanLocation,
  type Source,
} from "./operations";
import { sameLocations } from "./scan-locations";

export type FileChoice = {
  app: string;
  mode: "ai_file" | "ai_folder";
  name?: string;
  location: string;
};
export type Choice = { app: string; mode: "native" } | FileChoice;
export type Receipt = Source & { recent: Run };

export const places: { key: ScanLocation; title: string }[] = [
  { key: "system", title: "所有用户的应用程序" },
  { key: "personal", title: "我的应用程序" },
  { key: "commands", title: "常用命令行工具" },
];

function stale(): never {
  throw new ReadError("stale", 409);
}
export async function scanApps(view: DiscoveryView, locations: ScanLocation[]) {
  if (!locations.length || new Set(locations).size !== locations.length)
    stale();
  const rescan =
    view.scan_enabled && sameLocations(view.scan_locations, locations);
  const next = rescan
    ? await write("discovery/rescan", discoveryView, "POST", decision(view))
    : await write("discovery/scan", discoveryView, "PUT", {
        ...decision(view),
        enabled: true,
        locations,
      });
  if (
    next.version !== view.version + 1 ||
    !next.scanned_at ||
    !next.scan_enabled ||
    !sameLocations(locations, next.scan_locations)
  )
    stale();
  return next;
}

export async function skipIntro(view: DiscoveryView) {
  if (view.dismissed) return;
  const next = await write("discovery", discoveryView, "PATCH", decision(view));
  if (
    !next.dismissed ||
    next.scan_enabled !== view.scan_enabled ||
    !sameLocations(next.scan_locations, view.scan_locations) ||
    next.version !== view.version + (view.scanned_at ? 0 : 1)
  )
    stale();
}

export function scopeFor(app: Candidate) {
  // The old daily description also advertises the default recurring time.
  return app.native === "grok_daily"
    ? "只读取本机日报，不含普通聊天。"
    : app.scope;
}

export function inventory(view: DiscoveryView, grants: Source[], term = "") {
  const query = term.trim().toLocaleLowerCase();
  const apps = view.scan_enabled && view.scanned_at ? view.apps : [];
  const available = apps.filter(
    (a) => a.native && !grants.some((s) => s.kind === a.native),
  );
  const files = apps.filter((a) => !a.native);
  const matches = (a: Candidate) =>
    [a.title, a.key].some((s) => s.toLocaleLowerCase().includes(query));
  return {
    available,
    files,
    visible: available.filter(matches),
    imports: files.filter(matches),
    existing: apps.length - available.length - files.length,
    large: available.length > 6 || files.length > 2,
  };
}

// "Select all" affects only selectable matches. Selected apps outside the
// search remain in the review and can be removed there.
export function toggleMatches(chosen: string[], matches: Candidate[]) {
  const ids = new Set(matches.filter((a) => a.native).map((a) => a.key));
  if ([...ids].every((key) => chosen.includes(key)))
    return chosen.filter((key) => !ids.has(key));
  return Array.from(new Set([...chosen, ...ids]));
}

export function onceRequest(view: DiscoveryView, choices: Choice[]) {
  if (
    !choices.length ||
    choices.length > 12 ||
    new Set(choices.map((c) => c.app)).size !== choices.length
  )
    stale();
  for (const choice of choices) {
    if (choice.app === "other" && choice.mode !== "native") continue;
    const app = view.apps.find((a) => a.key === choice.app);
    if (
      !view.scan_enabled ||
      !view.scanned_at ||
      !app ||
      (choice.mode === "native" && !app.native)
    )
      stale();
  }
  return {
    ...decision(view),
    run_once: true,
    choices: choices.map((c) => ({
      ...c,
      schedule: { mode: "manual" as const },
    })),
  };
}

export function confirmedSources(
  view: DiscoveryView,
  choices: Choice[],
  receipt: { version: number; sources: Source[] },
): Receipt[] {
  const rows = receipt.sources;
  if (
    receipt.version !== view.version + 1 ||
    rows.length !== choices.length ||
    new Set(rows.map((s) => s.id)).size !== choices.length ||
    new Set(rows.map((s) => s.recent?.id)).size !== choices.length
  )
    stale();
  return choices.map((c) => {
    const item = rows.find((s) => s.app_key === c.app);
    const kind =
      c.mode === "native"
        ? view.apps.find((a) => a.key === c.app)?.native
        : c.mode;
    if (
      !item?.recent ||
      item.kind !== kind ||
      (c.mode !== "native" && item.location !== c.location) ||
      !item.enabled ||
      item.automatic ||
      item.schedule?.mode !== "manual" ||
      item.next_collection_at !== null ||
      item.recent.source_id !== item.id ||
      item.project_id !== null
    )
      stale();
    return { ...item, recent: item.recent };
  });
}

export async function collectOnce(view: DiscoveryView, choices: Choice[]) {
  const result = await write(
    "discovery/connect",
    connection,
    "POST",
    onceRequest(view, choices),
  );
  return confirmedSources(view, choices, result);
}

export async function readReceipt(item: Receipt, signal: AbortSignal) {
  const recent = await byId("sync-runs", item.recent.id, run, signal);
  if (recent.source_id !== item.id) stale();
  return { ...item, recent };
}

export function canRetry(job: Run) {
  return ["partial", "failed", "interrupted"].includes(job.state);
}

export async function retrySource(item: Receipt) {
  if (!canRetry(item.recent)) stale();
  const recent = await write(
    "sources/" + item.id + "/sync",
    run,
    "POST",
    decision(item),
  );
  if (recent.source_id !== item.id || recent.id === item.recent.id) stale();
  return { ...item, recent };
}

export function resultText(job: Run) {
  const { stats, state } = job;
  if (pending(state)) return state === "queued" ? "等待收录" : "正在收录";
  const counts = [
    stats.added && "新增 " + stats.added + " 条",
    stats.updated && "更新 " + stats.updated + " 条",
  ]
    .filter(Boolean)
    .join("，");
  if (state === "paused") return "读取已暂停";
  if (state === "interrupted") return "收录中断";
  if (stats.issues.includes("missing_history") && !counts)
    return "没有找到可读记录";
  if (state === "failed") return "未能完成收录";
  if (state === "partial" || stats.failed || stats.issues.length)
    return counts ? counts + "，部分待核对" : "收录不完整";
  if (counts) return counts;
  if (stats.duplicates) return "已有相同资料";
  return stats.filtered ? "没有符合条件的资料" : "未发现新资料";
}

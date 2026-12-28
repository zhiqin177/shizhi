import { projectAllowed } from "./project-routes";
import { readingAllowed } from "./reading-routes";

const key = /^[0-9a-f]{32}$/;
const searchFields: Record<string, (s: string) => boolean> = {
  q: (s) => [...s].length <= 140 && !/[\p{Cc}\uFFFD]/u.test(s),
  category: (s) => /^(question|report|competitor|investigation)$/.test(s),
  project_id: (s) => key.test(s),
  source: (s) =>
    /^(manual|reports|orca|grok|grok_daily|codex|claude|deepseek|workbuddy|qwen|gemini|ai)$/.test(
      s,
    ),
  tag: (s) => [...s].length <= 32 && !/[\p{Cc}\uFFFD,，]/u.test(s),
  favorite: (s) => s === "true",
  missing: (s) => s === "true",
  limit: (s) => /^(?:[1-9]\d?|100)$/.test(s),
  offset: (s) => /^(?:0|[1-9]\d{0,5}|1000000)$/.test(s),
};

// The desk namespace has its own allowlist. No generic pass-through, even for GET.
const routes: Record<string, RegExp[]> = {
  GET: [
    /^(?:projects|sources|settings|materials|jobs|discovery)$/,
    /^(?:projects|sync-runs|library|jobs)\/[a-f0-9]{32}$/,
    /^library\/[a-f0-9]{32}\/versions\/[a-f0-9]{32}$/,
  ],
  POST: [
    /^discovery\/(?:rescan|connect)$/,
    /^(?:projects|sources|sources\/pick|library\/import|providers\/check|jobs)$/,
    /^changes\/[a-f0-9]{32}\/review$/,
    /^sources\/[a-f0-9]{32}\/sync$/,
    /^jobs\/[a-f0-9]{32}\/confirm$/,
  ],
  PUT: [
    /^discovery\/scan$/,
    /^settings\/api$/,
    /^library\/[a-f0-9]{32}\/(?:group|project)$/,
  ],
  PATCH: [/^discovery$/, /^(?:sources|projects|library)\/[a-f0-9]{32}$/],
  DELETE: [/^settings\/api$/, /^library\/[a-f0-9]{32}$/],
};

export function managementAllowed(
  name: string,
  method: string,
  search: URLSearchParams,
) {
  if (
    readingAllowed(name, method, search) ||
    projectAllowed(name, method, search)
  )
    return true;
  if (method === "GET" && /^library\/[a-f0-9]{32}\/versions$/.test(name))
    return search.size === 1 && key.test(search.get("before") ?? "");
  if (method === "GET" && name === "library") {
    for (const [k, v] of search) {
      if (
        !Object.hasOwn(searchFields, k) ||
        search.getAll(k).length !== 1 ||
        !searchFields[k](v)
      )
        return false;
    }
    return true;
  }
  return (
    !search.size &&
    Object.hasOwn(routes, method) &&
    routes[method].some((pattern) => pattern.test(name))
  );
}

export function bodyLimit(name: string, method: string) {
  if (
    method === "POST" &&
    (name === "discovery/connect" || name === "collection/preview")
  )
    return 65_536;
  if (method === "POST" && name === "library/import") return 7_010_000;
  if (method === "PATCH" && /^library\/[a-f0-9]{32}$/.test(name))
    return 1_500_000;
  if (method === "PUT" && /^bookmarks\/[a-f0-9]{32}$/.test(name)) return 24_576;
  return 8192;
}

export function deadline(name: string) {
  if (name === "sources/pick") return 125_000;
  // Optional 13s capability check plus a 22s local recognition budget.
  if (/^reading\/pins\/[a-f0-9]{32}\/figures\/[a-f0-9]{32}\/text$/.test(name))
    return 40_000;
  if (name === "settings/models" || name === "settings/models/vision")
    return 16_000;
  if (name === "providers/check" || name === "library/import") return 45_000;
  return 9_000;
}

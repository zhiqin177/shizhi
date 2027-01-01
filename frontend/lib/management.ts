import { projectAllowed } from "./project-routes";
import { readingAllowed } from "./reading-routes";
import { homeAllowed } from "./organize-routes";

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
  readable_only: (s) => s === "true",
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
    /^discovery\/locations$/,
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
    homeAllowed(name, method, search) ||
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
    ["reading/pins/vision/preview", "reading/pins/vision/confirm"].includes(
      name,
    )
  )
    return 3 * 1024 * 1024;
  if (method === "PUT" && name === "settings/model-hub/service") return 16_384;
  if (
    method === "POST" &&
    (name === "discovery/connect" ||
      name === "collection/preview" ||
      name === "settings/source-schedules")
  )
    return 65_536;
  if (
    method === "POST" &&
    (name === "library/import" || name === "reading/companion/input/file")
  )
    return 7_010_000;
  if (method === "PATCH" && /^library\/[a-f0-9]{32}$/.test(name))
    return 1_500_000;
  if (method === "PUT" && /^bookmarks\/[a-f0-9]{32}$/.test(name)) return 24_576;
  if (
    method === "POST" &&
    (name === "reading/voice/transcribe" ||
      name === "reading/voice/input" ||
      name === "reading/voice/qwen/preview")
  )
    return 854_000;
  return 8192;
}

export function deadline(name: string, method = "GET") {
  if (
    method === "POST" &&
    (name === "discovery/connect" ||
      name === "reading/project-index/recognize" ||
      name === "reading/project-index/contents" ||
      name === "reading/project-index/import")
  )
    return 30_000;
  if (
    name === "reading/project-index/choose" ||
    name === "reading/project-index/manual/preview"
  )
    return 130_000;
  if (name === "reading/project-index/manual/confirm") return 15_000;
  if (
    /^reading\/project-index\/[0-9a-f]{32}\/(?:refresh|review|add-candidates|follow)$/.test(
      name,
    )
  )
    return 15_000;
  if (
    (method === "POST" && name === "projects") ||
    /^reading\/projects\/[0-9a-f]{32}\/verify$/.test(name)
  )
    return 125_000;
  if (name === "reading/voice/qwen/confirm") return 55_000;
  if (name === "reading/voice/input") return 120_000;
  if (name === "reading/pins/vision/confirm") return 90_000;
  if (name === "settings/model-hub/verify") return 100_000;
  if (name === "settings/model-hub/catalog") return 24_000;
  if (name === "settings/model-hub" || name === "settings/model-hub/choices")
    return 45_000;
  if (name === "settings/model-hub/service") return 24_000;
  if (name === "settings/api/check") return 72_000;
  if (name === "settings/voice/input" && method === "PUT") return 95_000;
  if (name === "reading/companion/input/send") return 96_000;
  if (name === "reading/companion/input/file") return 18_000;
  if (name === "sources/pick") return 125_000;
  // Compiling the bundled local Speech helper can take 40 seconds on a cold Mac.
  if (name === "reading/voice/check") return 52_000;
  if (name === "reading/voice/transcribe") return 67_000;
  // Optional 13s capability check plus a 22s local recognition budget.
  if (/^reading\/pins\/[a-f0-9]{32}\/figures\/[a-f0-9]{32}\/text$/.test(name))
    return 40_000;
  // Capabilities are checked before the writer lock. Reading may include
  // both a semantic supplement and a separate ranking of the final evidence.
  if (name === "settings/models") return 27_000;
  if (/^settings\/models\/(?:retrieval|rerank)$/.test(name)) return 13_000;
  if (
    name === "library/ask" ||
    name === "reading/companion/model/preview" ||
    /^settings\/skills\/(?:builtin|[0-9a-f]{32})\/recall$/.test(name)
  )
    return 56_000;
  if (name === "settings/models/vision") return 16_000;
  if (name === "providers/check" || name === "library/import") return 45_000;
  return 9_000;
}

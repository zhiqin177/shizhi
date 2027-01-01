import { companionAllowed } from "./companion-routes";
import { deliveryAllowed } from "./skill-delivery-routes";
// Same-origin desktop operations only. No client-supplied tools or generic dispatch.
const paged = new Set([
  "reading/space/sessions/current",
  "reading/space/sessions/topics",
  "reading/notes",
  "settings/skills",
]);
const simple = new Set([
  "reading/space/settings",
  "reading/space/permissions",
  "settings/models",
  "settings/models/summary",
  "settings/voice",
  "settings/voice/qwen",
  "settings/voice/input",
  "settings/voice/output",
  "settings/model-hub",
  "reading/companion/input",
  "reading/companion/input/pins",
  "reading/companion/input/projects",
  "discovery/profiles",
]);
const posts = new Set([
  "settings/api/check",
  "settings/source-schedules",
  "settings/model-hub/catalog",
  "settings/model-hub/verify",
  "discovery/profiles/preview",
  "discovery/profiles/confirm",
  "discovery/profiles/access/preview",
  "discovery/profiles/access/confirm",
  "reading/feed",
  "reading/feed/detail",
  "reading/feed/days",
  "reading/history",
  "reading/history/locate",
  "reading/pins",
  "reading/notes",
  "reading/space/settings/preview",
  "reading/space/settings/reset",
  "reading/space/sessions/open",
  "reading/space/sessions/input",
  "library/ask",
  "library/ask/reference",
  "settings/skills",
  "settings/skills/assist",
  "settings/skills/builtin/recall",
  "settings/skills/builtin/preview",
  "reading/voice/check",
  "reading/voice/qwen/preview",
  "reading/voice/input",
  "reading/pins/vision/preview",
  "reading/pins/vision/confirm",
  "reading/companion/input/file",
  "reading/companion/input/remove",
  "reading/companion/input/preview",
  "reading/companion/input/send",
  "reading/voice/qwen/confirm",
  "reading/voice/qwen/cancel",
  "reading/voice/transcribe",
  "settings/skills/model/preview",
  "settings/skills/model/confirm",
  "settings/skills/model/result",
  "settings/skills/model/cancel",
]);

function validPage(query: URLSearchParams) {
  for (const [key, value] of query) {
    if (query.getAll(key).length !== 1) return false;
    if (key === "offset") {
      if (!/^(?:0|[1-9]\d{0,5}|1000000)$/.test(value)) return false;
    } else if (key !== "limit" || !/^(?:[1-9]|[1-4]\d|50)$/.test(value)) {
      return false;
    }
  }
  return true;
}

export function readingAllowed(
  name: string,
  method: string,
  query: URLSearchParams,
): boolean {
  if (
    companionAllowed(name, method, query) ||
    deliveryAllowed(name, method, query)
  )
    return true;
  if (method === "GET") {
    if (/^reading\/pins\/[a-f0-9]{32}\/figures\/[a-f0-9]{32}$/.test(name))
      return (
        query.size === 2 &&
        ["pin_version", "version"].every((k) =>
          /^[1-9]\d{0,14}$/.test(query.get(k) ?? ""),
        )
      );
    if (paged.has(name)) return validPage(query);
    if (/^reading\/(?:notes|pins)\/[0-9a-f]{32}$/.test(name))
      return (
        query.size === 1 && /^[1-9]\d{0,14}$/.test(query.get("version") ?? "")
      );
    return !query.size && simple.has(name);
  }
  if (query.size) return false;
  if (method === "POST")
    return (
      /^reading\/pins\/[a-f0-9]{32}\/figures\/[a-f0-9]{32}\/text$/.test(name) ||
      posts.has(name) ||
      /^settings\/skills\/[0-9a-f]{32}\/(?:preview|recall)$/.test(name)
    );
  if (method === "PUT")
    return (
      name === "reading/history" ||
      name === "settings/models" ||
      name === "settings/model-hub/service" ||
      name === "settings/model-hub/choices" ||
      name === "settings/voice" ||
      name === "settings/voice/qwen" ||
      name === "settings/voice/input" ||
      name === "settings/metered" ||
      name === "reading/space/settings" ||
      /^reading\/(?:notes|places\/by-entry)\/[0-9a-f]{32}$/.test(name) ||
      /^settings\/skills\/[0-9a-f]{32}(?:\/enabled)?$/.test(name) ||
      /^settings\/models\/(?:text|vision|retrieval|rerank)$/.test(name) ||
      /^skills\/(?:model-evaluation|ai-products|project-progress|research-recall|pm-practice|open-technology)$/.test(
        name,
      )
    );
  return (
    method === "DELETE" &&
    /^(?:reading\/(?:notes|history)|settings\/skills)\/[0-9a-f]{32}$/.test(name)
  );
}

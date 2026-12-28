// Only the four same-origin desktop interpretation actions. Never a provider URL.
const actions = new Set([
  "reading/companion/model/preview",
  "reading/companion/model/confirm",
  "reading/companion/model/result",
  "reading/companion/model/cancel",
]);

export function companionAllowed(
  name: string,
  method: string,
  query: URLSearchParams,
) {
  return method === "POST" && !query.size && actions.has(name);
}

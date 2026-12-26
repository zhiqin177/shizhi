/** Versioned desktop routes only. No model submission, forwarding or generic API tunnel. */
const page = /^reading\/(?:notes|space\/sessions\/topics)$|^settings\/skills$/;
const detail = /^reading\/(?:notes|pins)\/[0-9a-f]{32}$/;
const settings = /^settings\/(?:models|skills)$/;
const session = /^reading\/space\/(?:permissions|settings|sessions\/current)$/;
const post =
  /^(?:reading\/(?:feed(?:\/(?:detail|days))?|history(?:\/locate)?|pins|notes|space\/(?:settings\/(?:preview|reset)|sessions\/(?:open|input)))|library\/ask(?:\/reference)?|settings\/skills(?:\/assist|\/[0-9a-f]{32}\/preview)?)$/;
const put =
  /^(?:reading\/(?:space\/settings|history|places\/by-entry\/[0-9a-f]{32}|notes\/[0-9a-f]{32})|settings\/(?:models\/(?:text|vision|retrieval|rerank)|skills\/[0-9a-f]{32}(?:\/enabled)?)|skills\/(?:model-evaluation|ai-products|project-progress|research-recall|pm-practice|open-technology))$/;
const remove =
  /^(?:reading\/(?:notes|history)|settings\/skills)\/[a-f0-9]{32}$/;
export function readingAllowed(
  name: string,
  method: string,
  query: URLSearchParams,
) {
  if (method === "GET") {
    if (page.test(name)) {
      for (const [k, v] of query) {
        if (query.getAll(k).length !== 1) return false;
        if (
          k === "offset"
            ? !/^(?:0|[1-9]\d{0,5}|1000000)$/.test(v)
            : k !== "limit" || !/^(?:[1-9]|[1-4]\d|50)$/.test(v)
        )
          return false;
      }
      return true;
    }
    if (detail.test(name))
      return (
        query.size === 1 && /^[1-9]\d{0,14}$/.test(query.get("version") ?? "")
      );
    return !query.size && (settings.test(name) || session.test(name));
  }
  if (query.size) return false;
  if (method === "POST") return post.test(name);
  if (method === "PUT") return put.test(name);
  return method === "DELETE" && remove.test(name);
}

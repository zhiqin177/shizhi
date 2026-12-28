// A local browser may approve an installed receiver. It can never
// install a recipient, sign an acknowledgement or impersonate a worker.
export function deliveryAllowed(
  name: string,
  method: string,
  query: URLSearchParams,
) {
  const incoming = /^skill-tasks\/[a-f0-9]{32}\/delivery\/incoming$/;
  if (method === "GET" && (name === "skill-tasks" || incoming.test(name)))
    return (
      !query.size ||
      (query.size === 1 &&
        /^(?:0|[1-9]\d{0,5}|1000000)$/.test(query.get("offset") ?? ""))
    );
  if (query.size) return false;
  if (method === "GET" && name === "settings/skills/receivers") return true;
  if (
    method === "POST" &&
    (name === "settings/skills/receivers/draft" ||
      /^settings\/skills\/[a-f0-9]{32}\/delivery-draft$/.test(name))
  )
    return true;
  if (method === "DELETE" && /^skill-tasks\/[a-f0-9]{32}$/.test(name))
    return true;
  if (
    (method === "GET" || method === "POST") &&
    /^skill-tasks\/[a-f0-9]{32}\/delivery$/.test(name)
  )
    return true;
  return (
    ["GET", "POST", "DELETE"].includes(method) &&
    /^skill-tasks\/[a-f0-9]{32}\/delivery\/incoming\/[a-f0-9]{32}$/.test(name)
  );
}

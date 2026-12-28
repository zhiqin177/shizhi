// Desktop project review is separate from phone summaries and their approvals.
export function projectAllowed(
  name: string,
  method: string,
  query: URLSearchParams,
): boolean {
  if (query.size) return false;
  if (method === "GET") return name === "reading/projects";
  if (method === "POST")
    return /^reading\/projects\/[0-9a-f]{32}\/(?:timeline|decision|verify)$/.test(
      name,
    );
  return (
    method === "PUT" && /^reading\/projects\/[0-9a-f]{32}\/intro$/.test(name)
  );
}

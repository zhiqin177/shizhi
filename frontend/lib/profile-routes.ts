// Desktop-only operations. Discovery/connect is governed by its own legacy rule.
export function profileAllowed(
  name: string,
  method: string,
  search: URLSearchParams,
): boolean {
  if (search.size) return false;
  if (method === "GET") return name === "discovery/profiles";
  return (
    method === "POST" &&
    (name === "discovery/profiles/preview" ||
      name === "discovery/profiles/confirm" ||
      name === "discovery/profiles/access/preview" ||
      name === "discovery/profiles/access/confirm")
  );
}

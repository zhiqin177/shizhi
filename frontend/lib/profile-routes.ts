// Desktop-only operations. Discovery/connect is governed by its own legacy rule.
export function profileAllowed(
  name: string,
  method: string,
  search: URLSearchParams,
): boolean {
  if (search.size) return false;
  if (method === "GET") return name === "discovery/profiles";
  if (method === "POST")
    return (
      name === "collection/preview" ||
      name === "discovery/profiles/preview" ||
      name === "discovery/profiles/confirm"
    );
  return (
    method === "PUT" &&
    (name === "discovery/locations" ||
      /^discovery\/profiles\/[a-f0-9]{32}\/(?:permission|schedule|collection)$/.test(
        name,
      ))
  );
}

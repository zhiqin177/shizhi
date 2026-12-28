// Only the public daily organizer. Never forward the mixed research API.
export function homeAllowed(
  name: string,
  method: string,
  search: URLSearchParams,
): boolean {
  if (search.size) return false;
  if (method === "GET")
    return /^home\/organizer\/(?:latest|[a-f0-9]{32})$/.test(name);
  return (
    method === "POST" &&
    /^home\/organizer\/(?:preview|[a-f0-9]{32}\/confirm)$/.test(name)
  );
}

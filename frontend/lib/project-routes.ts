// Only the desk can read the portfolio or act on a selected project.
export function projectAllowed(
  name: string,
  method: string,
  search: URLSearchParams,
) {
  if (search.size) return false;
  if (method === "GET") return name === "reading/projects";
  if (method === "POST")
    return /^reading\/projects\/[a-f0-9]{32}\/(?:timeline|decision)$/.test(
      name,
    );
  return (
    method === "PUT" && /^reading\/projects\/[a-f0-9]{32}\/intro$/.test(name)
  );
}

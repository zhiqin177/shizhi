// Desktop project review is separate from phone summaries and their approvals.
export function projectAllowed(
  name: string,
  method: string,
  query: URLSearchParams,
): boolean {
  if (query.size) return false;
  if (method === "GET")
    return name === "reading/projects" || name === "reading/project-index";
  if (method === "POST")
    return (
      /^reading\/projects\/[0-9a-f]{32}\/(?:timeline|decision|verify)$/.test(
        name,
      ) ||
      name === "reading/project-index/choose" ||
      /^reading\/project-index\/[0-9a-f]{32}\/(?:refresh|revoke|schedule|review)$/.test(
        name,
      ) ||
      /^reading\/project-purpose\/(?:preview|confirm|result|cancel)$/.test(name)
    );
  return (
    method === "PUT" && /^reading\/projects\/[0-9a-f]{32}\/intro$/.test(name)
  );
}

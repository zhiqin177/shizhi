// Desktop project review is separate from phone summaries and their approvals.
export function projectAllowed(
  name: string,
  method: string,
  query: URLSearchParams,
): boolean {
  if (query.size) return false;
  if (method === "GET")
    return (
      name === "reading/projects" ||
      /^reading\/project-index(?:\/(?:pending|choices|daily))?$/.test(name)
    );
  if (method === "POST")
    return (
      /^reading\/projects\/[0-9a-f]{32}\/(?:timeline|decision|verify)$/.test(
        name,
      ) ||
      name === "reading/project-index/daily/group" ||
      name === "reading/project-index/choose" ||
      name === "reading/project-index/recognize" ||
      name === "reading/project-index/contents" ||
      name === "reading/project-index/import" ||
      /^reading\/project-index\/manual\/(?:preview|confirm|cancel)$/.test(
        name,
      ) ||
      /^reading\/project-index\/[0-9a-f]{32}\/(?:refresh|revoke|schedule|review|add-candidates|match|follow|daily)$/.test(
        name,
      ) ||
      /^reading\/project-purpose\/(?:preview|confirm|result|cancel)$/.test(name)
    );
  return (
    method === "PUT" && /^reading\/projects\/[0-9a-f]{32}\/intro$/.test(name)
  );
}

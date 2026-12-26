// Isolate desk operations from the public (read-only) phone host.
const item = "[a-f0-9]{32}";
const mark = "(?:" + item + "|[a-z][a-z-]{1,30})";
export const imagePath = new RegExp("^phones/qr/" + item + "\\.png$");
const resource = new RegExp("^news/" + item + "$");
const bookmark = new RegExp("^bookmarks/" + mark + "$");
const device = new RegExp("^phones/" + item + "$");
const scope = new RegExp("^phones/" + item + "/scope$");
const progress = new RegExp("^phones/" + item + "/scope/progress$");
const approval = new RegExp(
  "^phones/" + item + "/scope/(?:summaries|progress)(?:/preview)?$",
);
const withdrawal = new RegExp(
  "^phones/" + item + "/scope/summaries/" + item + "$",
);
const review = new RegExp("^news/" + item + "/evidence$");
const value: Record<string, (v: string) => boolean> = {
  q: (v) => [...v].length <= 140 && !/[\p{Cc}\uFFFD]/u.test(v),
  project_id: (v) => /^[a-f0-9]{32}$/.test(v),
  channel: (v) => /^(official|independent|community|practice|unknown)$/.test(v),
  cutoff: (v) => /^[1-9]\d{0,14}$/.test(v) && Number(v) <= 253402300799999,
  offset: (v) => /^(?:0|[1-9]\d{0,6}|10000000)$/.test(v),
};
value.before = value.cutoff;
value.news_offset = value.offset;
const reads: Record<string, string[]> = {
  briefs: ["cutoff", "before", "offset", "news_offset"],
  phones: [],
  preferences: [],
  news: ["q", "channel", "offset"],
  methods: ["q"],
  bookmarks: ["q", "project_id", "offset"],
};
export function journalAllowed(
  name: string,
  method: string,
  search: URLSearchParams,
) {
  if (method === "GET") {
    if (scope.test(name) || progress.test(name)) return !search.size;
    const fields = resource.test(name)
      ? ["offset"]
      : imagePath.test(name)
        ? []
        : Object.hasOwn(reads, name)
          ? reads[name]
          : null;
    if (!fields) return false;
    for (const [k, v] of search) {
      if (!fields.includes(k) || search.getAll(k).length !== 1 || !value[k](v))
        return false;
    }
    return true;
  }
  if (search.size) return false;
  if (method === "POST")
    return (
      approval.test(name) ||
      ["phones/code", "phones/confirm", "preferences/pause"].includes(name)
    );
  if (method === "PUT")
    return (
      scope.test(name) ||
      name === "preferences" ||
      bookmark.test(name) ||
      review.test(name)
    );
  if (method === "DELETE")
    return (
      name === "preferences" ||
      name === "phones/code" ||
      resource.test(name) ||
      device.test(name) ||
      withdrawal.test(name) ||
      bookmark.test(name)
    );
  return false;
}

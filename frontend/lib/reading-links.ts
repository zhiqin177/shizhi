import { forIssue, validTime, type EditionQuery } from "./editions";

export type ReaderLink = (query: EditionQuery, history?: boolean) => string;
export const deskLink: ReaderLink = (
  { cutoff, before, offset, news_offset },
  archive = false,
) => {
  const search = new URLSearchParams();
  if (before && archive) search.set("before", String(before));
  if (!archive && !cutoff) search.set("live", "1");
  if (offset && !archive) search.set("offset", String(offset));
  if (news_offset && !archive) search.set("news_offset", String(news_offset));
  return (
    "/briefs" +
    (archive ? "/history" : cutoff ? "/" + cutoff : "") +
    (search.size ? "?" + search.toString() : "")
  );
};
export function readLocation(
  search: URLSearchParams,
  cutoff: string | undefined,
  archive: boolean,
): EditionQuery | null {
  const q: EditionQuery = {};
  if (cutoff !== undefined) {
    if (!validTime(cutoff) || archive) return null;
    Object.assign(q, forIssue(Number(cutoff)));
  }
  if (archive) {
    const before = search.get("before");
    if (before !== null) {
      if (!validTime(before)) return null;
      q.before = Number(before);
    }
  } else {
    for (const key of ["offset", "news_offset"] as const) {
      const value = search.get(key);
      if (value === null) continue;
      if (!/^(0|[1-9]\d{0,6}|10000000)$/.test(value)) return null;
      q[key] = Number(value);
    }
  }
  return q;
}

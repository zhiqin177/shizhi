import type { ReaderLink } from "@/lib/reading-links";
import { readLocation } from "@/lib/reading-links";
import type { EditionQuery } from "@/lib/editions";

export const phoneLink: ReaderLink = (
  { cutoff, before, offset, news_offset },
  archive = false,
) => {
  const search = new URLSearchParams();
  if (archive && before) search.set("before", String(before));
  if (!archive && offset) search.set("offset", String(offset));
  if (!archive && news_offset) search.set("news_offset", String(news_offset));
  return (
    (archive ? "#history" : cutoff ? "#issue/" + cutoff : "#live") +
    (search.size ? "?" + search : "")
  );
};
export type Page = {
  view:
    "home" | "history" | "issue" | "live" | "connection" | "feed" | "projects";
  query: EditionQuery;
};
export function pageFor(hash: string): Page {
  if (!hash || hash === "#feed" || hash === "#article")
    return { view: "feed", query: {} };
  if (hash === "#projects") return { view: "projects", query: {} };
  const match = /^#(history|live|issue\/[1-9]\d{0,14})(?:\?([^#]*))?$/.exec(
    hash,
  );
  if (match) {
    const [view, cutoff] = match[1].split("/");
    const query = readLocation(
      new URLSearchParams(match[2]),
      cutoff,
      view === "history",
    );
    if (query)
      return {
        view:
          view === "history" ? "history" : view === "issue" ? "issue" : "live",
        query,
      };
  }
  return { view: hash === "#connection" ? "connection" : "home", query: {} };
}

export function readingPath({ view, query }: Page) {
  if (
    view === "home" ||
    view === "connection" ||
    view === "feed" ||
    view === "projects"
  )
    return "#" + view;
  return phoneLink(query, view === "history");
}

// Keep only the route back to the shelf and the preceding reading context.
// Changing edition on the same day must not create a long chain of back taps.
export function readingTrail(previous: string[], next: string) {
  if (previous.at(-1) === next) return previous;
  if (next === "#home" || next === "#connection" || next === "#feed")
    return [next];
  const before = previous.lastIndexOf(next);
  if (before >= 0) return previous.slice(0, before + 1);
  const last = previous.at(-1) ?? "";
  if (last.startsWith("#history") !== next.startsWith("#history"))
    return [...previous.slice(-3), next];
  return [...previous.slice(0, -1), next];
}

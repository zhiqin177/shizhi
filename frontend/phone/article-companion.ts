import type { ComponentType } from "react";
import type { Citation, Paragraph } from "./passages";
import type { Slot } from "./projection";
import type { Reader } from "./session";

export type ArticleInputs = {
  text: string;
  startOpen?: boolean;
  parts: Paragraph[];
  jump: (citation: Citation) => void;
  lookup: (term: string) => void;
  watch: (stop: () => void) => () => void;
};

export type ArticleCompanion = ComponentType<ArticleInputs>;

// Selection from a feed is limited to the same public originals as the
// article itself. Never treat an approved summary as permission to use text.
export function hasCompanionSource(item: Slot) {
  const original = item.original;
  return (
    item.story.state === "available" &&
    "kind" in item.story &&
    !!item.section &&
    item.section !== "research" &&
    item.time_info.basis !== "confirmed" &&
    original?.state === "available" &&
    !!original.text.trim() &&
    original.source === item.story.source &&
    (!original.url || original.url === item.story.url)
  );
}

// Stop synchronously when the reader drops the original. A replacement with
// identical text, position or title is a new grant. No extra network read.
export function watchArticle(
  reader: Pick<Reader, "snapshot" | "subscribe">,
  item: Slot,
  stop: () => void,
) {
  const original = item.original;
  const text = original?.text;
  const source = original?.source;
  const link = original?.url;
  const position = original?.position;
  const check = () => {
    const state = reader.snapshot();
    if (
      state.screen !== "reading" ||
      state.page.view !== "feed" ||
      state.fault ||
      state.stopped ||
      !state.supportsNews ||
      !state.feed?.some(
        (page) =>
          page.schema_version === "phone.news.v1" && page.items.includes(item),
      ) ||
      !hasCompanionSource(item) ||
      !original ||
      item.original !== original ||
      original.source !== source ||
      original.url !== link ||
      original.position !== position ||
      original.text !== text
    )
      stop();
  };
  const unsubscribe = reader.subscribe(check);
  check();
  return unsubscribe;
}

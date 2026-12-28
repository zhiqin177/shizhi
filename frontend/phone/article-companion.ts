import type { ComponentType } from "react";
import type { Citation, Paragraph } from "./passages";
import type { Slot } from "./projection";
import type { Reader } from "./session";

export type ArticleInputs = {
  text: string;
  parts: Paragraph[];
  jump: (citation: Citation) => void;
  lookup: (term: string) => void;
  watch: (stop: () => void) => () => void;
};

export type ArticleCompanion = ComponentType<ArticleInputs>;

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
      item.story.state !== "available" ||
      !("kind" in item.story) ||
      item.section === "research" ||
      item.time_info.basis === "confirmed" ||
      item.original !== original ||
      original?.state !== "available" ||
      original.source !== source ||
      original.source !== item.story.source ||
      original.url !== link ||
      (link && item.story.url !== link) ||
      original.position !== position ||
      original.text !== text ||
      !text.trim()
    )
      stop();
  };
  const unsubscribe = reader.subscribe(check);
  check();
  return unsubscribe;
}

import type { Card } from "@/lib/contracts";
import { readableTitle } from "@/lib/readable";
import type { Sequence } from "./article";

export function entryTitle(item: Card, term = "") {
  return readableTitle(item.title, item.missing ? "" : item.excerpt, term);
}

// Keep the list order, including equal titles. A missing target never becomes
// the first record, and the two edge cards both lead back to the list.
export function adjacent(
  titles: string[],
  index: number,
  select: (index: number) => void,
  back: () => void,
): Sequence | undefined {
  if (index < 0 || index >= titles.length) return;
  function turn(i: number) {
    return titles[i] ? { title: titles[i], open: () => select(i) } : undefined;
  }
  return { previous: turn(index - 1), next: turn(index + 1), back };
}

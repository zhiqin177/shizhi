import { useState, type ReactNode, type RefObject } from "react";
import { getPage, pageSize, query, type Filters } from "@/lib/library";
import type { Page } from "@/lib/operations";
import { Modal } from "../dialog";
import { useJourney } from "../library-journey";
import { Preview } from "../preview";
import { useRead } from "../use-work";
import { ArticleReader, type Sequence } from "./article";
import { adjacent, entryTitle } from "./sequence";

export type Place = { id: string; offset: number };
type Scope = { filters: Filters; start: Place };

// One overlapping card on either side of the current page. No body prefetch,
// list replacement, filter change, or per-article browser history entries.
export function windowFor(filters: Filters, offset: number) {
  const from = Math.max(0, offset - 1);
  return { from, path: query(filters, from, pageSize + 1 + (offset - from)) };
}

export function sequencePage(page: Page, place: Place, term: string) {
  const ids = page.items.map((item) => item.id);
  const index = ids.indexOf(place.id);
  const absolute = page.offset + index;
  if (
    index < 0 ||
    page.offset !== Math.max(0, place.offset - 1) ||
    absolute < place.offset ||
    absolute >= place.offset + pageSize ||
    new Set(ids).size !== ids.length ||
    page.offset + ids.length > page.total ||
    (index === 0 && page.offset > 0) ||
    (index === ids.length - 1 && absolute + 1 < page.total)
  )
    return;
  const titles = page.items.map((item) => entryTitle(item, term));
  return { ids, titles, index };
}

export function WindowReader({
  start,
  filters,
  back,
  open,
  children,
  label = "回到列表",
}: Scope & {
  back: () => void;
  open?: (place: Place) => void;
  children?: (sequence: Sequence | undefined, loading: boolean) => ReactNode;
  label?: string;
}) {
  const [place, move] = useState(start);
  const { from, path } = windowFor(filters, place.offset);
  const { data, error, reload } = useRead(path, (s) => getPage(path, from, s));
  const page = data && sequencePage(data, place, filters.q);
  if (!page || !data)
    return (
      <>
        {children?.(undefined, !error && !data)}
        {error || data ? (
          <p role="alert" className="notice">
            {error ? error.message : "资料顺序已变化，请回列表重新选择。"}
            {error && (
              <button className="text-link" onClick={reload}>
                重试
              </button>
            )}
          </p>
        ) : (
          <p role="status">正在核对相邻资料…</p>
        )}
        {!children && (
          <button className="text-link" onClick={back}>
            {label}
          </button>
        )}
      </>
    );
  function select(i: number) {
    const absolute = from + i;
    (open ?? move)({
      id: page!.ids[i],
      offset: Math.floor(absolute / pageSize) * pageSize,
    });
  }
  return children ? (
    children(adjacent(page.titles, page.index, select, back), false)
  ) : (
    <Preview
      id={place.id}
      ids={page.ids}
      titles={page.titles}
      term={filters.q}
      offset={from}
      total={data.total}
      select={(id) => select(page.ids.indexOf(id))}
      back={back}
      label={label}
    />
  );
}

export function CataloguePreview({
  start,
  filters,
  close,
  back = close,
}: Scope & {
  close: () => void;
  back?: () => void;
}) {
  return (
    <Modal title="资料预览" variant="preview-dialog" onClose={close}>
      <WindowReader start={start} filters={filters} back={back} />
    </Modal>
  );
}

export function RecordReader({
  id,
  source,
  children,
}: {
  id: string;
  source: RefObject<HTMLElement | null>;
  children: ReactNode;
}) {
  const {
    state: { pending },
  } = useJourney();
  const [preview, show] = useState<Place>();
  function article(sequence?: Sequence) {
    return (
      <ArticleReader inline sourceRef={source} sequence={sequence}>
        {children}
      </ArticleReader>
    );
  }
  // A standalone detail URL has no reliable list order. Only an actual
  // catalogue visit supplies the original filters and page.
  if (!pending || !("id" in pending) || pending.id !== id) return article();
  const back = () => window.history.back();
  const origin = { id, offset: pending.offset };
  return (
    <>
      <WindowReader
        start={origin}
        filters={pending.filters}
        back={back}
        open={show}
      >
        {article}
      </WindowReader>
      {preview && (
        <CataloguePreview
          start={preview}
          filters={pending.filters}
          close={() => show(undefined)}
          back={back}
        />
      )}
    </>
  );
}

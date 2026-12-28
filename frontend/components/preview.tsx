import { useEffect, useRef } from "react";
import { ArrowLeft, CaretLeft, CaretRight } from "./icons";
import { adjacent } from "./desktop-reader/sequence";
import { EntryInfo } from "./reading";
import { useWorkspace } from "./use-work";

// Keep the results and active filters mounted. Fetch only the open item, never
// the bodies of its neighbours. A keyed reader also clears stale text at once.
export function Preview({
  ids,
  titles,
  offset = 0,
  total = ids.length,
  id,
  term = "",
  select,
  back,
  label = "返回结果",
}: {
  ids: string[];
  titles?: string[];
  offset?: number;
  total?: number;
  term?: string;
  id: string;
  select: (id: string) => void;
  back: () => void;
  label?: string;
}) {
  const { deny } = useWorkspace();
  const position = ids.indexOf(id);
  const bar = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const body = bar.current?.closest(".modal-body");
    if (body) body.scrollTop = 0;
    if (!bar.current?.contains(document.activeElement))
      bar.current?.focus({ preventScroll: true });
  }, [id]);
  return (
    <>
      <div
        ref={bar}
        className="preview-steps"
        tabIndex={-1}
        role="group"
        aria-label="浏览资料"
      >
        <button type="button" className="text-link" onClick={back}>
          <ArrowLeft size={17} aria-hidden />
          {label}
        </button>
        {ids.length > 1 && position >= 0 && (
          <>
            <span role="status">
              第 {offset + position + 1} / {total} 条
            </span>
            <button
              type="button"
              className="icon-button"
              disabled={position <= 0}
              onClick={() => select(ids[position - 1])}
              aria-label="上一条资料"
              title="上一条资料"
            >
              <CaretLeft size={18} />
            </button>
            <button
              type="button"
              className="icon-button"
              disabled={position + 1 >= ids.length}
              onClick={() => select(ids[position + 1])}
              aria-label="下一条资料"
              title="下一条资料"
            >
              <CaretRight size={18} />
            </button>
          </>
        )}
      </div>
      <EntryInfo
        term={term}
        key={id}
        id={id}
        authLost={deny}
        back={back}
        sequence={titles && adjacent(titles, position, (i) => select(ids[i]), back)}
      />
    </>
  );
}

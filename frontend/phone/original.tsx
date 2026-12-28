import { Fragment } from "react";
import { ExternalSource } from "@/components/edition";
import { Modal } from "@/components/dialog";
import type { Slot } from "./projection";

import {
  paragraphOf,
  sentences,
  type Citation,
  type Paragraph,
} from "./passages";
export {
  paragraphs,
  paragraphOf,
  paragraphTitle,
  type Citation,
  type Paragraph,
} from "./passages";

type Original = NonNullable<Slot["original"]>;

export function QuoteButton({
  citation,
  index,
  jump,
}: {
  citation: Citation;
  index: number;
  jump: (citation: Citation) => void;
}) {
  return (
    <button type="button" className="room-quote" onClick={() => jump(citation)}>
      <span>{citation.quote}</span>
      <small>
        回到第 {index + 1} 段 <i className="ri ri-up" aria-hidden />
      </small>
    </button>
  );
}

export function OriginalText({
  original,
  parts,
  selected,
}: {
  original: Original;
  parts: Paragraph[];
  selected?: Citation;
}) {
  const highlight = selected ? paragraphOf(parts, selected) : -1;
  return (
    <section className="room-full-text" aria-label="资讯原文">
      {parts.map((part, i) => (
        <Fragment key={part.start}>
          {original.text.slice(parts[i - 1]?.end ?? 0, part.start)}
          <p className="reading-copy" id={"room-part-" + i} tabIndex={-1}>
            {selected && highlight === i ? (
              <>
                {part.body.slice(0, selected.start - part.start)}
                <mark tabIndex={-1}>{selected.quote}</mark>
                {part.body.slice(selected.end - part.start)}
              </>
            ) : (
              part.body
            )}
          </p>
        </Fragment>
      ))}
      {original.text.slice(parts.at(-1)?.end ?? 0)}
    </section>
  );
}

export function Origin({
  original,
  label,
  parts,
  jump,
}: {
  original: Original;
  label: string;
  parts: Paragraph[];
  jump: (citation: Citation) => void;
}) {
  // Show the actual opening sentence, not a generated claim attributed to it.
  const first = parts[0];
  const quote = first?.body.trim().match(/^[^。！？!?]+[。！？!?]?/u)?.[0];
  const start = quote ? first.start + first.body.indexOf(quote) : 0;
  return (
    <section className="room-provenance" aria-label="原文与出处">
      <h2 id="room-origin" tabIndex={-1}>
        <i aria-hidden className="ri ri-origin-sheet" />
        原文与出处
      </h2>
      <p>
        {original.source}
        {original.position !== null && <> · 日报第 {original.position} 条</>}
      </p>
      <p>{label}</p>
      {original.url ? (
        <ExternalSource url={original.url}>原文链接</ExternalSource>
      ) : (
        <p>未提供外部原文链接。</p>
      )}
      {quote && quote.length <= 320 && (
        <>
          <p className="room-hint">原文首句</p>
          <QuoteButton
            citation={{ start, end: start + quote.length, quote }}
            index={0}
            jump={jump}
          />
        </>
      )}
    </section>
  );
}

export function SentenceReader({
  parts,
  jump,
  close,
}: {
  parts: Paragraph[];
  jump: (citation: Citation) => void;
  close: () => void;
}) {
  return (
    <Modal title="原句摘读" variant="room-sheet room-sentences" onClose={close}>
      <p className="room-hint">
        点一句回到正文。这些原句只来自当前文章，不会保存到个人摘记。
      </p>
      {parts.map((part, index) => (
        <section key={part.start} aria-label={"第 " + (index + 1) + " 段"}>
          <h3>第 {index + 1} 段</h3>
          {sentences(part).map((c) => (
            <QuoteButton key={c.start} citation={c} index={index} jump={jump} />
          ))}
        </section>
      ))}
    </Modal>
  );
}

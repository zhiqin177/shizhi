import {
  hasCompanionSource,
  watchArticle,
  type ArticleCompanion,
} from "./article-companion";
import type { Reader } from "./session";
import { useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Modal } from "@/components/dialog";
import { Logo } from "@/components/brand";
import { ExternalSource } from "@/components/edition";
import { CaretLeft, CaretRight } from "@/components/icons";
import { originNames } from "@/lib/calendar";
import { excerptText, readableTitle } from "@/lib/readable";
import { sourceUrl } from "@/lib/editions";
import { legacyAttribution, type Slot } from "./projection";
import { VoiceLookup } from "./room-settings";
import {
  Origin,
  OriginalText,
  SentenceReader,
  paragraphs,
  paragraphTitle,
  paragraphOf,
  type Citation,
} from "./original";

// A type (e.g. “官方发布”) is not a source. Only name an origin when the
// phone projection provided one.
export function sourceOf({ story, original }: Slot) {
  // Only the news-only projection can attest the channel for this slot.
  if ("kind" in story)
    return original ? story.source : legacyAttribution(story.source);
  return story.sources.map((s) => legacyAttribution(originNames[s])).join("、");
}

function hasSummaryLabel({ story, time_info }: Slot) {
  return (
    time_info.basis === "confirmed" && /^(研究|项目)摘要$/.test(story.title)
  );
}

export function titleOf(item: Slot) {
  const { story } = item;
  const title = story.title || ("topic" in story ? story.topic : "");
  // Modern devices can receive several identically titled summaries. Lead
  // with their own text, never look up a private title on the desktop.
  if (hasSummaryLabel(item) && story.excerpt.trim())
    return readableTitle(story.excerpt);
  const clean = excerptText(title);
  return clean && clean !== "链接" && clean !== "…"
    ? clean
    : readableTitle(title, story.excerpt);
}

function contentKind({ story, time_info, original }: Slot) {
  if (original?.state === "available") return "资讯原文";
  if (!story.excerpt.trim()) return "原文未提供";
  if (time_info.basis === "confirmed") return "已确认摘要";
  if ("missing" in story && story.missing) return "问题摘录";
  return "kind" in story ? "资讯摘录" : "内容摘录";
}

export function Byline({
  item,
  onSource,
  detail = false,
  onSentences,
}: {
  item: Slot;
  onSource: () => void;
  detail?: boolean;
  onSentences?: () => void;
}) {
  const { story, time_info: info } = item;
  const source = sourceOf(item);
  const kind = contentKind(item);
  const origin = source || (info.basis === "confirmed" ? kind : "出处未提供");
  const label =
    info.basis === "original" ? info.label.replace(/^原文 · /, "") : info.label;
  const warning =
    "missing" in story
      ? story.missing
        ? "缺少回答"
        : ""
      : story.kind === "lead"
        ? "待核线索"
        : "";
  return (
    <span className="stream-meta">
      <button
        type="button"
        className="room-source"
        aria-label={"查看出处 · " + origin}
        onClick={onSource}
      >
        <span>{origin}</span>
        <i aria-hidden className={"ri " + (detail ? "ri-origin" : "ri-link")} />
      </button>
      <span aria-hidden>·</span>
      {info.datetime ? (
        <time dateTime={info.datetime}>{label}</time>
      ) : (
        <span>时间未注明</span>
      )}
      {!detail && kind !== origin && (
        <span className="room-format">{kind}</span>
      )}
      {"kind" in story && story.kind === "announcement" && (
        <em className="room-claim">发布方自述</em>
      )}
      {warning && <em>{warning}</em>}
      {story.late && <em>迟到收录</em>}
      {onSentences && (
        <button
          type="button"
          className="room-sentence-link"
          onClick={onSentences}
        >
          原句摘读
        </button>
      )}
    </span>
  );
}

export function Source({ item, close }: { item: Slot; close: () => void }) {
  const { story, time_info: info } = item;
  const url = "url" in story && sourceUrl(item.original?.url ?? story.url);
  return (
    <Modal title="出处" variant="room-sheet" onClose={close}>
      <h3>{titleOf(item)}</h3>
      <p className="room-hint">{sourceOf(item) || "出处未提供"}</p>
      {info.basis === "confirmed" && (
        <p className="room-hint">
          仅展示电脑为这台手机确认的摘要，时间为确认时间。
        </p>
      )}
      {item.original?.position && (
        <p className="room-hint">日报第 {item.original.position} 条</p>
      )}
      <p className="room-origin">
        <i className="ri ri-origin-sheet" aria-hidden />
        {info.label}
      </p>
      {url ? (
        <ExternalSource url={url}>查看原文</ExternalSource>
      ) : (
        <p className="room-hint">手机未收到可打开的原文链接。</p>
      )}
      <footer className="room-actions">
        <button type="button" onClick={close}>
          返回阅读
        </button>
      </footer>
    </Modal>
  );
}

function blocks(item: Slot) {
  const story = item.story;
  const result = [];
  if (story.excerpt.trim()) {
    result.push({
      label: contentKind(item),
      body: story.excerpt,
    });
  }
  if ("kind" in story && !item.original) {
    if (story.method) result.push({ label: "方法", body: story.method });
    if (story.step) result.push({ label: "步骤", body: story.step });
  }
  return result;
}

export function Article({
  reader,
  item,
  initialPart,
  companion: CompanionView,
  startVoice,
  previous,
  next,
  change,
  close,
  settings,
  more,
  loading,
  lookup,
}: {
  item: Slot;
  reader: Reader;
  initialPart?: number;
  companion?: ArticleCompanion;
  startVoice?: boolean;
  previous?: Slot;
  next?: Slot;
  change: (by: number) => void;
  close: () => void;
  settings: () => void;
  more?: () => Promise<boolean>;
  loading: boolean;
  lookup: (term: string) => void;
}) {
  const watch = useCallback(
    (stop: () => void) => watchArticle(reader, item, stop),
    [reader, item],
  );
  const heading = useRef<HTMLHeadingElement>(null);
  const [sheet, set] = useState<"source" | "outline" | "sentences" | null>(
    null,
  );
  useLayoutEffect(() => {
    const target =
      initialPart === undefined
        ? null
        : heading.current
            ?.closest("article")
            ?.querySelector<HTMLElement>(
              ".room-full-text #room-part-" + initialPart,
            );
    if (target) {
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: "start" });
      return;
    }
    window.scrollTo(0, 0);
    heading.current?.focus({ preventScroll: true });
  }, [item, initialPart]);
  const original =
    item.original?.state === "available" ? item.original : undefined;
  const parts = useMemo(() => paragraphs(original?.text ?? ""), [original]);
  const [selected, mark] = useState<Citation>();
  const pieces = original ? [] : blocks(item);
  const headline = hasSummaryLabel(item) ? item.story.title : titleOf(item);
  const backward = () => change(-1);
  const [skipped, setSkipped] = useState(false);
  async function forward() {
    if (next) return change(1);
    if (more && !loading) setSkipped(await more());
  }
  const last = !next && (!more || loading);
  function jump(index: number | "source", citation?: Citation) {
    mark(citation);
    set(null);
    requestAnimationFrame(() => {
      const target =
        index === -1
          ? heading.current
          : heading.current
              ?.closest("article")
              ?.querySelector<HTMLElement>(
                index === "source"
                  ? "#room-origin"
                  : "#room-part-" + index + (citation ? " mark" : ""),
              );
      target?.focus({ preventScroll: true });
      target?.scrollIntoView({ block: "start" });
    });
  }
  function quote(citation: Citation) {
    const index = paragraphOf(parts, citation);
    if (index >= 0) jump(index, citation);
  }
  const showSource = () => (original ? jump("source") : set("source"));
  return (
    <>
      <header className="stream-bar">
        <button type="button" className="text-link" onClick={close}>
          <i className="ri ri-back" aria-hidden />
          返回列表
        </button>
        <Logo />
        <button
          type="button"
          className="icon-button"
          onClick={() => set("outline")}
          aria-label="文章目录"
        >
          <i className="ri ri-list" aria-hidden />
        </button>
      </header>
      <main className="stream-article">
        <article>
          <h1 tabIndex={-1} ref={heading}>
            {headline}
          </h1>
          <Byline
            item={item}
            onSource={showSource}
            detail
            onSentences={original ? () => set("sentences") : undefined}
          />
          {original && (
            <>
              {item.story.excerpt.trim() &&
                item.story.excerpt.trim() !== original.text.trim() && (
                  <aside className="room-abstract" aria-label="资讯摘录">
                    <strong>资讯摘录</strong>
                    <p>{item.story.excerpt}</p>
                  </aside>
                )}
              <OriginalText
                original={original}
                parts={parts}
                selected={selected}
              />
              <Origin
                original={original}
                parts={parts}
                label={item.time_info.label}
                jump={quote}
              />
            </>
          )}
          {"missing" in item.story && item.story.missing && (
            <p className="room-hint">原回答待补充</p>
          )}
          {!original && (item.original || !item.story.excerpt.trim()) && (
            <p className="room-hint">
              {item.original?.state === "ambiguous"
                ? "有多条原文与这条资讯相符，暂时无法确定是哪一条。"
                : "原文未提供"}
            </p>
          )}
          {item.original?.state === "missing" && item.story.excerpt.trim() && (
            <p className="room-hint">
              手机仅收到已核准的摘录。可在电脑端核对原文。
            </p>
          )}
          {pieces.map(({ label, body }, i) => (
            <section key={label} aria-label={label}>
              <h2 id={"room-part-" + i} tabIndex={-1}>
                {label}
              </h2>
              <p className="reading-copy">{body}</p>
            </section>
          ))}
          {!original && "kind" in item.story && (
            <ExternalSource url={item.original?.url ?? item.story.url}>
              查看原文
            </ExternalSource>
          )}
        </article>
        <div className="stream-jump">
          <button type="button" className="text-link" onClick={() => jump(-1)}>
            <i aria-hidden className="ri ri-up" />
            返回开头
          </button>
          <button type="button" className="text-link" onClick={close}>
            <i aria-hidden className="ri ri-left" />
            返回列表
          </button>
        </div>
        {skipped && !loading && !next && more && (
          <p className="room-hint" role="status">
            较早的一页没有匹配的文章。点「下一篇」继续查找。
          </p>
        )}
        <nav aria-label="相邻文章" className="stream-pager">
          <button type="button" disabled={!previous} onClick={backward}>
            <span>
              <i aria-hidden className="ri ri-left" />
              上一篇
            </span>
            <strong>{previous ? titleOf(previous) : "已经是第一篇"}</strong>
          </button>
          <button type="button" disabled={last} onClick={forward}>
            <span>
              下一篇
              <i aria-hidden className="ri ri-right" />
            </span>
            <strong>
              {next
                ? titleOf(next)
                : more
                  ? loading
                    ? "正在读取…"
                    : "继续读取更早内容"
                  : "已经是最后一篇"}
            </strong>
          </button>
        </nav>
      </main>
      <nav className="phone-nav" aria-label="文章导航">
        <button type="button" disabled={!previous} onClick={backward}>
          <CaretLeft size={20} aria-hidden />
          {previous ? "上一篇" : "首篇"}
        </button>
        <button type="button" onClick={showSource}>
          <i className="ri ri-source" aria-hidden />
          出处
        </button>
        {CompanionView && original && hasCompanionSource(item) ? (
          <CompanionView
            startOpen={startVoice}
            text={original.text}
            parts={parts}
            jump={quote}
            lookup={lookup}
            watch={watch}
          />
        ) : (
          <VoiceLookup lookup={lookup} />
        )}
        <button type="button" onClick={settings} aria-label="阅读设置">
          <i aria-hidden className="ri ri-sliders" />
          设置
        </button>
        <button type="button" disabled={last} onClick={forward}>
          <CaretRight size={20} aria-hidden />
          {next ? "下一篇" : !more ? "末篇" : loading ? "读取中…" : "下一篇"}
        </button>
      </nav>
      {original && sheet === "sentences" && (
        <SentenceReader parts={parts} jump={quote} close={() => set(null)} />
      )}
      {sheet === "source" && <Source item={item} close={() => set(null)} />}
      {sheet === "outline" && (
        <Modal title="文章目录" variant="room-sheet" onClose={() => set(null)}>
          <nav aria-label="文章段落" className="room-outline">
            <button type="button" onClick={() => jump(-1)}>
              {headline}
            </button>
            {parts.map((part, i) => (
              <button key={part.start} type="button" onClick={() => jump(i)}>
                {paragraphTitle(part, i)}
              </button>
            ))}
            {original && (
              <button type="button" onClick={() => jump("source")}>
                原文与出处
              </button>
            )}
            {pieces.map(({ label }, i) => (
              <button type="button" key={label} onClick={() => jump(i)}>
                {label}
              </button>
            ))}
          </nav>
        </Modal>
      )}
    </>
  );
}

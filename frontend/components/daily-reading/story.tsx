import { useState, useLayoutEffect, useRef, useMemo } from "react";
import * as api from "@/lib/reader-data";
import { historyEnabled, useHistoryEnabled } from "@/lib/history-visibility";
import { useAction, useRead, useDirty } from "../use-work";
import { ReadState } from "../work";
import { ArticleReader } from "../desktop-reader/article";
import { LocalReadout } from "../desktop-readout";
import { ActionNotice, sourceLabel } from "../read-ui";
import { ReportMarkdown } from "../report-markdown";
import { ReadError } from "@/lib/client";
import { byId, entry, write, decision, sameId } from "@/lib/operations";
import { journal } from "@/lib/journal";
import { Modal } from "../dialog";
import {
  relationLabel,
  storyTitle,
  Source,
  DailyGap,
  sourceTitle,
  ResearchGap,
  Stamp,
  DailyParagraphs,
  DailyCitation,
} from "./feed";

import type { CompanionPin } from "../companion-rail";
import { hasMarkup } from "@/lib/report-markdown";

export type ReadingTarget = api.Target & {
  source?: boolean;
  revision?: number;
  verified?: api.Detail | VerifiedExcerpt;
  fromFeed?: boolean;
};
type Controls = {
  desktop?: boolean;
  target: ReadingTarget;
  back: () => void;
  turn: (t: ReadingTarget) => void;
  onPin: (p: CompanionPin) => void;
  changed: (item: api.Story) => void;
  historyWritten: () => void;
  night: boolean;
  manage: (id: string, report?: api.DailyReport) => void;
};
export type VerifiedExcerpt = {
  citation: { body: string; title: string; start: number; end: number };
};

// Only a verified original pin or local lookup can request this path.
// Excluded parent reports and split sources are deliberately outside the feed.
// Do not retry a permission, validation, stale version or transport failure.
export async function recheckExcluded(
  cause: unknown,
  target: api.Target,
  signal: AbortSignal,
  knownTitle?: string,
): Promise<VerifiedExcerpt> {
  const span = target.highlight;
  if (
    !(cause instanceof ReadError) ||
    cause.status !== 404 ||
    cause.code !== "not_found" ||
    !cause.explicitCode ||
    signal.aborted ||
    !span ||
    !target.originalEdition ||
    !/^entry:[a-f0-9]{32}$/.test(target.link.key)
  )
    throw cause;
  const id = target.link.key.slice(6);
  const version = target.link.version;
  let title = knownTitle;
  if (title === undefined) {
    const row = await byId("library", id, entry, signal);
    if (row.version !== version) throw new ReadError("stale", 409);
    title = row.title;
  }
  if (signal.aborted) throw cause;
  const request = {
    id,
    version,
    edition_id: target.originalEdition,
    project_id: null,
    title,
    start: span.start,
    end: span.end,
    quote: span.quote,
  };
  const fresh = await api.post(
    "library/ask/reference",
    api.origin,
    request,
    signal,
  );
  if (
    signal.aborted ||
    fresh.id !== id ||
    fresh.edition_id !== target.originalEdition ||
    fresh.version !== version ||
    fresh.project_id !== null ||
    fresh.title !== title ||
    fresh.start !== span.start ||
    fresh.end !== span.end ||
    fresh.quote !== span.quote ||
    !api.exact(fresh.body, span)
  )
    throw new ReadError("stale", 409);
  const start = Array.from(fresh.body).slice(0, span.start).join("").length;
  return {
    citation: {
      body: fresh.body,
      title,
      start,
      end: start + span.quote.length,
    },
  };
}

function CitationPaper({
  data,
  back,
}: {
  data: VerifiedExcerpt["citation"];
  back: () => void;
}) {
  const focus = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    focus.current?.focus({ preventScroll: true });
    focus.current?.scrollIntoView({ block: "center" });
  }, []);
  return (
    <article className="reading-receipt">
      <button className="reading-return" onClick={back}>
        ← 返回原列表
      </button>
      <p>已核对原文与引用位置</p>
      <h1>{data.title}</h1>
      <div className="original reading-raw">
        {data.body.slice(0, data.start)}
        <mark ref={focus} tabIndex={-1}>
          {data.body.slice(data.start, data.end)}
        </mark>
        {data.body.slice(data.end)}
      </div>
      <button className="reading-return" onClick={back}>
        ← 返回原列表
      </button>
    </article>
  );
}

export function StoryPage(props: Controls) {
  const t = props.target;
  const { data, error, reload } = useRead(
    "story:" + t.link.key + ":" + t.link.version,
    async (s) =>
      t.verified ??
      api.loadDetail(t, s).catch((err: unknown) => recheckExcluded(err, t, s)),
  );
  if (!data)
    return (
      <div className="reading-interlude">
        <button className="reading-return" onClick={props.back}>
          ← 返回原列表
        </button>
        {error?.status === 409 ||
        error?.status === 422 ||
        error?.status === 404 ? (
          <p role="alert">原文或阅读顺序已变化，请返回列表重新核对。</p>
        ) : (
          <ReadState error={error} reload={reload} />
        )}
      </div>
    );
  if ("citation" in data)
    return <CitationPaper data={data.citation} back={props.back} />;
  return <Paper {...props} d={data} />;
}

// A selection is valid only when it can be mapped to the unmodified source.
// Index by UTF-16 in the DOM and by Unicode code point in the API.
export function passageAt(node: HTMLElement, body: string) {
  const selection = window.getSelection();
  if (
    !selection ||
    selection.rangeCount !== 1 ||
    selection.isCollapsed ||
    node.textContent !== body
  )
    return null;
  const range = selection.getRangeAt(0);
  if (
    !node.contains(range.startContainer) ||
    !node.contains(range.endContainer)
  )
    return null;
  const prefix = document.createRange();
  prefix.selectNodeContents(node);
  prefix.setEnd(range.startContainer, range.startOffset);
  const start = prefix.toString().length;
  return api.selection(body, start, start + range.toString().length);
}
function rawLines(body: string) {
  let fenced = false;
  return Array.from(body.matchAll(/[^\n]+\n?|\n/g), (m) => {
    const line = m[0];
    const heading = !fenced && /^#{1,6}\s+\S/.test(line);
    if (/^\s*(```|~~~)/.test(line)) fenced = !fenced;
    return { start: m.index, line, heading };
  });
}
function ExactCopy({
  body,
  selected,
  choose,
}: {
  body: string;
  selected?: api.Passage;
  choose: (start: number, text: string) => void;
}) {
  const lines = useMemo(() => rawLines(body), [body]);
  const start = selected
    ? Array.from(body).slice(0, selected.start).join("").length
    : -1;
  const end = selected ? start + selected.quote.length : -1;
  return (
    <>
      {lines.map(({ line, start: offset, heading }) => {
        const lo = Math.max(0, start - offset),
          hi = Math.min(end - offset, line.length);
        const Tag = heading ? "h3" : "span";
        return (
          <Tag
            key={offset}
            data-chapter={heading || undefined}
            className="reading-line"
            onClick={() => {
              if (
                !window.getSelection()?.isCollapsed ||
                !line.trim() ||
                heading
              )
                return;
              choose(
                offset + line.length - line.trimStart().length,
                line.trim(),
              );
            }}
          >
            {hi > lo ? (
              <>
                {line.slice(0, lo)}
                <mark tabIndex={-1}>{line.slice(lo, hi)}</mark>
                {line.slice(hi)}
              </>
            ) : (
              line
            )}
          </Tag>
        );
      })}
    </>
  );
}

export async function createPin(detail: api.Detail, passage: api.Passage) {
  const daily = detail.item.daily_original;
  const report = daily?.report;
  async function reference() {
    if (!detail.daily_edition_id || daily?.state !== "available" || !report) {
      return api.checkedReference(detail, passage);
    }
    const changed = () => new ReadError("stale", 409);
    if (
      !api.exact(daily.text, passage) ||
      !detail.article_evidence?.origin_ids.includes(report.id)
    )
      throw changed();
    const receipt = await byId("library", report.id, entry);
    if (
      receipt.version !== report.version ||
      !receipt.sources.some((x) => x.source === "grok_daily")
    )
      throw changed();
    // The normalized story has no markdown bullet prefixes. Map only an
    // unambiguous unchanged paragraph, then let the backend verify its edition.
    const begin = Array.from(daily.text)
      .slice(0, passage.start)
      .join("").length;
    const left = daily.text.lastIndexOf("\n", begin - 1) + 1;
    const right = daily.text.indexOf("\n", begin);
    const line = daily.text.slice(left, right < 0 ? undefined : right);
    const off = receipt.body.indexOf(line);
    if (
      off < 0 ||
      off !== receipt.body.lastIndexOf(line) ||
      passage.quote.includes("\n")
    )
      throw changed();
    const point = off + begin - left;
    const match = api.selection(
      receipt.body,
      point,
      point + passage.quote.length,
    );
    if (!match || match.quote !== passage.quote) throw changed();
    return {
      reference: {
        id: report.id,
        version: report.version,
        edition_id: detail.daily_edition_id,
        start: match.start,
        end: match.end,
      },
      expected_quote: match.quote,
      confirm: true as const,
    };
  }
  const check = await reference();
  const kind = detail.daily_edition_id ? "original" : detail.body_kind;
  const saved = await api.post("reading/pins", api.identity, check);
  const verified = await api.get(
    "reading/pins/" + saved.id + "?version=" + saved.version,
    api.pin,
  );
  const r = verified.reference;
  if (
    verified.id !== saved.id ||
    verified.version !== saved.version ||
    verified.kind !== kind ||
    r.id !== check.reference.id ||
    r.edition_id !== check.reference.edition_id ||
    r.version !== check.reference.version ||
    verified.current_version !== check.reference.version ||
    verified.span.quote !== passage.quote ||
    r.start !== check.reference.start ||
    r.end !== check.reference.end ||
    verified.span.start !== check.reference.start ||
    verified.span.end !== check.reference.end
  )
    throw new ReadError("stale", 409);
  return { pin_id: verified.id, pin_version: verified.version };
}
function Quote({
  passage,
  d,
  onPin,
  close,
  notice,
}: {
  passage: api.Passage;
  d: api.Detail;
  onPin: Controls["onPin"];
  close: () => void;
  notice: (msg: string) => void;
}) {
  const [memo, edit] = useState("");
  const action = useAction();
  const leave = useDirty(Boolean(memo));
  function save(note: boolean) {
    if (!note && memo && !leave()) return;
    void action.submit(
      async () => {
        const link = await createPin(d, passage);
        if (note)
          await api.post("reading/notes", api.identity, {
            ...link,
            thought: memo,
            confirm: true,
          });
        return link;
      },
      (link) => {
        if (!note)
          onPin({
            id: link.pin_id,
            version: link.pin_version,
            label: storyTitle(d.item).slice(0, 80),
            scope: "selection",
          });
        notice(
          note
            ? "已保存到「我的摘记」。"
            : "已核对原句，可在伴读栏围绕此选段提问。",
        );
        close();
      },
    );
  }
  return (
    <Modal
      title="摘记原句"
      onClose={() => {
        if (!action.busy && leave()) close();
      }}
      variant="reading-modal"
    >
      <blockquote>{passage.quote}</blockquote>
      <label>
        我的想法
        <textarea
          value={memo}
          disabled={action.busy}
          placeholder="也可以只保留原句"
          rows={3}
          maxLength={1024}
          onChange={(e) => edit(e.target.value)}
        />
      </label>
      <ActionNotice error={action.error} />
      <div className="reading-actions">
        <button disabled={action.disabled} onClick={() => save(false)}>
          用原句问伴读
        </button>
        <button
          className="reading-primary"
          disabled={action.disabled}
          onClick={() => save(true)}
        >
          保存摘记
        </button>
      </div>
    </Modal>
  );
}

function Paper({
  d,
  desktop,
  target,
  turn,
  back,
  onPin,
  changed,
  historyWritten,
  night,
  manage,
}: Controls & { d: api.Detail }) {
  const [initial] = useState(() =>
    target.highlight && api.exact(d.body, target.highlight)
      ? target.highlight
      : undefined,
  );
  const [raw, setRaw] = useState(
    !!initial || (!d.daily_edition_id && !hasMarkup(d.body)),
  );
  const [highlight, mark] = useState(initial);
  const [quote, edit] = useState<api.Passage>();
  const [notice, say] = useState(
    initial || !target.highlight ? "" : "原句或版本已变化，请重新核对。",
  );
  const body = useRef<HTMLDivElement>(null);
  const source = useRef<HTMLHeadingElement>(null);
  const action = useAction();
  const canQuote = d.daily_edition_id
    ? d.item.daily_original?.state === "available" &&
      !!d.item.daily_original.text
    : !!d.entry_evidence?.body.edition_id &&
      ["original", "manual"].includes(d.body_kind) &&
      !!d.body;
  const quoteBody = d.daily_edition_id
    ? (d.item.daily_original?.text ?? "")
    : d.body;
  const hasHistory = useHistoryEnabled();
  const position = useRead(
    "position:" + d.item.key + ":" + hasHistory,
    async (signal) => {
      if (!hasHistory || !historyEnabled()) return null;
      const value = await api.post(
        "reading/history/locate",
        api.locationInfo,
        { key: d.item.key, source_version: d.item.version },
        signal,
      );
      if (value.key !== d.item.key || value.source_version !== d.item.version)
        throw new ReadError("stale", 409);
      return value;
    },
  );
  const place = hasHistory ? position.data : null;
  const daily = d.item.key.startsWith("article:");
  const original = d.item.daily_original;
  const hasBody = daily
    ? original?.state === "available" && !!original.text.trim()
    : !d.item.missing && !!d.body.trim();
  const report = original?.report;
  const sourceLink = api.externalLink(original?.url || d.url);
  function locateSource() {
    source.current?.scrollIntoView({ block: "start" });
    source.current?.focus({ preventScroll: true });
  }
  useLayoutEffect(() => {
    if (initial)
      body.current?.querySelector("mark")?.scrollIntoView({ block: "center" });
    else if (target.source) locateSource();
    else window.scrollTo({ top: 0, behavior: "instant" });
  }, [initial, target.source]);
  function choose(offset: number, text: string) {
    if (!canQuote) return;
    const chosen = api.selection(quoteBody, offset, offset + text.length);
    if (!chosen) {
      say("请在原文中选择不超过 320 字的原句。");
      return;
    }
    mark(chosen);
    edit(chosen);
    say("");
  }
  function capture() {
    if (!canQuote || !body.current) return;
    if (!raw) {
      setRaw(true);
      say("已打开原文。点段落，或选中不超过 320 字的原句。");
      return;
    }
    const p = passageAt(body.current, quoteBody);
    if (p && daily && p.quote.includes("\n")) {
      say("日报分条保留原段落位置，请在同一段内选择原句。");
      return;
    }
    if (p) {
      mark(p);
      edit(p);
      say("");
    } else if (!window.getSelection()?.isCollapsed)
      say("选文过长或跨出了原文，请重新选择 1 至 320 字。");
    else if (highlight) edit(highlight);
    else say("点段落，或选中不超过 320 字的原句。");
  }
  function neighbor(link: api.LinkItem | null) {
    if (!link) return;
    return {
      title: link.title || "未命名资料",
      open: () =>
        turn({
          link,
          scope: target.scope,
          snapshot: d.snapshot,
          anchor: target.anchor,
          fromFeed: true,
        }),
    };
  }
  const sequence = target.fromFeed
    ? { back, previous: neighbor(d.previous), next: neighbor(d.next) }
    : undefined;
  function progress() {
    if (!hasBody || !place || !body.current || !historyEnabled()) return;
    const rect = body.current.getBoundingClientRect();
    const pct = Math.max(
      0,
      Math.min(
        10000,
        Math.round(
          ((innerHeight - rect.top) / Math.max(rect.height, 1)) * 10000,
        ),
      ),
    );
    void action.submit(
      async () => {
        const saved = await api.send(
          "reading/history",
          api.visit,
          {
            key: d.item.key,
            source_version: d.item.version,
            confirm: true,
            position: pct,
            visit_version: place.visit_version,
          },
          "PUT",
        );
        if (
          saved.item.key !== d.item.key ||
          saved.item.version !== d.item.version ||
          saved.changed ||
          saved.position !== pct ||
          saved.version <= place.visit_version ||
          (place.visit_id && saved.id !== place.visit_id)
        )
          throw new ReadError("stale", 409);
        // The hidden history belongs to the reader, not this article. A slow
        // successful write must invalidate it even after the article unmounts.
        historyWritten();
        return saved;
      },
      (saved) => {
        position.install({
          ...place,
          visit_changed: false,
          visit_id: saved.id,
          position: saved.position,
          visit_version: saved.version,
        });
        say("已记住进度 " + Math.round(saved.position / 100) + "%。");
      },
    );
  }
  function favorite() {
    const item = d.item;
    const a = d.article_evidence;
    // A saved article may carry a personal recipe or project association.
    if (
      daily &&
      item.favorite &&
      !window.confirm(
        "取消这条资讯的收藏？如已整理方法或关联项目，这些内容会随收藏一并移除。原资讯和项目仍保留。",
      )
    )
      return;
    void action.submit(
      async () => {
        if (item.key.startsWith("entry:")) {
          const record = sameId(
            item.id,
            await write("library/" + item.id, entry, "PATCH", {
              ...decision(item),
              favorite: !item.favorite,
            }),
          );
          if (
            record.favorite === item.favorite ||
            record.version <= item.version
          )
            throw new ReadError("stale", 409);
          return {
            ...item,
            favorite: record.favorite,
            version: record.version,
          };
        }
        if (!a || a.id !== item.id || a.archived || !a.origin_ids.length)
          throw new ReadError("stale", 409);
        if (item.favorite) await journal.forget(item.id, a.saved_version);
        else
          await journal.save(item.id, {
            version: a.saved_version,
            project_id: a.project_id,
            article_version: item.version,
          });
        return { ...item, favorite: !item.favorite };
      },
      (updated) => changed(updated),
    );
  }
  return (
    <ArticleReader
      full
      night={night}
      label={daily ? "每日资讯" : api.tabNames[d.item.section]}
      sequence={sequence}
      back={back}
      actions={
        <button
          type="button"
          className="paper-save"
          aria-label={d.item.favorite ? "取消收藏" : "收藏"}
          title={d.item.favorite ? "取消收藏" : "收藏"}
          aria-pressed={d.item.favorite}
          onClick={favorite}
          disabled={action.disabled}
        >
          <i
            aria-hidden
            className={
              "sz-art " + (d.item.favorite ? "sz-favorite" : "sz-save")
            }
          />
        </button>
      }
      heading={
        <>
          <h1 className="sheet-title" tabIndex={-1}>
            {storyTitle(d.item)}
          </h1>
          <Source item={d.item} open={locateSource} />
          <div className="paper-tools">
            {hasBody &&
              (daily || ["original", "manual"].includes(d.body_kind)) && (
                <LocalReadout
                  desktop={desktop}
                  title="朗读原文"
                  className="paper-readout"
                  scope={d.item.key + ":" + d.item.version}
                  text={daily ? (original?.text ?? "") : d.body}
                />
              )}
            {canQuote && (
              <button onClick={capture}>
                <i className="sz-art sz-clip" aria-hidden />
                摘记原句
              </button>
            )}
            {hasHistory && (
              <button
                disabled={!place || action.disabled || !hasBody}
                onClick={progress}
              >
                记住进度
              </button>
            )}
            {hasBody && !!place?.visit_version && !place.visit_changed && (
              <button
                onClick={() => {
                  const node = body.current;
                  if (!node || !historyEnabled()) return;
                  window.scrollBy(
                    0,
                    node.getBoundingClientRect().top +
                      (node.offsetHeight * place.position) / 10000 -
                      innerHeight,
                  );
                }}
              >
                从 {Math.round(place.position / 100)}% 继续
              </button>
            )}
            {daily && raw && canQuote && (
              <button
                onClick={() => {
                  setRaw(false);
                  say("");
                }}
              >
                结束选段
              </button>
            )}
            {!daily && raw && hasMarkup(d.body) && (
              <button
                onClick={() => {
                  setRaw(false);
                  say("");
                }}
              >
                返回排版
              </button>
            )}
          </div>
          <ActionNotice
            error={action.error || position.error || null}
            retry={back}
          />
          {notice && (
            <p className="paper-notice" role="status">
              {notice}
            </p>
          )}
          {!daily && d.item.summary_kind === "ai" && d.item.summary && (
            <section className="paper-summary">
              <strong>
                <i className="sz-art sz-spark" aria-hidden />
                AI 总结
              </strong>
              <p>{d.item.summary}</p>
            </section>
          )}
        </>
      }
      sources={
        <>
          <h2
            ref={source}
            tabIndex={-1}
            className="reading-original"
            data-source-title={sourceTitle(d.item)}
          >
            {sourceTitle(d.item)}
          </h2>
          <p>
            {sourceLabel(d.item.source)} · <Stamp item={d.item} />
          </p>
          <DailyCitation item={d.item} link={sourceLink} />
          {d.original_title && d.original_title !== d.item.title && (
            <p>{d.original_title}</p>
          )}
          {d.entry_evidence?.sources.map((e, i) => (
            <p key={i}>
              {sourceLabel(e.source)} · {e.locator} ·{" "}
              {relationLabel(e.relation)}
            </p>
          ))}
          {sourceLink && (
            <a
              target="_blank"
              rel="noopener noreferrer"
              referrerPolicy="no-referrer"
              href={sourceLink}
            >
              {daily && !hasBody ? "查看来源链接" : "查看原文"} ↗
            </a>
          )}
          {report && (
            <button
              type="button"
              className="reading-report-link"
              onClick={() => manage(report.id, report)}
            >
              查看整份日报 · 第 {report.position} 条
            </button>
          )}
          {d.entry_evidence && (
            <button onClick={() => manage(d.item.id)}>在知识库打开</button>
          )}
        </>
      }
    >
      {daily ? (
        original?.state === "available" ? (
          <div
            className="original reading-raw"
            ref={body}
            onMouseUp={() => {
              if (raw && !window.getSelection()?.isCollapsed) capture();
            }}
          >
            {raw && canQuote ? (
              <ExactCopy
                body={original.text}
                selected={highlight}
                choose={choose}
              />
            ) : (
              <DailyParagraphs text={original.text} chapters />
            )}
          </div>
        ) : (
          <DailyGap detail={d} />
        )
      ) : d.item.missing ? (
        <ResearchGap reason={d.item.missing} />
      ) : !d.body ? (
        <p className="reading-gap">未提供原文，可在出处核对。</p>
      ) : (
        <>
          {d.body_kind === "excerpt" && (
            <p className="reading-caption">来源仅提供了摘录。</p>
          )}
          {raw ? (
            <div
              ref={body}
              className="original reading-raw"
              onMouseUp={() => {
                if (!window.getSelection()?.isCollapsed) capture();
              }}
              onKeyUp={(e) => {
                if (e.key === "Enter") capture();
              }}
            >
              <ExactCopy body={d.body} selected={highlight} choose={choose} />
            </div>
          ) : (
            <div
              ref={body}
              onMouseUp={() => {
                if (!window.getSelection()?.isCollapsed)
                  say("点「摘记原句」切到原文，核对后再保存。");
              }}
            >
              <ReportMarkdown text={d.body} term={target.scope.q} />
            </div>
          )}
        </>
      )}
      {quote && (
        <Quote
          passage={quote}
          d={d}
          onPin={onPin}
          close={() => edit(undefined)}
          notice={say}
        />
      )}
    </ArticleReader>
  );
}

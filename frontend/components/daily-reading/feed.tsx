import { useEffect, useRef, useState } from "react";
import { shortDay } from "@/lib/calendar";
import { ReadError } from "@/lib/client";
import {
  questionHeading,
  readableExcerpt,
  readableTitle,
} from "@/lib/readable";
import * as api from "@/lib/reader-data";
import { publicationLabel, sourceLabel } from "../read-ui";
import { useRead } from "../use-work";
import { ReadState } from "../work";
import { dailyFeed, type ProjectSignal } from "./organizer-data";
import { DailyChoice, DailyOrganizer, ProjectHint } from "./organizer";
import styles from "./organizer.module.css";

export const all: api.Scope = { section: "all", q: "" };
export type Open = (
  target: api.Target & { fromFeed?: boolean },
  source?: boolean,
) => void;
export function storyTitle(row: api.Story) {
  // Keep the published wording. Only fall back to an excerpt for a missing title.
  const title = row.title.trim();
  return !title || /^(?:#{1,6}\s|\||\*\*)|\]\(https?:|\n/.test(title)
    ? readableTitle(title, row.missing ? "" : row.summary)
    : title;
}
export function ResearchGap({ reason }: { reason: string }) {
  return (
    <p className="reading-gap">
      {reason === "ambiguous"
        ? "回答待核。同一轮有不同回答，暂不采作结论。"
        : "原回答待补充。已保留问题和出处。"}
    </p>
  );
}

export function Stamp({ item }: { item: api.Story }) {
  const info = item.time_info;
  return (
    <time dateTime={info.datetime ?? undefined} title={publicationLabel(info)}>
      {publicationLabel(info)}
    </time>
  );
}
export function relationLabel(value: string) {
  if (value === "supports") return "支持当前原文";
  if (value === "historical") return "仅对应历史版本";
  return "与当前原文的关系待核对";
}
export function dailyGap(item: api.Story) {
  return item.daily_original?.state === "ambiguous"
    ? "无法唯一对应原文"
    : "未提供该条原文";
}
export function sourceTitle(item: api.Story) {
  return item.key.startsWith("article:") &&
    item.daily_original?.state !== "available"
    ? "资料出处"
    : "原文与出处";
}

// A daily detail's body is the short catalogue copy, even if the full
// original is available. Only use it as an explicitly labelled fallback.
export function dailyFallback(detail: api.Detail) {
  const { body, item, body_kind } = detail;
  if (
    body.trim() &&
    body.trim() !== item.title.trim() &&
    body_kind !== "missing"
  ) {
    return {
      label: body_kind === "review" ? "待核对内容" : "已有摘录",
      text: body,
    };
  }
  if (
    item.summary_kind !== "missing" &&
    item.summary.trim() &&
    item.summary.trim() !== item.title.trim()
  )
    return {
      label: item.summary_kind === "ai" ? "AI 总结" : "已有摘录",
      text: item.summary,
    };
}

export function DailyGap({ detail }: { detail: api.Detail }) {
  const fallback = dailyFallback(detail);
  return (
    <div className="reading-news-gap">
      <p className="reading-gap">{dailyGap(detail.item)}</p>
      {fallback && (
        <p>
          {fallback.label} · {fallback.text}
        </p>
      )}
    </div>
  );
}

export function DailyParagraphs({
  text,
  chapters = false,
}: {
  text: string;
  chapters?: boolean;
}) {
  const lines = text.split("\n");
  // Keep source newlines in textContent. Never invent headings for unsigned text.
  return lines.map((line, i) => {
    const start = chapters && line.trim() && lines.length > 1;
    const title = start
      ? "第 " +
        (i + 1) +
        " 段 · " +
        Array.from(line).slice(0, 14).join("") +
        (Array.from(line).length > 14 ? "…" : "")
      : undefined;
    return (
      <span
        className="reading-paragraph"
        key={i}
        data-chapter={start || undefined}
        data-chapter-label={title}
      >
        {line}
        {i < lines.length - 1 ? "\n" : ""}
      </span>
    );
  });
}
function reportTitle(item: api.Story) {
  const title = item.daily_original?.report?.title.trim();
  // Unnamed exports can carry a legacy default title. It is not evidence
  // of a publisher. Keep paths and account handles off attribution lines.
  if (
    !title ||
    title === "每日资讯" ||
    title === "Grok Bot 每日资讯" ||
    /[\\/@]/.test(title)
  )
    return "";
  return title;
}
export function originLabel(item: api.Story) {
  const link = api.externalLink(item.daily_original?.url || "");
  if (link) return new URL(link).hostname;
  return reportTitle(item) || sourceLabel(item.source);
}
export function DailyCitation({
  item,
  link,
}: {
  item: api.Story;
  link?: string;
}) {
  if (!item.key.startsWith("article:")) return null;
  const report = item.daily_original?.report;
  const parts = [
    link && new URL(link).hostname,
    reportTitle(item),
    report && "第 " + report.position + " 条",
  ].filter(Boolean);
  return parts.length ? <p>{parts.join(" · ")}</p> : null;
}
export function Source({ item, open }: { item: api.Story; open: () => void }) {
  return (
    <div className="reading-byline">
      <button
        type="button"
        onClick={open}
        aria-label={"查看出处 · " + originLabel(item)}
        title={sourceLabel(item.source)}
      >
        {item.key.startsWith("article:") && <span>资讯 · </span>}
        <span className="reading-origin">{originLabel(item)}</span>
        <i className="sz-art sz-link" aria-hidden />
      </button>
      <span aria-hidden>·</span>
      <Stamp item={item} />
      {item.missing ? (
        <strong className="reading-warn">
          {item.missing === "ambiguous" ? "回答待核" : "原回答待补充"}
        </strong>
      ) : item.risk ? (
        <strong className="reading-warn" title={item.risk}>
          {item.risk}
        </strong>
      ) : item.corrected ? (
        <strong>本人修订</strong>
      ) : null}
      {item.favorite && (
        <span aria-label="已收藏" className="sz-art sz-favorite" role="img" />
      )}
    </div>
  );
}
export function Row({
  item,
  target,
  open,
  compact,
  hint,
  reset,
}: {
  item: api.Story;
  target: api.Target;
  open: Open;
  compact?: boolean;
  hint?: ProjectSignal;
  reset?: () => void;
}) {
  const daily = item.key.startsWith("article:");
  const research = !daily && item.section === "research";
  const title = research
    ? questionHeading(storyTitle(item), target.scope.q)
    : storyTitle(item);
  const original = item.daily_original;
  const report = original?.report;
  const number =
    compact && daily && report?.sectioned
      ? String(report.position).padStart(2, "0")
      : undefined;
  const excerpt = readableExcerpt(item.summary, target.scope.q);
  // Use a complete lead paragraph when the following text is a heading.
  // Search results keep the matching context, including later paragraphs.
  const lead = excerpt.split(/(?<=[。！？])；/u)[0];
  const summary = item.missing
    ? ""
    : !target.scope.q && item.summary_kind === "excerpt" && lead.length >= 21
      ? lead
      : excerpt.replace(/([。！？])；/gu, "$1");
  const source = <Source item={item} open={() => open(target, true)} />;
  return (
    <article
      className="reading-row"
      data-daily={daily || undefined}
      data-compact={compact || undefined}
      data-report-item={number}
      data-project-hint={!!hint || undefined}
    >
      {daily && <DailyChoice item={item} />}
      <button type="button" className="story-open" onClick={() => open(target)}>
        <h2 title={compact ? title : undefined}>
          {number && (
            <span aria-hidden="true" className="reading-item-number">
              {number}
            </span>
          )}
          {title}
        </h2>
        {!daily && summary && summary !== title && (
          <p className={research ? "research-answer" : undefined}>
            {research && (
              <span>{item.summary_kind === "ai" ? "AI 总结" : "回答摘录"}</span>
            )}
            {summary}
          </p>
        )}
      </button>
      {daily &&
        (original?.state === "available" ? (
          <div className="reading-news-copy">
            <DailyParagraphs text={original.text} />
          </div>
        ) : original || target.snapshot ? (
          <div className="reading-news-gap">
            <strong>{dailyGap(item)}</strong>
            {item.summary &&
              item.summary !== title &&
              item.summary_kind !== "missing" && (
                <p>
                  {item.summary_kind === "ai" ? "AI 总结" : "已有摘录"} ·{" "}
                  {item.summary}
                </p>
              )}
          </div>
        ) : null)}
      {compact && daily && original?.state === "available" ? (
        <div className="reading-row-footer">
          {source}
          <button
            type="button"
            aria-label={"阅读全文 · " + title}
            onClick={() => open(target)}
          >
            阅读全文 <span aria-hidden>›</span>
          </button>
        </div>
      ) : (
        source
      )}
      {daily &&
        original?.state === "available" &&
        item.summary_kind === "ai" && (
          <details className={styles.summary}>
            <summary>AI 整理 · 查看摘要</summary>
            <p>{item.summary}</p>
          </details>
        )}
      {hint && reset && <ProjectHint item={item} hint={hint} reset={reset} />}
    </article>
  );
}
type Slice = {
  setup?: () => void;
  scope: api.Scope;
  compact?: boolean;
  cursor?: string;
  snapshot?: string;
  lastDay?: string;
  open: Open;
  reset: () => void;
  onDay?: (day: string) => void;
  ancestors?: Set<string>;
};
export function Feed(props: Slice) {
  const list = <FeedPage {...props} />;
  return props.scope.daily_only && !props.cursor ? (
    <DailyOrganizer open={props.open} reset={props.reset}>
      {list}
    </DailyOrganizer>
  ) : (
    list
  );
}

function FeedPage({
  setup,
  scope,
  compact,
  cursor,
  snapshot,
  lastDay,
  open,
  reset,
  onDay,
  ancestors,
}: Slice) {
  const [append, more] = useState(false);
  const marker = useRef<HTMLButtonElement>(null);
  const { data, error, reload } = useRead(
    "reading-feed:" + JSON.stringify([scope, cursor, snapshot]),
    async (signal) => {
      const result = await api.post(
        "reading/feed",
        dailyFeed,
        { ...scope, limit: 20, cursor, snapshot },
        signal,
      );
      const ids = new Set(result.items.map((i) => i.key));
      if (
        (snapshot && result.snapshot !== snapshot) ||
        ids.size !== result.items.length ||
        result.items.some(
          (i) =>
            ancestors?.has(i.key) ||
            (scope.favorites_only && !i.favorite) ||
            !api.matchesSection(scope, i) ||
            (scope.day && scope.day !== i.day),
        ) ||
        (result.next_cursor &&
          (!result.items.length || result.next_cursor === cursor))
      )
        throw new ReadError("stale", 409);
      return result;
    },
  );
  useEffect(() => {
    if (data && !cursor) onDay?.(data.today);
  }, [data, cursor, onDay]);
  useEffect(() => {
    const node = marker.current;
    if (
      !node ||
      append ||
      !data?.next_cursor ||
      typeof IntersectionObserver === "undefined"
    )
      return;
    const io = new IntersectionObserver(
      (events) => {
        if (events.some((e) => e.isIntersecting)) more(true);
      },
      { rootMargin: "220px 0px" },
    );
    io.observe(node);
    return () => io.disconnect();
  }, [data, append]);
  if (!data)
    return (
      <ReadState
        error={error}
        reload={error?.status === 409 ? reset : reload}
      />
    );
  if (!data.items.length && !cursor)
    return (
      <div className="reading-empty">
        <h2>
          {scope.favorites_only
            ? "还没有收藏的文章"
            : scope.q
              ? "没有找到匹配的文章"
              : scope.daily_only
                ? "这个范围暂无已确认的资讯"
                : "这个范围暂时没有文章"}
        </h2>
        <p>
          {scope.q
            ? "试试其他关键词，或取消筛选。"
            : "可在知识库中查看已有资料和收件进度。"}
        </p>
        {setup && (
          <button type="button" onClick={setup}>
            添加资料来源
          </button>
        )}
        <button onClick={reset}>重新读取</button>
      </div>
    );
  return (
    <>
      {data.items.map((item, i) => {
        const day = i === 0 ? lastDay : data.items[i - 1].day;
        const target = {
          fromFeed: true,
          link: api.linkOnly(item),
          anchor: item.key,
          snapshot: data.snapshot,
          scope,
        };
        return (
          <div key={item.key}>
            {day !== item.day && item.day !== data.today && !scope.day && (
              <h3 className="reading-divider">
                {shortDay(
                  item.day,
                  item.day.slice(0, 4) !== data.today.slice(0, 4),
                )}
              </h3>
            )}
            <Row
              item={item}
              compact={compact}
              target={target}
              open={open}
              reset={reset}
              hint={
                scope.daily_only ? data.project_signals?.[item.key] : undefined
              }
            />
            {item.today_end && (
              <p className="reading-end">已读到今天最后一篇</p>
            )}
          </div>
        );
      })}
      {data.next_cursor ? (
        append ? (
          <Feed
            scope={scope}
            compact={compact}
            cursor={data.next_cursor}
            snapshot={data.snapshot}
            lastDay={data.items.at(-1)?.day}
            reset={reset}
            open={open}
            ancestors={
              new Set([...(ancestors ?? []), ...data.items.map((i) => i.key)])
            }
          />
        ) : (
          <button
            className="reading-more"
            ref={marker}
            onClick={() => more(true)}
          >
            继续阅读更早的文章
          </button>
        )
      ) : (
        <p className="reading-end">
          {scope.day ? "已读完这一天" : "已到最早一篇"}
        </p>
      )}
    </>
  );
}
export function Dates({
  scope,
  choose,
  before,
  snapshot,
}: {
  scope: api.Scope;
  choose: (day?: string) => void;
  before?: string;
  snapshot?: string;
}) {
  const [expanded, set] = useState(false);
  const { data, error, reload } = useRead(
    "calendar:" + JSON.stringify([scope, before, snapshot]),
    async (signal) => {
      const page = await api.post(
        "reading/feed/days",
        api.dates,
        { ...scope, day: undefined, before, snapshot, limit: 31 },
        signal,
      );
      if (snapshot && page.snapshot !== snapshot)
        throw new ReadError("stale", 409);
      return page;
    },
  );
  if (!data) return <ReadState error={error} reload={reload} />;
  return (
    <>
      {!before && (
        <button
          className="reading-date"
          aria-pressed={!scope.day}
          onClick={() => choose()}
        >
          全部日期
        </button>
      )}
      {data.days.map((d) => (
        <button
          className="reading-date"
          aria-pressed={scope.day === d.day}
          key={d.day}
          onClick={() => choose(d.day)}
        >
          {shortDay(d.day, true)} <small>{d.count} 篇</small>
        </button>
      ))}
      {data.next_before &&
        (expanded ? (
          <Dates
            scope={scope}
            choose={choose}
            before={data.next_before}
            snapshot={data.snapshot}
          />
        ) : (
          <button className="reading-more" onClick={() => set(true)}>
            更早日期
          </button>
        ))}
    </>
  );
}
export function History({
  open,
  before,
  compact = false,
}: {
  open: Open;
  before?: string;
  compact?: boolean;
}) {
  const { data, error, reload } = useRead(
    "reading-history:" + (before ?? ""),
    (s) =>
      api.post(
        "reading/history",
        api.visits,
        { before, limit: compact ? 5 : 20 },
        s,
      ),
  );
  const [expanded, set] = useState(false);
  if (!data) return <ReadState error={error} reload={reload} />;
  return (
    <>
      {!data.items.length && !before && !data.next_before && (
        <p className="reading-empty">
          在正文中点「记住进度」，就能从这里继续。
        </p>
      )}
      {data.items.map((v) => {
        const item = v.item;
        const t = { link: api.linkOnly(item), scope: all, anchor: item.key };
        return compact ? (
          <button key={v.id} className="reading-resume" onClick={() => open(t)}>
            {storyTitle(item)}
            <small>
              <Stamp item={item} />
            </small>
          </button>
        ) : (
          <div key={v.id}>
            <Row item={item} open={open} target={t} />
            <small className="reading-progress">
              {v.changed
                ? "条目版本有变化，请重新核对"
                : "已读 " + Math.round(v.position / 100) + "%"}
            </small>
          </div>
        );
      })}
      {data.next_before &&
        (!compact || !data.items.length) &&
        (expanded ? (
          <History open={open} before={data.next_before} compact={compact} />
        ) : (
          <button className="reading-more" onClick={() => set(true)}>
            更多记录
          </button>
        ))}
    </>
  );
}

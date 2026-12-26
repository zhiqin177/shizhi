import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from "react";
import { ExternalSource } from "@/components/edition";
import {
  ArrowLeft,
  ArrowRight,
  ArrowsClockwise,
  MagnifyingGlass,
  SlidersHorizontal,
  X,
} from "@/components/icons";
import { kindNames, labels, originNames } from "@/lib/calendar";
import type { Feed, Section, Slot } from "./projection";
import type { Reader } from "./session";

const tabs = {
  all: "全部",
  news: "AI 动态",
  tech: "技术深读",
  product: "产品方法",
  research: "研究问答",
};
export type Filters = {
  section: Section | "all";
  search: boolean;
  term: string;
};
export const defaults: Filters = { section: "all", search: false, term: "" };
export type ReturnPoint = { offset: number; focus?: number };

function sourceOf({ story }: Slot) {
  if ("kind" in story)
    return story.source || (story.kind && kindNames[story.kind]) || "";
  return (
    story.sources.map((s) => originNames[s]).join("、") ||
    (story.category && labels[story.category]) ||
    ""
  );
}
function titleOf({ story }: Slot) {
  return (
    story.title ||
    ("topic" in story && story.topic) ||
    story.excerpt ||
    "未命名内容"
  );
}
const normalize = (s: string) => s.normalize("NFKC").toLowerCase().trim();
export function visibleItems(pages: Feed[], filters: Filters) {
  const terms = normalize(filters.term).split(/\s+/).filter(Boolean);
  return pages
    .flatMap((p) => p.items)
    .filter((item) => {
      const { story, section } = item;
      if (
        story.state !== "available" ||
        !section ||
        (filters.section !== "all" && section !== filters.section)
      )
        return false;
      if (!terms.length) return true;
      const content = normalize(titleOf(item) + " " + story.excerpt);
      return terms.every((t) => content.includes(t));
    });
}
function Byline({ item }: { item: Slot }) {
  const { story, time_info: info } = item;
  const source = sourceOf(item);
  const label =
    info.basis === "daily" && source.endsWith("日报")
      ? info.label.replace(/^日报 · /, "")
      : info.label;
  const warning =
    "missing" in story
      ? story.missing
        ? "暂无可靠回答"
        : ""
      : story.kind === "lead"
        ? "待核线索"
        : "";
  return (
    <span className="stream-meta">
      {source && info.basis !== "confirmed" && <span>{source}</span>}
      {info.datetime ? (
        <time dateTime={info.datetime}>{label}</time>
      ) : (
        <span>时间未注明</span>
      )}
      {warning && <em>{warning}</em>}
      {story.late && <em>迟到收录</em>}
    </span>
  );
}

function Article({
  item,
  previous,
  next,
  change,
  close,
  settings,
  more,
  loading,
}: {
  item: Slot;
  previous?: Slot;
  next?: Slot;
  change: (by: number) => void;
  close: () => void;
  settings: () => void;
  more?: () => void;
  loading: boolean;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    window.scrollTo(0, 0);
    heading.current?.focus({ preventScroll: true });
  }, [item]);
  const { story } = item;
  return (
    <>
      <header className="stream-bar article-bar">
        <button type="button" className="text-link" onClick={close}>
          <ArrowLeft aria-hidden size={18} />
          返回
        </button>
        <strong>{item.section && tabs[item.section]}</strong>
        <button
          type="button"
          className="icon-button"
          onClick={settings}
          aria-label="调整字号和夜间模式"
        >
          <SlidersHorizontal size={20} />
        </button>
      </header>
      <main className="stream-article">
        <article>
          <h1 tabIndex={-1} ref={heading}>
            {titleOf(item)}
          </h1>
          <Byline item={item} />
          {story.excerpt && story.excerpt !== titleOf(item) && (
            <p>{story.excerpt}</p>
          )}
          {"kind" in story && (
            <>
              {story.method && (
                <>
                  <h2>方法</h2>
                  <p>{story.method}</p>
                </>
              )}
              {story.step && (
                <>
                  <h2>步骤</h2>
                  <p>{story.step}</p>
                </>
              )}
              <ExternalSource url={story.url}>查看原文</ExternalSource>
            </>
          )}
        </article>
        <nav aria-label="相邻文章" className="stream-pager">
          <button type="button" disabled={!previous} onClick={() => change(-1)}>
            <span>
              <ArrowLeft aria-hidden />
              上一篇
            </span>
            <strong>{previous ? titleOf(previous) : "已经是第一篇"}</strong>
          </button>
          <button
            type="button"
            disabled={!next && (!more || loading)}
            onClick={() => (next ? change(1) : more?.())}
          >
            <span>
              下一篇
              <ArrowRight aria-hidden />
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
    </>
  );
}

function FeedList({
  rows,
  filters,
  change,
  open,
  positionRef,
  more,
  loading,
  refresh,
}: {
  rows: Slot[];
  filters: Filters;
  change: (next: Filters) => void;
  open: (index: number) => void;
  positionRef: RefObject<ReturnPoint>;
  more?: () => void;
  loading: boolean;
  refresh: () => void;
}) {
  const search = useRef<HTMLInputElement>(null);
  const tail = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const searching = !!filters.term.trim();
  useLayoutEffect(() => {
    const point = positionRef.current;
    window.scrollTo(0, point.offset);
    if (point.focus !== undefined)
      list.current
        ?.querySelectorAll("button")
        .item(point.focus)
        ?.focus({ preventScroll: true });
    let offset = point.offset;
    const remember = () => {
      offset = window.scrollY;
    };
    window.addEventListener("scroll", remember, { passive: true });
    return () => {
      window.removeEventListener("scroll", remember);
      positionRef.current = { ...positionRef.current, offset };
    };
  }, [positionRef]);
  useEffect(() => {
    // Only a deliberate scroll continues the list. Empty searches and short
    // pages never trigger an unattended walk through the full collection.
    if (!more || loading || searching) return;
    let last = window.scrollY;
    const nearEnd = () => {
      const movingDown = window.scrollY > last;
      last = window.scrollY;
      if (
        movingDown &&
        tail.current &&
        tail.current.getBoundingClientRect().top <= window.innerHeight + 180
      )
        more();
    };
    window.addEventListener("scroll", nearEnd, { passive: true });
    return () => window.removeEventListener("scroll", nearEnd);
  }, [loading, more, searching]);
  function update(data: Partial<Filters>) {
    positionRef.current = { offset: 0 };
    window.scrollTo(0, 0);
    change({ ...filters, ...data });
  }
  return (
    <>
      <header className="stream-head">
        <div className="stream-top">
          <nav aria-label="内容分类">
            {(Object.keys(tabs) as Filters["section"][]).map((key) => (
              <button
                type="button"
                key={key}
                aria-pressed={filters.section === key}
                onClick={() => update({ section: key })}
              >
                {tabs[key]}
              </button>
            ))}
          </nav>
          <button
            type="button"
            className="icon-button"
            aria-label="搜索资讯"
            aria-expanded={filters.search}
            onClick={() => {
              update({ search: !filters.search, term: "" });
              if (!filters.search)
                requestAnimationFrame(() => search.current?.focus());
            }}
          >
            <MagnifyingGlass aria-hidden size={19} />
          </button>
        </div>
        {filters.search && (
          <div className="stream-search" role="search">
            <input
              type="search"
              ref={search}
              aria-label="搜索已加载的资讯"
              placeholder="搜索已加载的标题和摘要"
              value={filters.term}
              maxLength={128}
              autoComplete="off"
              spellCheck={false}
              onChange={(e) => update({ term: e.currentTarget.value })}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.preventDefault();
                  update({ search: false, term: "" });
                }
              }}
            />
            <button
              type="button"
              className="icon-button"
              aria-label="关闭搜索"
              onClick={() => update({ search: false, term: "" })}
            >
              <X size={18} />
            </button>
          </div>
        )}
      </header>
      <main aria-label="今日阅读">
        <h1 className="phone-sr">今日阅读</h1>
        {searching && (
          <p className="stream-count" role="status">
            已加载内容中找到 {rows.length} 条
          </p>
        )}
        <div className="stream-rows" ref={list}>
          {rows.map((row, i) => {
            const title = titleOf(row);
            return (
              <article key={i}>
                <h2>
                  <button
                    type="button"
                    onClick={() => {
                      positionRef.current = {
                        offset: window.scrollY,
                        focus: i,
                      };
                      open(i);
                    }}
                  >
                    {title}
                  </button>
                </h2>
                {row.story.excerpt && title !== row.story.excerpt && (
                  <p>{row.story.excerpt}</p>
                )}
                <Byline item={row} />
              </article>
            );
          })}
        </div>
        {!rows.length && (
          <div className="stream-empty" role="status">
            <h2>
              {searching
                ? "没有匹配的资讯"
                : filters.section === "all"
                  ? "暂无可阅读的内容"
                  : "该分类暂无内容"}
            </h2>
            {more && <p>可以继续查看更早的内容。</p>}
          </div>
        )}
        {more ? (
          <button
            className="stream-more"
            type="button"
            ref={tail}
            onClick={more}
            disabled={loading}
          >
            {loading
              ? "正在读取…"
              : searching
                ? "继续查找更早的内容"
                : "继续阅读更早内容"}
          </button>
        ) : (
          !!rows.length && <p className="stream-end">已读到最早一条</p>
        )}
      </main>
      <div className="stream-tools">
        <button className="text-link" type="button" onClick={refresh}>
          <ArrowsClockwise aria-hidden />
          刷新
        </button>
      </div>
    </>
  );
}

export function Stream({
  pages,
  reader,
  filters,
  change,
  positionRef,
  loading,
  settings,
}: {
  pages: Feed[];
  reader: Reader;
  filters: Filters;
  change: (filters: Filters) => void;
  positionRef: RefObject<ReturnPoint>;
  loading: boolean;
  settings: () => void;
}) {
  const rows = useMemo(() => visibleItems(pages, filters), [pages, filters]);
  const [selection, select] = useState<{ index: number; item: Slot } | null>(
    null,
  );
  const active =
    selection && rows[selection.index] === selection.item ? selection : null;
  if (selection && !active) select(null);
  const hasMore = !!pages.at(-1)?.next_page;
  useLayoutEffect(() => {
    if (!active && location.hash === "#article")
      history.replaceState(null, "", "#feed");
  }, [active]);
  useEffect(() => {
    const back = () => {
      if (location.hash !== "#article") select(null);
      else if (!active) history.replaceState(null, "", "#feed");
    };
    const escape = (e: KeyboardEvent) => {
      if (
        active &&
        e.key === "Escape" &&
        !document.querySelector("dialog[open]")
      )
        history.back();
    };
    window.addEventListener("popstate", back);
    window.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("popstate", back);
      window.removeEventListener("keydown", escape);
    };
  }, [active]);
  function open(index: number) {
    if (!active) history.pushState(null, "", "#article");
    select({ index, item: rows[index] });
  }
  if (active) {
    const { index, item } = active;
    const advance = async () => {
      await reader.more();
      const updated = reader.snapshot().feed;
      if (!updated || location.hash !== "#article") return;
      const fresh = visibleItems(updated, filters);
      if (fresh[index] === item && fresh[index + 1])
        select((current) =>
          current?.item === item
            ? { index: index + 1, item: fresh[index + 1] }
            : current,
        );
    };
    return (
      <Article
        item={item}
        previous={rows[index - 1]}
        next={rows[index + 1]}
        change={(by) => open(index + by)}
        close={() => history.back()}
        settings={settings}
        more={hasMore ? advance : undefined}
        loading={loading}
      />
    );
  }
  return (
    <FeedList
      rows={rows}
      filters={filters}
      change={change}
      open={open}
      positionRef={positionRef}
      more={hasMore ? reader.more : undefined}
      loading={loading}
      refresh={reader.refresh}
    />
  );
}

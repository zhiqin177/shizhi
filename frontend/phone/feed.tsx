import { hasCompanionSource, type ArticleCompanion } from "./article-companion";
import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from "react";
import { ArrowsClockwise, X } from "@/components/icons";
import { shortDay } from "@/lib/calendar";
import { Article, Byline, Source, sourceOf, titleOf } from "./story";
import { paragraphs } from "./original";
import { NightMode, VoiceLookup } from "./room-settings";
import type { WindowPage, Section, Slot } from "./projection";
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
  approved?: boolean;
};
export const defaults: Filters = { section: "all", search: false, term: "" };
export type ReturnPoint = { offset: number; focus?: number };

const normalize = (s: string) => s.normalize("NFKC").toLowerCase().trim();
const termsOf = (term: string) => normalize(term).split(/\s+/).filter(Boolean);

function firstMatchingPart(text: string, term: string) {
  const terms = termsOf(term);
  if (!terms.length) return -1;
  return paragraphs(text).findIndex(({ body }) => {
    const content = normalize(body);
    return terms.every((word) => content.includes(word));
  });
}
function confirmed(item: Slot) {
  return (
    item.story.state === "available" && item.time_info.basis === "confirmed"
  );
}

export function visibleItems(pages: WindowPage[], filters: Filters) {
  // The opt-in public-news projection may also carry the owner's separate,
  // approved notes. Keep those out of news, including search and next/previous.
  // Preserve the explicitly mixed reading order of the earlier feed contract.
  const separate = pages[0]?.schema_version === "phone.news.v1";
  const terms = termsOf(filters.term);
  return pages
    .flatMap((p): Slot[] => p.items)
    .filter((item) => {
      const { story, section } = item;
      if (
        story.state !== "available" ||
        (separate && confirmed(item) !== !!filters.approved) ||
        !section ||
        (filters.section !== "all" && section !== filters.section)
      )
        return false;
      if (!terms.length) return true;
      const content = normalize(
        [
          titleOf(item),
          story.title,
          story.excerpt,
          item.original?.state === "available" ? item.original.text : "",
          sourceOf(item),
          ...("kind" in story
            ? item.original
              ? [story.topic]
              : [story.topic, story.method, story.step]
            : []),
        ].join(" "),
      );
      return terms.every((t) => content.includes(t));
    });
}
function FeedList({
  approvals,
  rows,
  filters,
  change,
  open,
  folded,
  toggle,
  positionRef,
  more,
  loading,
  refresh,
  today,
}: {
  approvals: number;
  rows: Slot[];
  filters: Filters;
  change: (next: Filters) => void;
  open: (index: number, part?: number) => void;
  folded: ReadonlySet<Slot>;
  toggle: (row: Slot) => void;
  positionRef: RefObject<ReturnPoint>;
  more?: () => void;
  loading: boolean;
  refresh: () => void;
  today: string;
}) {
  const [source, setSource] = useState<Slot | null>(null);
  if (source && !rows.includes(source)) setSource(null);
  const yesterday = new Date(Date.parse(today + "T00:00:00Z") - 86_400_000)
    .toISOString()
    .slice(0, 10);
  const search = useRef<HTMLInputElement>(null);
  const tail = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const searching = !!filters.term.trim();
  const sections: Partial<Record<Filters["section"], string>> = filters.approved
    ? { all: "全部摘要", product: "项目摘要", research: "研究问答" }
    : tabs;
  useLayoutEffect(() => {
    const point = positionRef.current;
    window.scrollTo(0, point.offset);
    if (point.focus !== undefined)
      list.current
        ?.querySelectorAll<HTMLButtonElement>(".stream-title")
        .item(point.focus)
        ?.focus({ preventScroll: true });
    // Consume focus only on the direct return from a story. A subsequent
    // refresh may put a different approved row at the same ordinal.
    positionRef.current = { offset: point.offset };
    const remember = () => {
      positionRef.current = { offset: window.scrollY };
    };
    window.addEventListener("scroll", remember, { passive: true });
    return () => window.removeEventListener("scroll", remember);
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
            {(Object.keys(sections) as Filters["section"][]).map((key) => (
              <button
                type="button"
                key={key}
                aria-pressed={filters.section === key}
                onClick={() =>
                  update({
                    section: key,
                    approved:
                      filters.approved || (key === "research" && approvals > 0),
                  })
                }
              >
                {sections[key]}
              </button>
            ))}
          </nav>
          <button
            type="button"
            className="icon-button"
            aria-label={filters.approved ? "搜索已核准摘要" : "搜索资讯"}
            aria-expanded={filters.search}
            onClick={() => {
              update({ search: !filters.search, term: "" });
              if (!filters.search)
                requestAnimationFrame(() => search.current?.focus());
            }}
          >
            <i aria-hidden className="ri ri-search" />
          </button>
        </div>
        {filters.search && (
          <div className="stream-search" role="search">
            <input
              type="search"
              ref={search}
              aria-label={
                filters.approved ? "搜索已加载的摘要" : "搜索已加载的资讯"
              }
              placeholder="查找已加载的标题、内容或出处"
              value={filters.term}
              maxLength={128}
              autoComplete="off"
              spellCheck={false}
              onChange={(e) => update({ term: e.currentTarget.value })}
              onKeyDown={(e) => {
                if (e.key === "Escape" && !e.nativeEvent.isComposing) {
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
        {(approvals > 0 || filters.approved) && (
          <div className="stream-scope">
            <span>{filters.approved ? "已核准摘要" : "每日资讯"}</span>
            <button
              type="button"
              onClick={() =>
                update({ ...defaults, approved: !filters.approved })
              }
            >
              {filters.approved ? "返回每日资讯" : "已核准摘要 · " + approvals}
              <span aria-hidden> ›</span>
            </button>
          </div>
        )}
        {searching && (
          <p className="stream-count" role="status">
            已加载内容中找到 {rows.length} 条
          </p>
        )}
        <div className="stream-rows" ref={list}>
          {rows.map((row, i) => {
            const title = titleOf(row);
            const original =
              row.original?.state === "available" ? row.original : undefined;
            const expanded = !folded.has(row);
            const part =
              original && searching
                ? firstMatchingPart(original.text, filters.term)
                : -1;
            function read(match?: number) {
              positionRef.current = { offset: window.scrollY };
              open(i, match);
            }
            const prev = rows[i - 1]?.day;
            const prior = row.day && row.day < today && row.day !== prev;
            return (
              <div key={i}>
                {prior && prev === today && !searching && (
                  <div className="stream-day-end">
                    <strong>
                      <i className="ri ri-check" aria-hidden />
                      今日已更新至最新
                    </strong>
                    <span>继续下滑查看更多内容</span>
                  </div>
                )}
                {prior && row.day && (
                  <div className="stream-day">
                    {row.day === yesterday && <strong>昨天</strong>}
                    <time dateTime={row.day}>
                      {shortDay(
                        row.day,
                        row.day.slice(0, 4) !== today.slice(0, 4),
                      )}
                    </time>
                  </div>
                )}
                <article>
                  <h2>
                    <button
                      type="button"
                      className="stream-title"
                      onClick={() => read()}
                    >
                      {title}
                    </button>
                  </h2>
                  {original && (
                    <div className="stream-original-actions">
                      <button
                        type="button"
                        className="text-link"
                        aria-expanded={expanded}
                        aria-controls={"stream-copy-" + i}
                        onClick={() => toggle(row)}
                      >
                        {expanded ? "收起全文" : "展开全文"}
                      </button>
                      {part >= 0 && (
                        <button
                          type="button"
                          className="text-link"
                          onClick={() => read(part)}
                        >
                          定位第 {part + 1} 段
                        </button>
                      )}
                    </div>
                  )}
                  {original ? (
                    <div id={"stream-copy-" + i}>
                      {expanded ? (
                        <p className="stream-original reading-copy">
                          {original.text}
                        </p>
                      ) : (
                        row.story.excerpt.trim() &&
                        title !== row.story.excerpt &&
                        row.story.excerpt.trim() !== original.text.trim() && (
                          <p>
                            <span className="stream-excerpt">摘录</span>
                            {row.story.excerpt}
                          </p>
                        )
                      )}
                    </div>
                  ) : (
                    row.story.excerpt.trim() &&
                    title !== row.story.excerpt && <p>{row.story.excerpt}</p>
                  )}
                  <Byline item={row} onSource={() => setSource(row)} />
                </article>
              </div>
            );
          })}
        </div>
        {!rows.length && (
          <div className="stream-empty" role="status">
            <h2>
              {searching
                ? filters.approved
                  ? "没有匹配的摘要"
                  : "没有匹配的资讯"
                : filters.section === "all"
                  ? filters.approved
                    ? "暂无可查看的摘要"
                    : "暂无可阅读的内容"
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
      {source && rows.includes(source) && (
        <Source item={source} close={() => setSource(null)} />
      )}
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
  companion,
  reader,
  filters,
  change,
  positionRef,
  loading,
  settings,
  projects,
  dark,
  toggleNight,
}: {
  pages: WindowPage[];
  companion?: ArticleCompanion;
  reader: Reader;
  filters: Filters;
  change: (filters: Filters) => void;
  positionRef: RefObject<ReturnPoint>;
  loading: boolean;
  settings: (item?: Slot) => void;
  projects?: () => void;
  dark: boolean;
  toggleNight: () => void;
}) {
  const rows = useMemo(() => visibleItems(pages, filters), [pages, filters]);
  const origin = useRef<number | undefined>(undefined);
  // Fold only the exact granted row. A new item in its place always starts
  // expanded. Dropping a grant also releases the old reference immediately.
  const [folded, fold] = useState<ReadonlySet<Slot>>(() => new Set());
  if (folded.size) {
    const remaining = new Set(rows.filter((item) => folded.has(item)));
    if (remaining.size !== folded.size) fold(remaining);
  }
  function toggle(item: Slot) {
    const changed = new Set(folded);
    if (!changed.delete(item)) changed.add(item);
    fold(changed);
  }
  const [selection, select] = useState<{
    index: number;
    item: Slot;
    part?: number;
    voice?: boolean;
  } | null>(null);
  const active =
    selection && rows[selection.index] === selection.item ? selection : null;
  if (selection && !active) select(null);
  const viewed = active
    ? pages.findIndex((page) => page.items.includes(active.item))
    : -1;
  useLayoutEffect(() => {
    reader.viewing?.(viewed);
    return () => reader.viewing?.(-1);
  }, [reader, viewed]);
  const approvals = useMemo(
    () =>
      pages[0]?.schema_version === "phone.news.v1"
        ? pages.reduce((n, page) => n + page.items.filter(confirmed).length, 0)
        : 0,
    [pages],
  );
  const hasMore = !filters.approved && !!pages.at(-1)?.next_page;
  useLayoutEffect(() => {
    if (!active && location.hash === "#article")
      history.replaceState(null, "", "#feed");
  }, [active]);
  useEffect(() => {
    const back = () => {
      if (location.hash !== "#article") {
        // A refresh can revoke or replace a story at the same ordinal.
        // Transfer focus only on an explicit return from the active article.
        if (active && origin.current !== undefined) {
          positionRef.current = {
            ...positionRef.current,
            focus: origin.current,
          };
        }
        select(null);
      } else if (!active) history.replaceState(null, "", "#feed");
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
  }, [active, positionRef]);
  function open(index: number, part?: number, voice = false) {
    if (!active) {
      origin.current = index;
      history.pushState(null, "", "#article");
    }
    select({ index, item: rows[index], part, voice });
  }
  function lookup(term: string) {
    origin.current = undefined;
    positionRef.current = { offset: 0 };
    change({ section: "all", search: true, term, approved: filters.approved });
    if (active) history.back();
    else window.scrollTo(0, 0);
  }
  if (active) {
    const { index, item } = active;
    const advance = async () => {
      await reader.more();
      const updated = reader.snapshot().feed;
      if (!updated || location.hash !== "#article") return false;
      const fresh = visibleItems(updated, filters);
      if (fresh[index] !== item) return false;
      if (!fresh[index + 1]) return updated.length > pages.length;
      select((current) =>
        current === active
          ? { index: index + 1, item: fresh[index + 1] }
          : current,
      );
      return false;
    };
    return (
      <Article
        key={index}
        initialPart={active.part}
        reader={reader}
        companion={companion}
        startVoice={active.voice}
        item={item}
        lookup={lookup}
        previous={rows[index - 1]}
        next={rows[index + 1]}
        change={(by) => open(index + by)}
        close={() => history.back()}
        settings={() => settings(item)}
        more={hasMore ? advance : undefined}
        loading={loading}
      />
    );
  }
  return (
    <>
      <FeedList
        approvals={approvals}
        today={pages[0].today}
        rows={rows}
        filters={filters}
        change={change}
        open={open}
        folded={folded}
        toggle={toggle}
        positionRef={positionRef}
        more={hasMore ? reader.more : undefined}
        loading={loading}
        refresh={reader.refresh}
      />
      <nav className="phone-nav" aria-label="阅读导航">
        <button
          type="button"
          aria-current="page"
          onClick={() => {
            positionRef.current = { offset: 0 };
            change(defaults);
            window.scrollTo(0, 0);
          }}
        >
          <i className="ri ri-today" aria-hidden />
          今日阅读
        </button>
        {projects ? (
          <button
            type="button"
            onClick={() => {
              positionRef.current = { offset: window.scrollY };
              projects();
            }}
          >
            <i className="ri ri-folder" aria-hidden />
            项目进度
          </button>
        ) : (
          <a href="#home">
            <i className="ri ri-folder" aria-hidden />
            简报
          </a>
        )}
        <VoiceLookup
          lookup={lookup}
          choices={
            companion && pages[0]?.schema_version === "phone.news.v1"
              ? rows.flatMap((item, index) =>
                  hasCompanionSource(item)
                    ? [
                        {
                          title: titleOf(item),
                          index,
                          open: () => open(index, undefined, true),
                        },
                      ]
                    : [],
                )
              : undefined
          }
        />
        <NightMode dark={dark} toggle={toggleNight} />
        <button type="button" onClick={() => settings(rows[0])}>
          <i aria-hidden className="ri ri-sliders" />
          阅读设置
        </button>
      </nav>
    </>
  );
}

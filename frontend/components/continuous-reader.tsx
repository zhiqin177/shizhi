"use client";
import { libraryReading } from "@/lib/reading-navigation";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Workspace, ReadState } from "./work";
import { useAction, useRead, useWorkspace } from "./use-work";
import { ActionNotice, Blank, Published } from "./read-ui";
import { LongRead } from "./reader-detail";
import { LibraryQuestion, NoteShelf, Sessions } from "./reader-companion";
import { ReaderSettings } from "./reader-settings";
import * as api from "@/lib/reader-data";
import { ReadError } from "@/lib/client";
import { answerGap } from "@/lib/library";
import type { Scope, Target, Story } from "@/lib/reader-data";

const ALL: Scope = { section: "all", q: "" };
const tabs = ["今日阅读", "阅读历史", "我的摘记", "伴读会话", "设置"] as const;
type Tab = (typeof tabs)[number];
type Select = (t: Target) => void;
function DateChoices({
  scope,
  choose,
  snapshot,
  before,
}: {
  scope: Scope;
  choose: (d: string) => void;
  snapshot?: string;
  before?: string;
}) {
  const [more, setMore] = useState(false);
  const request = { ...scope, day: undefined, snapshot, before, limit: 14 };
  const list = useRead(JSON.stringify(request), (s) =>
    api.post("reading/feed/days", api.dates, request, s),
  );
  if (!list.data) return <ReadState error={list.error} reload={list.reload} />;
  const rows = list.data;
  return (
    <>
      {rows.days.map(({ day, count }) => (
        <button
          key={day}
          type="button"
          aria-pressed={scope.day === day}
          onClick={() => choose(day)}
        >
          {day} <small>{count} 篇</small>
        </button>
      ))}
      {rows.next_before &&
        (more ? (
          <DateChoices
            scope={scope}
            choose={choose}
            snapshot={rows.snapshot}
            before={rows.next_before}
          />
        ) : (
          <button type="button" onClick={() => setMore(true)}>
            更早日期
          </button>
        ))}
    </>
  );
}
function Filters({
  scope,
  apply,
}: {
  scope: Scope;
  apply: (s: Scope) => void;
}) {
  const [q, setQ] = useState(scope.q);
  const [calendar, setCalendar] = useState(false);
  const list = useRead("project-filter", (s) =>
    api.get("reading/projects", api.projects, s),
  );
  return (
    <>
      <nav aria-label="阅读分类" className="rd-chips">
        {(Object.keys(api.tabNames) as api.Section[]).map((k) => (
          <button
            key={k}
            aria-pressed={scope.section === k}
            onClick={() => apply({ ...scope, section: k })}
          >
            {api.tabNames[k]}
          </button>
        ))}
      </nav>
      <form
        role="search"
        className="rd-filters"
        onSubmit={(e) => {
          e.preventDefault();
          apply({ ...scope, q: q.trim() });
        }}
      >
        <label className="rd-search">
          <span>查找</span>
          <input
            type="search"
            placeholder="标题、正文或关键词"
            aria-label="检索阅读资料"
            maxLength={140}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        <button className="rd-primary" type="submit">
          搜索
        </button>
        <select
          aria-label="按项目筛选"
          value={scope.project_id || ""}
          onChange={(e) =>
            apply({ ...scope, project_id: e.target.value || undefined })
          }
        >
          <option value="">全部项目</option>
          {list.data?.projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <button
          type="button"
          aria-expanded={calendar}
          onClick={() => setCalendar(!calendar)}
        >
          {scope.day || "按日查阅"}
        </button>
        {(scope.day ||
          scope.project_id ||
          scope.q ||
          scope.section !== "all") && (
          <button
            type="button"
            onClick={() => {
              setQ("");
              setCalendar(false);
              apply(ALL);
            }}
          >
            清除筛选
          </button>
        )}
      </form>
      {list.error && <ReadState error={list.error} reload={list.reload} />}
      {calendar && (
        <div className="rd-calendar" aria-label="已有资料的日期">
          <button
            onClick={() => {
              apply({ ...scope, day: undefined });
              setCalendar(false);
            }}
          >
            全部日期
          </button>
          <DateChoices
            key={JSON.stringify(scope)}
            scope={scope}
            choose={(day) => {
              apply({ ...scope, day });
              setCalendar(false);
            }}
          />
        </div>
      )}
    </>
  );
}

function FeedSlice({
  scope,
  open,
  cursor,
  snapshot,
  lastDay,
  reset,
}: {
  scope: Scope;
  open: Select;
  cursor?: string;
  snapshot?: string;
  lastDay?: string;
  reset: () => void;
}) {
  const [append, more] = useState(false);
  const bottom = useRef<HTMLButtonElement>(null);
  const req = { ...scope, cursor, snapshot, limit: 16 };
  const page = useRead(JSON.stringify(req), async (s) => {
    const data = await api.post("reading/feed", api.feed, req, s);
    if (
      (snapshot && snapshot !== data.snapshot) ||
      (data.next_cursor && (data.next_cursor === cursor || !data.items.length))
    )
      throw new ReadError("stale", 409);
    return data;
  });
  const result = page.data;
  useEffect(() => {
    if (
      !result?.next_cursor ||
      append ||
      !bottom.current ||
      !window.IntersectionObserver
    )
      return;
    const io = new IntersectionObserver(
      (list) => {
        if (list.some((x) => x.isIntersecting)) more(true);
      },
      { rootMargin: "190px" },
    );
    io.observe(bottom.current);
    return () => io.disconnect();
  }, [result, append]);
  if (!result)
    return (
      <ReadState
        error={page.error}
        reload={page.error?.status === 409 ? reset : page.reload}
      />
    );
  if (!result.items.length && !cursor)
    return (
      <Blank
        title="这个范围内还没有内容"
        detail="可以换个日期，或在资料来源中添加一份报告。"
      />
    );
  return (
    <>
      {result.items.map((item, i) => (
        <div key={item.key} className="rd-entry">
          {(i === 0 ? lastDay : result.items[i - 1]?.day) !== item.day && (
            <h2 className="rd-day">
              {item.day === result.today ? "今天 · " : ""}
              {item.day}
            </h2>
          )}
          <article className="rd-card">
            <button
              className="rd-article-link"
              onClick={() =>
                open({
                  link: api.linkOnly(item),
                  scope,
                  snapshot: result.snapshot,
                  anchor: item.key,
                })
              }
            >
              <h3>{item.title || "未命名资料"}</h3>
              {item.summary && <p>{item.summary}</p>}
            </button>
            <Published item={item} />
            {item.missing && (
              <p className="rd-subtle">{answerGap(item.missing).note}</p>
            )}
          </article>
          {item.today_end && <p className="rd-end">已读到今天最后一篇</p>}
        </div>
      ))}
      {result.next_cursor ? (
        append ? (
          <FeedSlice
            scope={scope}
            cursor={result.next_cursor}
            snapshot={result.snapshot}
            lastDay={result.items.at(-1)?.day}
            open={open}
            reset={reset}
          />
        ) : (
          <button ref={bottom} className="rd-more" onClick={() => more(true)}>
            继续读更早的资料
          </button>
        )
      ) : (
        <p className="rd-end">已到最早一篇</p>
      )}
    </>
  );
}

function History({
  open,
  before,
  refresh,
}: {
  open: Select;
  before?: string;
  refresh: () => void;
}) {
  const { data, error, reload } = useRead("history-" + before, (s) =>
    api.post("reading/history", api.visits, { before, limit: 20 }, s),
  );
  const [more, setMore] = useState(false);
  const action = useAction();
  if (!data) return <ReadState error={error} reload={reload} />;
  function read(item: Story) {
    open({ link: api.linkOnly(item), anchor: item.key, scope: ALL });
  }
  return (
    <>
      {!data.items.length && !before && (
        <Blank
          title="还没有记下阅读位置"
          detail="读文章时，点「记住进度」就能从这里继续读。"
        />
      )}
      <ActionNotice error={action.error} retry={refresh} />
      {data.items.map((v) => (
        <article className="rd-card" key={v.id}>
          <button className="rd-article-link" onClick={() => read(v.item)}>
            <h3>{v.item.title}</h3>
            <p>
              {v.changed
                ? "原文已变更，请重新核对"
                : "已读 " + Math.round(v.position / 100) + "%"}
            </p>
          </button>
          <div className="rd-actions">
            <Published item={v.item} />
            <button
              disabled={action.disabled}
              onClick={() => {
                if (window.confirm("移除这条阅读历史？原资料仍然保留。"))
                  void action.submit(
                    () =>
                      api.send(
                        "reading/history/" + v.id,
                        api.removed,
                        { version: v.version, confirm: true },
                        "DELETE",
                      ),
                    refresh,
                  );
              }}
            >
              移除历史
            </button>
          </div>
        </article>
      ))}
      {data.next_before &&
        (more ? (
          <History open={open} before={data.next_before} refresh={refresh} />
        ) : (
          <button onClick={() => setMore(true)}>更多记录</button>
        ))}
    </>
  );
}

function Reader() {
  const { demo } = useWorkspace();
  const [tab, select] = useState<Tab>("今日阅读");
  const [scope, apply] = useState<Scope>(ALL);
  const [revision, reset] = useState(0);
  const [target, setTarget] = useState<Target | null>(null);
  const [warn, message] = useState("");
  const scroll = useRef({ offset: 0, from: null as HTMLElement | null });
  const returning = useRef(false);
  useEffect(() => {
    const restore = () => {
      returning.current = false;
      setTarget(null);
      requestAnimationFrame(() => {
        scroll.current.from?.focus({ preventScroll: true });
        window.scrollTo({ top: scroll.current.offset, behavior: "instant" });
      });
    };
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, []);
  function open(t: Target) {
    if (!target) {
      scroll.current = {
        offset: window.scrollY,
        from: document.activeElement as HTMLElement | null,
      };
      window.history.pushState({ readerDetail: true }, "");
    }
    message("");
    setTarget(t);
    window.scrollTo({ top: 0, behavior: "instant" });
  }
  function leave() {
    if (returning.current) return;
    if (history.state?.readerDetail) {
      returning.current = true;
      history.back();
    } else setTarget(null);
  }
  const refresh = () => reset((v) => v + 1);
  const choose = (t: Tab) => {
    select(t);
    message("");
    refresh();
  };
  return (
    <div className="rd">
      <div hidden={!!target}>
        <header className="rd-head">
          <h1>连续阅读</h1>
          <nav aria-label="阅读空间" className="rd-tabs">
            {tabs
              .filter((t) => !demo || t === "今日阅读")
              .map((t) => (
                <button
                  key={t}
                  aria-pressed={t === tab}
                  onClick={() => choose(t)}
                >
                  {t}
                </button>
              ))}
          </nav>
        </header>
        {warn && (
          <p className="rd-notice" role="status">
            {warn}
          </p>
        )}
        {tab === "今日阅读" && (
          <div className="rd-layout">
            <section aria-label="连续阅读列表">
              <Filters
                scope={scope}
                apply={(s) => {
                  apply(s);
                  refresh();
                }}
              />
              <FeedSlice
                key={revision}
                scope={scope}
                open={open}
                reset={refresh}
              />
            </section>
            <aside className="rd-aside">
              <LibraryQuestion project={scope.project_id} open={open} />
              <p className="rd-tip">
                {demo
                  ? "正在试读虚构内容。打开本机资料库后可保存阅读位置和摘记。"
                  : "可按日期和项目筛选。打开资料后，选中一句原文即可提问或记下想法。"}
              </p>
              <div className="rd-links">
                <Link prefetch={false} href={libraryReading}>
                  知识库 ↗
                </Link>
                <Link prefetch={false} href="/projects">
                  项目进度 ↗
                </Link>
                <Link prefetch={false} href="/bookmarks">
                  收藏夹 ↗
                </Link>
              </div>
            </aside>
          </div>
        )}
        {tab === "阅读历史" && (
          <History key={revision} open={open} refresh={refresh} />
        )}
        {tab === "我的摘记" && (
          <NoteShelf key={revision} open={open} refresh={refresh} />
        )}
        {tab === "伴读会话" && <Sessions key={revision} open={open} />}
        {tab === "设置" && (
          <>
            <ReaderSettings page="技能库" />
            <ReaderSettings page="模型偏好" />
          </>
        )}
      </div>
      {target && (
        <LongRead
          key={target.link.key + ":" + target.link.version}
          target={target}
          open={open}
          back={leave}
          stale={() => {
            message("资料已发生变化，已重新载入。请核对最新版本。");
            refresh();
            leave();
          }}
        />
      )}
    </div>
  );
}

export function ContinuousReader() {
  return (
    <Workspace section="library">
      <Reader />
    </Workspace>
  );
}

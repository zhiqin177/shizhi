import { useState, useLayoutEffect } from "react";
import { ReadingDetails } from "../project-reading";
import projectStyles from "../project-start/portfolio.module.css";
import { ProjectDiscovery } from "../project-discovery";
import type { ProjectStart } from "../project-start";
import {
  ProjectOverview,
  ProjectToolbar,
  ProjectUpdates,
  useProjectUpdates,
} from "../project-start/portfolio";
import { useHistoryEnabled } from "@/lib/history-visibility";
import {
  type Scope,
  tabNames,
  todayScope,
  post,
  dates,
  type Target,
} from "@/lib/reader-data";
import { dateLabel, shortDay, stamp } from "@/lib/calendar";
import {
  folderLabel,
  followedGroups,
  getPortfolio,
  statusLabels,
} from "@/lib/project-reading";
import { useRead, useWorkspace } from "../use-work";
import { ReadState } from "../work";
import { DeskLink } from "../desk-navigation";
import { Feed, History, all, type Open } from "./feed";
import { FollowPicker } from "./follow-picker";
import { NoteShelf } from "./notes";
import { LibraryFilters } from "./library-filters";
import { Modal } from "../dialog";
import { labels, libraryManagement, type View } from "@/lib/reading-navigation";
export { labels, type View };
export type Location = {
  view: View;
  scope: Scope;
  project?: string;
  returnTop?: number;
  returnId?: string;
};
export function readingLocation(start: string | null): Location {
  if (typeof window === "undefined") return initialView(start);
  const match = /^#reading-([a-z]+)(?:\/([a-f0-9]{32}))?$/.exec(
    window.location.hash,
  );
  // A completed import can take the user straight to the research section.
  if (start === "today" && window.location.hash === "#reading-research")
    return {
      ...initialView("today"),
      scope: todayScope({ ...all, section: "research" }),
    };
  const place = initialView(match?.[1] || start);
  if (place.view !== "projects") return place;
  if (match?.[2]) return { ...place, project: match[2] };
  const { szPortfolioTop: top, szPortfolioId: id } = window.history.state ?? {};
  return Number.isFinite(top) &&
    top >= 0 &&
    typeof id === "string" &&
    /^[a-f0-9]{32}$/.test(id)
    ? { ...place, returnTop: top, returnId: id }
    : place;
}
export function initialView(view: string | null): Location {
  const selected =
    view && Object.hasOwn(labels, view) ? (view as View) : "today";
  return {
    view: selected,
    scope:
      selected === "saved"
        ? { ...all, favorites_only: true }
        : selected === "today"
          ? todayScope(all)
          : all,
  };
}
export function Search({
  close,
  apply,
  scope,
  open,
}: {
  close: () => void;
  apply: (scope: Scope) => void;
  scope: Scope;
  open: Open;
}) {
  const [q, edit] = useState(scope.q);
  const [everywhere, setEverywhere] = useState(false);
  const hasHistory = useHistoryEnabled();
  const limited =
    !!scope.daily_only ||
    scope.section !== "all" ||
    !!scope.day ||
    !!scope.favorites_only;
  const hint = scope.daily_only
    ? "今日资讯"
    : scope.favorites_only
      ? "收藏"
      : "当前分类";
  return (
    <Modal title="搜索" variant="reading-modal" onClose={close}>
      <form
        className="reading-query"
        onSubmit={(e) => {
          e.preventDefault();
          if (q.trim()) apply({ ...(everywhere ? all : scope), q: q.trim() });
        }}
      >
        <i className="sz-art sz-search" aria-hidden />
        <input
          data-initial
          aria-label="搜索标题、原文和资料"
          placeholder="搜索标题、原文和资料"
          type="search"
          value={q}
          onChange={(e) => edit(e.target.value)}
          maxLength={140}
        />
        <button disabled={!q.trim()}>搜索</button>
      </form>
      {limited && (
        <div className="reading-search-scope" aria-label="搜索范围">
          <button
            aria-pressed={!everywhere}
            onClick={() => setEverywhere(false)}
          >
            {hint}
            {scope.section !== "all" ? " · " + tabNames[scope.section] : ""}
          </button>
          <button aria-pressed={everywhere} onClick={() => setEverywhere(true)}>
            整个知识库
          </button>
        </div>
      )}
      {hasHistory && (!limited || everywhere) && (
        <>
          <h3>接着读</h3>
          <History open={open} compact />
        </>
      )}
    </Modal>
  );
}
const categories = [
  ["news", "发布、实测与反馈", "globe"],
  ["tech", "模型边界与新技术", "layers"],
  ["product", "案例、访谈与评估", "book"],
  ["research", "已答和待补的提问", "quote"],
] as const;
function Category({
  group,
  scope,
  choose,
}: {
  group: (typeof categories)[number];
  scope: Scope;
  choose: (scope: Scope) => void;
}) {
  const [section, detail, art] = group;
  const range = { ...scope, section };
  const days = useRead("index:" + JSON.stringify(range), (s) =>
    post("reading/feed/days", dates, { ...range, limit: 50 }, s),
  );
  const count = days.data?.days.reduce((total, d) => total + d.count, 0);
  const today =
    days.data?.days.find((d) => d.day === days.data?.today)?.count ?? 0;
  return (
    <button className="reading-category" onClick={() => choose(range)}>
      <strong>
        <span>
          <i aria-hidden className={"sz-art sz-" + art} />
        </span>
        {tabNames[section]}
        <i aria-hidden className="sz-art sz-forward" />
      </strong>
      <span>{detail}</span>
      <span>
        {days.error ? (
          "暂时无法统计"
        ) : days.data ? (
          <>
            <em>
              {count}
              {days.data.next_before ? " 篇以上" : " 篇"}
            </em>
            今天新增 {today} 篇
          </>
        ) : (
          "正在核对…"
        )}
      </span>
    </button>
  );
}
function Portfolio({
  location,
  enter: enterProject,
  start,
  reset,
}: {
  location: Location;
  enter: (id: string) => void;
  start?: (start: ProjectStart) => void;
  reset: () => void;
}) {
  const { data, error, reload, install } = useRead(
    "reading/projects",
    getPortfolio,
  );
  const { status, retry } = useProjectUpdates(data, install, !!start);
  // The status strip also changes the list's position. Restore once on return,
  // never on subsequent reads of the same portfolio.
  const ready = !!data && (!start || !!status);
  useLayoutEffect(() => {
    if (!ready || location.returnTop === undefined) return;
    const top = location.returnTop;
    const node = document.getElementById("project-link-" + location.returnId);
    node?.focus({ preventScroll: true });
    window.scrollTo({ top, behavior: "instant" });
    // A second unconditional restore would undo a new scroll after a resize.
    // Retry only if the first layout clamped the offset and nobody has moved.
    const reached = window.scrollY;
    if (Math.abs(reached - top) <= 1) return;
    const frame = requestAnimationFrame(() => {
      if (window.scrollY === reached)
        window.scrollTo({ top, behavior: "instant" });
    });
    return () => cancelAnimationFrame(frame);
  }, [ready, location]);
  if (!data) return <ReadState error={error} reload={reload} />;
  const groups = followedGroups(data.projects);
  return (
    <div
      className={"reading-portfolio" + (start ? " " + projectStyles.list : "")}
    >
      {start ? (
        <ProjectOverview
          projects={data.projects}
          start={start}
          status={status}
          retry={retry}
        />
      ) : (
        !groups.length && (
          <p className="reading-empty">
            暂无跟进中的项目。可从「选择跟进」中挑选已有项目。
          </p>
        )
      )}
      {groups.map((group) => (
        <section key={group.title} aria-label={group.title}>
          <p className="work-meta">
            {group.title} · {group.items.length} 项
          </p>
          {group.items.map((p) => (
            <article key={p.id}>
              <h2>
                <i className="sz-art sz-project" aria-hidden />
                {p.name}
                <a
                  id={"project-link-" + p.id}
                  href={"#reading-projects/" + p.id}
                  onClick={(e) => {
                    if (
                      e.button !== 0 ||
                      e.metaKey ||
                      e.ctrlKey ||
                      e.shiftKey ||
                      e.altKey
                    )
                      return;
                    e.preventDefault();
                    enterProject(p.id);
                  }}
                >
                  项目详情 ›
                </a>
              </h2>
              {p.intro && <p>{p.intro}</p>}
              <dl>
                <div>
                  <dt>当前进度</dt>
                  <dd>{p.stage || "未提供"}</dd>
                </div>
                <div>
                  <dt>
                    {p.recorded_status === "finished" ? "原定安排" : "下一步"}
                  </dt>
                  <dd>{p.next_step || "未提供"}</dd>
                </div>
                <div>
                  <dt>截止日</dt>
                  <dd>
                    {p.due ? (
                      <time dateTime={p.due}>
                        {shortDay(
                          p.due,
                          p.due.slice(0, 4) !== data.today.slice(0, 4),
                        )}
                      </time>
                    ) : (
                      "未提供"
                    )}
                  </dd>
                </div>
              </dl>
              <footer>
                <strong>
                  {p.recorded_status
                    ? statusLabels[p.recorded_status]
                    : "待确认"}
                </strong>
                {p.folder_check && <span>{folderLabel(p)}</span>}
                {!start && !!p.pending && <span>{p.pending} 项待核对</span>}
                <time>{stamp(p.updated_at)} 更新</time>
              </footer>
              {start && (
                <ProjectUpdates project={p} status={status} start={start} />
              )}
            </article>
          ))}
        </section>
      ))}
      <div className={projectStyles.bottom}>
        <DeskLink href="/projects?manage=1">管理全部项目与待核对项 ›</DeskLink>
        {start && !!status?.checks?.roots.length && (
          <ProjectDiscovery
            compact
            changed={reset}
            enter={enterProject}
            recognize={() => start({ kind: "apps" })}
          />
        )}
        {start && !!data.projects.length && <FollowPicker onChange={reset} />}
      </div>
    </div>
  );
}
export function Sections({
  setup,
  location,
  go,
  open,
  search,
  calendar,
  reset,
  day,
  onDay,
  revision,
  historyVersion,
  enterProject,
  startProject,
  leaveProject,
}: {
  setup?: () => void;
  location: Location;
  go: (loc: Location) => void;
  open: Open;
  search: () => void;
  calendar: () => void;
  reset: () => void;
  day: string;
  onDay: (day: string) => void;
  revision: number;
  historyVersion: number;
  enterProject: (id: string) => void;
  startProject?: (step: ProjectStart) => void;
  leaveProject: () => void;
}) {
  const { view, scope } = location;
  const { demo } = useWorkspace();
  const start =
    demo || process.env.NODE_ENV === "development" ? undefined : startProject;
  const hasHistory = useHistoryEnabled();
  const choose = (scope: Scope) => go({ view, scope });
  const notes = (target: Target) => open(target);
  const today = view === "today";
  const selected = scope.day || day;
  const inCategory = view === "library" && scope.section !== "all";
  if (view === "projects" && location.project)
    return (
      <section className="reading-project-detail">
        <button className="reading-return" onClick={leaveProject}>
          ← 返回在研项目
        </button>
        <ReadingDetails
          key={location.project}
          id={location.project}
          returnToList={leaveProject}
          nextProject={enterProject}
        />
      </section>
    );
  return (
    <>
      <header className="reading-head">
        {inCategory && (
          <button
            className="reading-return"
            aria-label="返回知识库"
            onClick={() => go(initialView("library"))}
          >
            <i aria-hidden className="sz-art sz-settings-back" />
          </button>
        )}
        <h1>{inCategory ? tabNames[scope.section] : labels[view]}</h1>
        {today && (
          <button
            className="reading-today"
            onClick={calendar}
            aria-label="按日期回看"
          >
            {selected ? dateLabel(selected).replace("，", "　·　") : "按日回看"}
          </button>
        )}
        {view === "projects" ? (
          start ? (
            <ProjectToolbar start={start} />
          ) : (
            <FollowPicker onChange={reset} />
          )
        ) : (
          <button
            className="reading-search"
            onClick={search}
            aria-keyshortcuts="Meta+k Control+k"
            aria-label="搜索"
          >
            <i aria-hidden className="sz-art sz-search" />
            {today && (
              <>
                <span>搜索</span>
                <kbd>⌘ K</kbd>
              </>
            )}
          </button>
        )}
      </header>
      {today && (
        <nav className="reading-tabs" aria-label="阅读分类">
          {(Object.keys(tabNames) as (keyof typeof tabNames)[]).map(
            (section) => (
              <button
                key={section}
                type="button"
                aria-pressed={scope.section === section}
                onClick={() => choose(todayScope({ ...scope, section }))}
              >
                {tabNames[section]}
              </button>
            ),
          )}
        </nav>
      )}
      {inCategory && (
        <LibraryFilters
          key={scope.section}
          scope={scope}
          choose={choose}
          calendar={calendar}
          revision={revision}
        />
      )}
      {!inCategory && (scope.q || scope.day) && (
        <div className="reading-caption" role="status">
          {scope.q && "搜索 “" + scope.q + "” "}
          {scope.day && shortDay(scope.day, true)}
          <button
            onClick={() =>
              choose(
                today
                  ? todayScope({ ...all, section: scope.section })
                  : initialView(view).scope,
              )
            }
          >
            清除筛选 ×
          </button>
        </div>
      )}
      {view === "library" && !inCategory && (
        <>
          <div className="reading-categories">
            {categories.map((group) => (
              <Category
                key={group[0]}
                group={group}
                scope={scope}
                choose={choose}
              />
            ))}
          </div>
          <div className="reading-heading">
            <h2>{scope.q ? "查询结果" : "最近入库"}</h2>
            <DeskLink href="/today?view=settings&panel=sources">
              收件进度 ›
            </DeskLink>
          </div>
          <div className="reading-sub">
            <DeskLink href={libraryManagement}>
              管理知识库、标签与筛选 ›
            </DeskLink>
          </div>
        </>
      )}
      {view === "projects" && (
        <Portfolio
          key={revision}
          location={location}
          enter={enterProject}
          start={start}
          reset={reset}
        />
      )}
      {view === "notes" && (
        <>
          <p className="reading-caption">点原句返回相应段落，摘记可撤销。</p>
          <div className="rd">
            <NoteShelf key={revision} open={notes} refresh={reset} />
          </div>
        </>
      )}
      {view === "history" && !hasHistory && (
        <p className="reading-caption">
          已关闭阅读历史，原有记录仍保留。
          <DeskLink href="/today?view=settings&panel=preferences">
            个人偏好
          </DeskLink>
        </p>
      )}
      {view === "history" && hasHistory && (
        <>
          <p className="reading-caption">点标题回到读过的文章。</p>
          <History key={revision + ":" + historyVersion} open={open} />
        </>
      )}
      {view === "saved" && (
        <p className="reading-caption">
          收藏的文章和资料{" "}
          <DeskLink href="/bookmarks?manage=1">管理收藏与方法 ›</DeskLink>
        </p>
      )}
      {(today || view === "library" || view === "saved") && (
        <div
          className={view === "library" && !inCategory ? "reading-catalog" : ""}
        >
          <Feed
            key={JSON.stringify([scope, revision])}
            compact={today}
            setup={
              today && scope.section === "all" && !scope.q && !scope.day
                ? setup
                : undefined
            }
            scope={scope}
            open={open}
            onDay={onDay}
            reset={reset}
          />
        </div>
      )}
      {view !== "today" && (
        <button
          className="reading-more"
          onClick={() => go(initialView("today"))}
        >
          回到今日阅读
        </button>
      )}
    </>
  );
}

"use client";
import {
  useCallback,
  useSyncExternalStore,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { MainNav, More } from "./navigation";
import { useDeskQuery } from "../desk-navigation";
import { Workspace, ReadState } from "../work";
import { Intake } from "../today";
import { FirstUse } from "../first-use";
import { ProjectSetup, type ProjectStart } from "../project-start";
import { route } from "@/lib/reading-navigation";
import { parseView } from "@/lib/today";
import { RecordView } from "../entry";
import { byId, entry } from "@/lib/operations";
import { useRead, useWorkspace } from "../use-work";
import { Modal } from "../dialog";
import { List } from "../icons";
import {
  CompanionRail,
  exactRange,
  type CompanionLocation,
  type CompanionPin,
} from "../companion-rail";
import { ReadError, explain } from "@/lib/client";
import * as api from "@/lib/reader-data";
import { revoked } from "@/lib/desk-reads";
import {
  Sections,
  Search,
  labels,
  initialView,
  readingLocation,
  type Location,
} from "./sections";
import { Settings } from "./settings";
import {
  relationLabel,
  Dates,
  all,
  Stamp,
  DailyGap,
  sourceTitle,
  ResearchGap,
  DailyCitation,
  type Open,
} from "./feed";
import { StoryPage, recheckExcluded, type ReadingTarget } from "./story";
import { sourceLabel } from "../read-ui";
import { loadAppearance } from "../desktop-reader/appearance";

type Overlay = "menu" | "search" | "date" | "tools";
type ReturnPoint = { top: number; button: HTMLElement | null };
// Reopen the exact receipt and version. Never use a similarly named report.
function Receipt({ report }: { report: api.DailyReport }) {
  const { data, error, reload } = useRead(
    "receipt:" + report.id + ":" + report.version,
    async (s) => {
      const result = await byId("library", report.id, entry, s);
      if (
        result.version !== report.version ||
        (result.title !== report.title && !result.corrected) ||
        !result.sources.some((r) => r.source === "grok_daily")
      ) {
        throw new ReadError("stale", 409);
      }
      return result;
    },
  );
  if (!data)
    return error?.status === 409 ? (
      <p role="alert">日报已变化，请返回并重新核对出处。</p>
    ) : (
      <ReadState error={error} reload={reload} />
    );
  return (
    <article className="reading-receipt">
      <p>资讯 · 原始日报 · 来自第 {report.position} 条</p>
      <h1>{data.title}</h1>
      {data.title !== report.title && <p>收录时的标题 · {report.title}</p>}
      <div className="reading-raw">{data.body}</div>
    </article>
  );
}
function SourceInfo({
  item,
  close,
  read,
  manage,
}: {
  item: ReadingTarget;
  close: () => void;
  read: () => void;
  manage: (id: string, report?: api.DailyReport) => void;
}) {
  const { data, error, reload } = useRead("source:" + item.link.key, (s) =>
    api.loadDetail(item, s),
  );
  const news = data?.item.daily_original;
  const report = news?.report;
  const link = data ? api.externalLink(news?.url || data.url) : undefined;
  return (
    <Modal
      title={data ? sourceTitle(data.item) : "资料出处"}
      variant="reading-modal"
      onClose={close}
    >
      {!data ? (
        <ReadState error={error} reload={reload} />
      ) : (
        <>
          <h3>{data.item.title}</h3>
          <p>
            {sourceLabel(data.item.source)} · <Stamp item={data.item} />
          </p>
          {data.entry_evidence?.sources.map((s, i) => (
            <p key={i}>
              {sourceLabel(s.source)} · {s.locator} ·{" "}
              {relationLabel(s.relation)}
            </p>
          ))}
          <DailyCitation item={data.item} link={link} />
          {data.item.key.startsWith("article:") ? (
            news?.state === "available" ? (
              <blockquote className="reading-raw">{news.text}</blockquote>
            ) : (
              <DailyGap detail={data} />
            )
          ) : data.item.missing ? (
            <ResearchGap reason={data.item.missing} />
          ) : (
            <blockquote>
              {data.item.summary || data.body.slice(0, 320)}
            </blockquote>
          )}
          <div className="reading-actions">
            {link && (
              <a
                href={link}
                target="_blank"
                referrerPolicy="no-referrer"
                rel="noopener noreferrer"
              >
                {data.item.key.startsWith("article:") &&
                news?.state !== "available"
                  ? "查看来源链接"
                  : "查看原文"}{" "}
                ↗
              </a>
            )}
            {report && (
              <button type="button" onClick={() => manage(report.id, report)}>
                查看整份日报 · 第 {report.position} 条
              </button>
            )}
            {data.entry_evidence && (
              <button type="button" onClick={() => manage(data.item.id)}>
                在知识库打开
              </button>
            )}
            <button type="button" className="reading-primary" onClick={read}>
              {data.item.missing ||
              (data.item.key.startsWith("article:") &&
                news?.state !== "available")
                ? "查看条目"
                : "阅读全文"}
            </button>
          </div>
        </>
      )}
    </Modal>
  );
}
function Reader({ start }: { start: string | null }) {
  const { deny, demo, discovery, firstUse } = useWorkspace();
  const [location, setLocation] = useState(() => readingLocation(start));
  const [intro, setIntro] = useState<boolean>(
    () =>
      !!(
        discovery &&
        firstUse &&
        location.view === "today" &&
        (!start || start === "today")
      ),
  );
  const [projectSetup, setProjectSetup] = useState<ProjectStart>();
  const [overlay, show] = useState<Overlay>();
  const [day, setDay] = useState("");
  const [record, showRecord] = useState<{
    id: string;
    report?: api.DailyReport;
  }>();
  const [origin, source] = useState<ReadingTarget>();
  const [target, setTarget] = useState<ReadingTarget>();
  const [pin, setPin] = useState<CompanionPin>();
  const [pinRequest, askAboutPin] = useState(0);
  const [opened, toggle] = useState(false);
  const [night, dark] = useState(() => loadAppearance().paper === "dark");
  const [revision, update] = useState(0);
  const [historyVersion, refreshHistory] = useState(0);
  const scroll = useRef<ReturnPoint>({ top: 0, button: null });
  const recordScroll = useRef(0);
  const returning = useRef(false);
  const generation = useRef(0);
  const stack = useRef<string[]>([]);
  const rail = useRef<HTMLDivElement>(null);
  const [top, setTop] = useState(false);
  const reset = useCallback(() => update((n) => n + 1), []);
  function remember() {
    scroll.current = {
      top: window.scrollY,
      button:
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null,
    };
  }
  function push() {
    const key = String(performance.timeOrigin) + "-" + ++generation.current;
    stack.current.push(key);
    // Only an opaque, per-page history marker. No question, document ID,
    // quote, search text or privileges are written to browser history.
    window.history.pushState({ szPanel: key }, "");
  }
  function enterProject(id: string) {
    if (!/^[a-f0-9]{32}$/.test(id)) return;
    const h = window.history,
      url = "#reading-projects/" + id;
    if (location.project) h.replaceState({ ...h.state }, "", url);
    else {
      h.replaceState(
        { ...h.state, szPortfolioTop: window.scrollY, szPortfolioId: id },
        "",
        "#reading-projects",
      );
      h.pushState({ szFromPortfolio: true }, "", url);
    }
    setLocation({ ...initialView("projects"), project: id });
    toggle(false);
    show(undefined);
    setPin(undefined);
    window.scrollTo({ top: 0, behavior: "instant" });
  }
  function leaveProject() {
    if (window.history.state?.szFromPortfolio === true) {
      window.history.back();
      return;
    }
    window.history.replaceState(
      { szSection: "projects" },
      "",
      "#reading-projects",
    );
    setLocation(initialView("projects"));
    window.scrollTo({ top: 0, behavior: "instant" });
  }
  function go(next: Location) {
    setIntro(false);
    setProjectSetup(undefined);
    if (location.project && next.view === "projects") {
      show(undefined);
      leaveProject();
      return;
    }
    if (next.view !== location.view) {
      // Keep filters and text only in component state. A view-only fragment
      // also lets a trip to project management return to the right section.
      window.history.pushState(
        { szSection: next.view },
        "",
        "#reading-" + next.view,
      );
    }
    setLocation(next);
    show(undefined);
    toggle(false);
    setPin(undefined);
    window.scrollTo({ top: 0, behavior: "instant" });
  }
  function turn(next: ReadingTarget) {
    setTarget({ ...next, revision: ++generation.current });
    setPin(undefined);
    source(undefined);
    show(undefined);
    toggle(false);
  }
  const open: Open = (next, asSource) => {
    if (!target && !origin) {
      remember();
      push();
    }
    show(undefined);
    if (asSource) {
      source(next);
      return;
    }
    turn(next);
  };
  const restore = useCallback(() => {
    returning.current = false;
    stack.current.pop();
    if (record) {
      showRecord(undefined);
      if (target) {
        requestAnimationFrame(() => window.scrollTo(0, recordScroll.current));
        return;
      }
    }
    source(undefined);
    setTarget(undefined);
    setPin(undefined);
    toggle(false);
    ++generation.current;
    requestAnimationFrame(() => {
      const { top, button } = scroll.current;
      if (button?.isConnected) button.focus({ preventScroll: true });
      window.scrollTo({ top, behavior: "instant" });
    });
  }, [record, target]);
  function back() {
    if (returning.current) return;
    if (
      stack.current.length &&
      window.history.state?.szPanel === stack.current.at(-1)
    ) {
      returning.current = true;
      window.history.back();
    } else restore();
  }
  function manage(id: string, report?: api.DailyReport) {
    recordScroll.current = window.scrollY;
    // An origin dialog is a transient step. Closing the record must return
    // straight to the invoking list, or back to the article if it was open.
    if (target) push();
    source(undefined);
    showRecord({ id, report });
    toggle(false);
    window.scrollTo({ top: 0, behavior: "instant" });
  }
  useEffect(() => {
    function pop() {
      if (stack.current.length) {
        restore();
        return;
      }
      if (window.location.pathname !== "/today") return;
      setIntro(false);
      setProjectSetup(undefined);
      setLocation(readingLocation(start));
      show(undefined);
      toggle(false);
    }
    function shortcut(e: KeyboardEvent) {
      if (
        (e.metaKey || e.ctrlKey) &&
        e.key.toLowerCase() === "k" &&
        !document.querySelector("dialog[open]") &&
        !record &&
        !target
      ) {
        e.preventDefault();
        show("search");
      }
      if (e.key === "Escape" && !document.querySelector("dialog[open]"))
        toggle(false);
    }
    const check = () => setTop(window.scrollY > 550);
    window.addEventListener("scroll", check, { passive: true });
    window.addEventListener("popstate", pop);
    document.addEventListener("keydown", shortcut);
    return () => {
      window.removeEventListener("scroll", check);
      window.removeEventListener("popstate", pop);
      document.removeEventListener("keydown", shortcut);
    };
  }, [record, target, restore, start]);
  useLayoutEffect(() => {
    if (!opened) return;
    const node = rail.current?.querySelector<HTMLTextAreaElement>("textarea");
    node?.focus({ preventScroll: true });
  }, [opened, pin]);
  async function locate(place: CompanionLocation, signal: AbortSignal) {
    if (record || origin) return false;
    const ticket = generation.current;
    const key = "entry:" + place.entryId;
    const same = target?.link.key === key;
    const request: ReadingTarget = {
      link: { key, title: place.title, version: place.version },
      scope: same ? target.scope : all,
      anchor: same ? target.anchor : key,
      snapshot: same ? target.snapshot : undefined,
      fromFeed: same ? target.fromFeed : false,
    };
    try {
      const detail = await api
        .loadDetail(request, signal)
        .catch((err: unknown) => {
          if (place.origin !== "original" || ticket !== generation.current)
            throw err;
          return recheckExcluded(
            err,
            { ...request, originalEdition: place.editionId, highlight: place },
            signal,
            place.title,
          );
        });
      if ("citation" in detail) {
        if (
          signal.aborted ||
          ticket !== generation.current ||
          !exactRange(detail.citation.body, place)
        )
          return false;
        if (!target) {
          remember();
          push();
        }
        turn({ ...request, verified: detail });
        return true;
      }
      const evidence = detail.entry_evidence;
      if (
        signal.aborted ||
        ticket !== generation.current ||
        !evidence ||
        place.entryId !== evidence.id ||
        place.editionId !== evidence.body.edition_id ||
        detail.body_kind !== place.origin ||
        !exactRange(detail.body, place)
      )
        return false;
      if (!target) {
        remember();
        push();
      }
      turn({
        ...request,
        verified: detail,
        highlight: { start: place.start, end: place.end, quote: place.quote },
      });
      return true;
    } catch (e) {
      if (!signal.aborted && revoked(explain(e))) deny(explain(e));
      return false;
    }
  }
  const nav = (
    <MainNav
      current={location.view}
      go={(key) => go(initialView(key))}
      night={night}
      theme={() => dark(!night)}
      tools={() => show("tools")}
    />
  );
  return (
    <div
      className="reading-shell"
      data-night={night}
      data-paper-open={!!target}
      data-rail-open={opened}
    >
      <a href="#daily-main" className="skip">
        跳到阅读内容
      </a>
      <nav
        className="reading-nav"
        aria-label="阅读导航"
        hidden={!!target || !!record}
      >
        {nav}
      </nav>
      <main
        id="daily-main"
        tabIndex={-1}
        className="reading-main"
        hidden={!!target || !!record}
      >
        <button
          type="button"
          aria-label="打开导航"
          className="reading-menu"
          onClick={() => show("menu")}
        >
          <List size={22} />
        </button>
        <Sections
          key={location.view}
          location={location}
          go={go}
          open={open}
          day={day}
          onDay={setDay}
          reset={reset}
          revision={revision}
          historyVersion={historyVersion}
          startProject={setProjectSetup}
          enterProject={enterProject}
          leaveProject={leaveProject}
          search={() => show("search")}
          calendar={() => show("date")}
          setup={discovery ? () => setIntro(true) : undefined}
        />
        {top && (
          <button
            className="reading-up"
            aria-label="回到顶部"
            onClick={() => window.scrollTo({ top: 0 })}
          >
            <i className="sz-art sz-up" aria-hidden />
          </button>
        )}
      </main>
      {target && (
        <main aria-label="文章全文" className="reading-paper" hidden={!!record}>
          <StoryPage
            desktop={!demo}
            key={target.revision}
            target={target}
            back={back}
            turn={turn}
            manage={manage}
            night={night}
            onPin={(p) => {
              setPin(p);
              askAboutPin((v) => v + 1);
              toggle(true);
            }}
            historyWritten={() => refreshHistory((v) => v + 1)}
            changed={(item) => {
              reset();
              if (location.view === "saved" && !item.favorite) {
                back();
                return;
              }
              turn({
                ...target,
                verified: undefined,
                highlight: undefined,
                link: api.linkOnly(item),
              });
            }}
          />
        </main>
      )}
      {record && (
        <main className="reading-record">
          <button className="reading-return" onClick={back}>
            ← 返回{target ? "正在阅读的文章" : labels[location.view]}
          </button>
          {record.report ? (
            <Receipt key={record.id} report={record.report} />
          ) : (
            <RecordView key={record.id} id={record.id} />
          )}
        </main>
      )}
      <button
        className="reading-rail-toggle"
        aria-expanded={opened}
        onClick={() => toggle(!opened)}
      >
        {opened ? "关闭伴读" : "伴读"}
      </button>
      <div ref={rail} className="reading-rail">
        <CompanionRail
          sessionKey={demo ? "sample" : "workspace"}
          page={target || record || location.project ? "reading" : "today"}
          pin={record ? null : pin}
          pinRequest={pinRequest}
          allowLibraryLookup={!demo}
          voiceInput={!demo}
          modelReading={!demo}
          voiceContext={JSON.stringify([
            location.view,
            location.project,
            target?.link.key,
            record?.id,
          ])}
          onLocate={locate}
          onAccessLost={(problem: ReadError) => deny(problem)}
        />
      </div>
      {intro &&
        discovery &&
        !demo &&
        (location.view === "today" ||
          (location.view === "projects" && !location.project)) &&
        !target &&
        !record &&
        !overlay &&
        !origin && (
          <FirstUse
            close={() => {
              setIntro(false);
              reset();
            }}
            open={(destination) => {
              setIntro(false);
              reset();
              go(
                destination === "research"
                  ? {
                      view: "today",
                      scope: api.todayScope({ ...all, section: "research" }),
                    }
                  : initialView(destination),
              );
            }}
            projects={(start, id) => {
              reset();
              go(initialView("projects"));
              if (start !== "list") setProjectSetup({ kind: start });
              if (id) enterProject(id);
            }}
          />
        )}
      {projectSetup &&
        location.view === "projects" &&
        !location.project &&
        !demo && (
          <ProjectSetup
            start={projectSetup}
            connect={() => {
              setProjectSetup(undefined);
              if (discovery) setIntro(true);
              else window.location.assign(route("sources"));
            }}
            cancel={() => {
              setProjectSetup(undefined);
              reset();
            }}
            complete={(id) => {
              setProjectSetup(undefined);
              reset();
              if (id) enterProject(id);
            }}
          />
        )}
      {overlay === "tools" && (
        <Modal
          title="更多工具"
          onClose={() => show(undefined)}
          variant="reading-modal"
        >
          <More />
        </Modal>
      )}
      {overlay === "search" && (
        <Search
          close={() => show(undefined)}
          open={open}
          apply={(scope) =>
            go({
              view:
                scope.daily_only ||
                (location.view === "today" && scope.section === "research")
                  ? "today"
                  : scope.favorites_only
                    ? "saved"
                    : "library",
              scope,
            })
          }
          scope={location.scope}
        />
      )}
      {overlay === "menu" && (
        <Modal
          title="阅读导航"
          onClose={() => show(undefined)}
          variant="reading-modal"
        >
          <nav className="reading-nav reading-drawer">{nav}</nav>
        </Modal>
      )}
      {overlay === "date" && (
        <Modal
          title="按日回看"
          onClose={() => show(undefined)}
          variant="reading-modal"
        >
          <Dates
            scope={location.scope}
            choose={(day) =>
              go({ ...location, scope: { ...location.scope, day } })
            }
          />
        </Modal>
      )}
      {origin && !record && (
        <SourceInfo
          item={origin}
          close={back}
          manage={manage}
          read={() => turn(origin)}
        />
      )}
    </div>
  );
}
function HomeContent({ view }: { view: string | null }) {
  // The public demo allows the same feed reads against its temporary database.
  // All other demo actions retain their server-side restrictions.
  if (view === "settings") return <Settings />;
  return <Reader start={view} />;
}
function observeHash(changed: () => void) {
  window.addEventListener("hashchange", changed);
  return () => window.removeEventListener("hashchange", changed);
}
function hasReceipt() {
  if (window.location.pathname !== "/today") return false;
  const target = parseView(window.location.hash.slice(1));
  return !!target && target !== "brief";
}
export function DailyHome({
  start,
}: { start?: "library" | "projects" | "saved" } = {}) {
  const params = useDeskQuery();
  const receipt = useSyncExternalStore(observeHash, hasReceipt, () => false);
  const view = start ?? params.get("view");
  if (!start && (view === "inbox" || receipt)) return <Intake />;
  return (
    <Workspace section="library" reading>
      <HomeContent view={view} />
    </Workspace>
  );
}

import { libraryReading } from "@/lib/reading-navigation";
import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { readableTitle } from "@/lib/readable";
import { clearFilters } from "@/lib/library";
import { WindowReader, type Place } from "./desktop-reader/catalogue";
import { adjacent, entryTitle } from "./desktop-reader/sequence";
import { Preview } from "./preview";
import { Find, type LookupPosition } from "./find";
import type { ReadError } from "@/lib/client";
import {
  activeProjects,
  highlights,
  labels,
  stamp,
  type Dashboard,
  type View,
} from "@/lib/today";
import { More } from "./daily-reading/navigation";
import { Modal } from "./dialog";
import { ArrowsClockwise, CaretRight, SignOut } from "./icons";
import { Entries, Highlights, Problem, ProjectRows, type Open } from "./lists";
import { ArticleInfo, EntryInfo, JobInfo, ProjectInfo } from "./reading";

type Props = {
  desk: Dashboard;
  view: View;
  today: string;
  open: Open;
  close: () => void;
  authLost: (reason: ReadError) => void;
  logout: () => void;
  signingOut: boolean;
  reload: () => void;
  children: ReactNode;
};
export function DeskDialog({
  desk,
  view,
  today,
  open,
  close,
  authLost,
  logout,
  signingOut,
  reload,
  children,
}: Props) {
  const [position, remember] = useState<LookupPosition>();
  const [page, setPage] = useState<Place>();
  const [origin, setOrigin] = useState<"recent" | "news">();
  const summary = useRef<HTMLParagraphElement>(null);
  const recent = useRef<{ scroll: number; id: string } | undefined>(undefined);
  // The mounted Today list owns its filter. Read its active choice once at
  // opening, never change it or put the choice in a URL or shared routing state.
  const [category] = useState(() => {
    if (typeof document === "undefined") return;
    const link = document.querySelector<HTMLAnchorElement>(
      ".recent a.open-library",
    );
    const selected = link && new URL(link.href).searchParams.get("category");
    return (Object.keys(labels) as (keyof typeof labels)[]).find(
      (k) => k === selected,
    );
  });
  const projects = activeProjects(desk);
  const live = desk.live.data;
  const entries = desk.library.data?.items;
  const job = desk.job.data;
  useEffect(() => {
    const saved = recent.current;
    const pane = summary.current?.closest(".modal-body");
    if (view !== "recent" || !saved || !pane) return;
    pane.scrollTop = saved.scroll;
    const index = entries?.findIndex((c) => c.id === saved.id) ?? -1;
    const rows = pane.querySelectorAll<HTMLElement>(".entry-row");
    rows[index]?.focus({ preventScroll: true });
    recent.current = undefined;
  }, [view, entries]);
  function returnToList() {
    setPage(undefined);
    close();
    if (position) open("find");
    else if (origin) open(origin);
  }
  function turn(place: Place) {
    setPage(place);
    open(`entry:${place.id}`);
  }
  function fromList(view: View) {
    if (view.startsWith("article:")) setOrigin("news");
    if (view.startsWith("entry:")) {
      setOrigin("recent");
      recent.current = {
        scroll: summary.current?.closest(".modal-body")?.scrollTop ?? 0,
        id: view.slice(6),
      };
    }
    open(view);
  }
  let label = "详情";
  let content: ReactNode = <p>这条记录已不可用，请返回今日。</p>;
  const fail = (message: string) => (
    <Problem message={message} retry={reload} />
  );
  if (view === "tools") {
    label = "更多工具";
    content = <More inDesk />;
  } else if (view === "menu") {
    label = "导航";
    content = (
      <>
        {children}
        <button className="sync-link" onClick={() => open("status")}>
          <ArrowsClockwise />
          同步情况
        </button>
        <button className="sync-link" disabled={signingOut} onClick={logout}>
          <SignOut />
          退出登录
        </button>
      </>
    );
  } else if (view === "find") {
    label = "查找本页与知识库";
    content = (
      <Find desk={desk} open={open} position={position} remember={remember} />
    );
  } else if (view === "next") {
    label = "跟进中的项目";
    content = desk.projects.error ? (
      fail(desk.projects.error.message)
    ) : projects.length ? (
      <ProjectRows projects={projects} today={today} open={open} />
    ) : (
      <p>暂无跟进中的项目。</p>
    );
  } else if (view === "recent") {
    label = "最近收录";
    content = desk.library.error ? (
      fail(desk.library.error.message)
    ) : entries?.length ? (
      <>
        <p className="quiet" ref={summary}>
          按最近更新排列，展示前 {entries.length} 条。
        </p>
        <Entries
          cards={entries}
          projects={projects}
          today={today}
          open={fromList}
        />
      </>
    ) : (
      <p>还没有收录资料。</p>
    );
  } else if (view === "status") {
    label = "同步情况";
    content = live ? (
      <>
        <div className="eyebrow">
          {desk.demo ? "隔离的虚构体验" : "个人资料库"} · 上海时间
        </div>
        <dl className="facts">
          <div>
            <dt>上次同步成功</dt>
            <dd>{live.last_success ? stamp(live.last_success) : "暂无记录"}</dd>
          </div>
          <div>
            <dt>有缺口的来源</dt>
            <dd>{live.incomplete} 个</dd>
          </div>
          <div>
            <dt>待核对变更</dt>
            <dd>{live.pending} 项</dd>
          </div>
          <div>
            <dt>下次出刊</dt>
            <dd>{stamp(live.next_at)}</dd>
          </div>
        </dl>
        <p className="quiet">刷新只读取本机已有记录，不重新采集或调用模型。</p>
        <button
          className="text-link"
          onClick={() => {
            close();
            reload();
          }}
        >
          <ArrowsClockwise size={17} />
          刷新今日
        </button>
      </>
    ) : (
      fail(desk.live.error.message)
    );
  } else if (view === "news") {
    label = "值得一读";
    content = <Highlights items={highlights(desk)} open={fromList} />;
  } else if (view === "job") {
    label = "摘要与引用";
    if (desk.job.error) content = fail(desk.job.error.message);
    else if (job) content = <JobInfo job={job} />;
  } else if (view.startsWith("entry:")) {
    label = "资料与出处";
    const id = view.slice(6);
    const start =
      page?.id === id ? page : { id, offset: position?.offset ?? 0 };
    if (position && (position.ids.includes(id) || page?.id === id)) {
      content = position.paged ? (
        <WindowReader
          start={start}
          filters={{ ...clearFilters, q: position.text.trim() }}
          back={returnToList}
          label="返回结果"
          open={turn}
        />
      ) : (
        <Preview
          ids={position.ids}
          titles={position.titles}
          term={position.text}
          id={id}
          select={(id) => open(`entry:${id}`)}
          back={returnToList}
        />
      );
    } else {
      const scope = (entries ?? []).filter(
        (c) => origin === "recent" || !category || c.category === category,
      );
      const index = scope.findIndex((c) => c.id === id);
      // Today's list already contains these cards. Read another window only
      // at its boundary or when the reader has moved past the loaded cards.
      const atBoundary =
        index >= 0 ? index === scope.length - 1 : page?.id === id;
      const expand =
        !origin &&
        atBoundary &&
        desk.library.data &&
        desk.library.data.total > desk.library.data.items.length;
      content = expand ? (
        <WindowReader
          start={start}
          filters={{ ...clearFilters, category: category ?? "" }}
          back={returnToList}
          open={turn}
        >
          {/* The existing detail link restores the scroll offset on mount.
              Wait for the footer before exposing that link on a return. */}
          {(sequence, loading) =>
            !loading && (
              <EntryInfo
                key={view}
                id={id}
                authLost={authLost}
                sequence={sequence}
                back={returnToList}
              />
            )
          }
        </WindowReader>
      ) : (
        <EntryInfo
          key={view}
          id={id}
          authLost={authLost}
          back={returnToList}
          sequence={adjacent(
            scope.map((c) => entryTitle(c)),
            index,
            (i) => open(`entry:${scope[i].id}`),
            returnToList,
          )}
        />
      );
    }
  } else if (view.startsWith("project:")) {
    label = "项目依据";
    const p = projects.find((p) => p.id === view.slice(8));
    if (desk.projects.error) content = fail(desk.projects.error.message);
    else if (p) content = <ProjectInfo project={p} />;
  } else if (view.startsWith("article:")) {
    label = "资讯摘录";
    const news = highlights(desk);
    const index = Number(view.slice(8));
    const shown = news.flatMap((item, i) =>
      !position || position.news.includes(i) ? [{ item, i }] : [],
    );
    const item = news[index];
    if (item)
      content = (
        <ArticleInfo
          item={item}
          sequence={adjacent(
            shown.map(({ item }) => readableTitle(item.title, item.excerpt)),
            shown.findIndex(({ i }) => i === index),
            (i) => open(`article:${shown[i].i}`),
            returnToList,
          )}
        />
      );
  }
  return (
    <Modal
      key={view}
      title={label}
      onClose={close}
      variant={
        view === "menu" || view === "tools"
          ? "reading-modal"
          : view === "find"
            ? "search-dialog"
            : ""
      }
    >
      {content}
      {view === "next" && (
        <Link prefetch={false} className="desk-cta" href="/projects?manage=1">
          管理全部项目 <CaretRight />
        </Link>
      )}
      {view === "recent" && (
        <Link prefetch={false} className="desk-cta" href={libraryReading}>
          搜索知识库 <CaretRight />
        </Link>
      )}
      {view === "status" && (
        <Link prefetch={false} className="desk-cta" href="/sources">
          管理资料来源 <CaretRight />
        </Link>
      )}
      {view === "job" && job && (
        <a className="desk-cta" href={"/models/jobs/" + job.id}>
          查看任务详情 <CaretRight />
        </a>
      )}
      {view.startsWith("project:") &&
        projects.some((p) => p.id === view.slice(8)) && (
          <a className="desk-cta" href={"/projects/" + view.slice(8)}>
            核对进度与历史 <CaretRight />
          </a>
        )}
    </Modal>
  );
}

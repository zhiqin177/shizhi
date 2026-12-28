"use client";

import Link from "next/link";
import { FocusList } from "./focus-list";
import { DiscoveryNotice } from "./discovery-notice";
import { ScanConsent } from "./scan-consent";
import { QuickCreate } from "./tools";
import { DeskLink, Sidebar } from "./desk-navigation";
import { WorkLinks } from "./work-links";
import { useDesk } from "./use-desk";
import { WorkspaceContext } from "./use-work";
import { Logo } from "./brand";
import { Highlights, Problem, SectionHead, type Open } from "./lists";
import { DeskDialog } from "./sheets";
import {
  ArrowRight,
  ArrowsClockwise,
  Laptop,
  List,
  MagnifyingGlass,
  MoonStars,
  Planet,
  Quotes,
  ShieldCheck,
  SignOut,
  Sun,
  SunHorizon,
  WifiSlash,
} from "./icons";
import {
  activeProjects,
  dateLabel,
  highlights,
  hm,
  intro,
  iso,
  jobState,
  stamp,
  type Dashboard,
} from "@/lib/today";

export function Navigation({
  desk,
  open,
  onHome,
}: {
  desk: Dashboard;
  open: Open;
  onHome: () => void;
}) {
  const pending = activeProjects(desk).reduce(
    (total, p) => total + p.pending,
    0,
  );
  return (
    <nav aria-label="今日导航" className="nav-links">
      <DeskLink href="/today" current close={onHome}>
        <SunHorizon weight="fill" />
        今日
      </DeskLink>
      <WorkLinks current="today" pending={pending}>
        {highlights(desk).length > 0 && (
          <button onClick={() => open("news")}>
            <Planet />
            值得一读
          </button>
        )}
        {desk.job.data && (
          <button onClick={() => open("job")}>
            <Quotes />
            摘要与引用
          </button>
        )}
      </WorkLinks>
    </nav>
  );
}
export function Today() {
  const state = useDesk();
  const {
    desk,
    failure,
    view,
    open,
    close,
    logout,
    reload,
    busy,
    signingOut,
    authLost,
  } = state;
  if (!desk)
    return (
      <main className="sr-feedback">
        <Logo />
        {failure ? (
          <>
            <WifiSlash size={32} />
            <h1>暂时无法打开今日</h1>
            <p role="alert">{failure.message}</p>
            <button onClick={reload} className="outline-action" disabled={busy}>
              重新连接
            </button>
          </>
        ) : (
          <p role="status">正在读取本机记录…</p>
        )}
      </main>
    );
  const live = desk.live.data;
  const projects = activeProjects(desk);
  const today = desk.projects.data?.today ?? (live ? iso(live.as_of) : "");
  const greeting =
    live && desk.projects.data ? intro(projects, live.as_of) : null;
  const pending = projects.filter((p) => p.pending > 0);
  const next = pending[0];
  const total = desk.library.data?.total;
  const news = highlights(desk);
  const DayIcon =
    live && Number(hm(live.as_of).slice(0, 2)) >= 18 ? MoonStars : Sun;
  const job = desk.job.data;
  const issueError = desk.live.error ?? desk.issue.error;
  const hasAside = !!(news.length || job || desk.job.error || issueError);
  const home = () => {
    if (view) close();
    window.scrollTo({ top: 0 });
  };
  return (
    <div className="desk">
      <a className="skip" href="#today">
        跳到今日内容
      </a>
      <Sidebar>
        <Logo />
        <Navigation desk={desk} open={open} onHome={home} />
        <div className="side-bottom">
          <button className="sync-link" onClick={() => open("status")}>
            <ArrowsClockwise size={19} />
            同步情况
          </button>
          <div className="account">
            <span>
              <Laptop size={19} aria-hidden />
            </span>
            <span>
              我的工作台<small>{desk.demo ? "虚构体验" : "本机私有"}</small>
            </span>
            <button
              className="icon-button"
              aria-label="退出登录"
              title="退出登录"
              disabled={signingOut}
              onClick={logout}
            >
              <SignOut size={19} />
            </button>
          </div>
        </div>
      </Sidebar>
      <div className="workspace">
        <header className="topbar">
          <div className="topbar-inner">
            <button
              aria-label="打开导航"
              className="mobile-only icon-button"
              onClick={() => open("menu")}
            >
              <List size={23} />
            </button>
            <span className="mobile-only">
              <Logo />
            </span>
            <button
              className="finder"
              onClick={() => open("find")}
              aria-keyshortcuts="Meta+k Control+k"
            >
              <MagnifyingGlass size={19} weight="light" aria-hidden />
              <span>查找项目、资讯和知识库</span>
              <kbd>⌘ K</kbd>
            </button>
            <button className="sync-time" onClick={() => open("status")}>
              <span
                className={
                  failure || desk.live.error || live?.incomplete
                    ? "attention"
                    : ""
                }
              />
              <span className="sr-only">查看同步情况，</span>
              {failure
                ? "连接中断"
                : desk.live.error
                  ? "同步状态未知"
                  : live?.last_success
                    ? "同步于 " + stamp(live.last_success, today)
                    : "暂无同步"}
            </button>
            <button
              onClick={reload}
              className="outline-action refresh"
              aria-label={busy ? "读取中" : "刷新已有内容"}
              disabled={busy || signingOut}
            >
              <ArrowsClockwise
                className={busy ? "spin" : ""}
                size={17}
                aria-hidden
              />
              <span>{busy ? "读取中" : "刷新"}</span>
            </button>
            <QuickCreate demo={!!desk.demo} />
          </div>
        </header>
        <main
          id="today"
          className={hasAside ? "today-grid" : "today-grid without-aside"}
          tabIndex={-1}
        >
          {failure && (
            <Problem
              message={failure.message + " 当前显示上次读取的记录。"}
              retry={reload}
            />
          )}
          <div className="today-main">
            <div className="intro">
              <span>
                <DayIcon size={20} aria-hidden />
                {today ? dateLabel(today) : "今日"}
                {desk.demo && <small>虚构体验</small>}
              </span>
              <h1>{greeting?.title ?? "今日安排"}</h1>
              {greeting && (
                <p>
                  {!projects.length && total
                    ? "你的知识库已有 " +
                      total.toLocaleString("zh-CN") +
                      " 条资料，最近收录的内容在下面。"
                    : greeting.hint}
                </p>
              )}
              {next && (
                <div className="review-prompt">
                  <Link
                    prefetch={false}
                    className="review-now"
                    href={"/projects/" + next.id}
                  >
                    核对「{next.name}」的新进度{" "}
                    <ArrowRight aria-hidden size={16} />
                  </Link>
                  {pending.length > 1 && (
                    <Link
                      prefetch={false}
                      href="/projects?scope=review"
                      className="text-link"
                    >
                      还有 {pending.length - 1} 个项目
                    </Link>
                  )}
                </div>
              )}
            </div>
            {!desk.demo && desk.discoveryPrompt != null && (
              <WorkspaceContext.Provider
                value={{ demo: false, deny: authLost }}
              >
                <ScanConsent
                  key={desk.discoveryPrompt}
                  version={desk.discoveryPrompt}
                  onRecheck={reload}
                />
              </WorkspaceContext.Provider>
            )}
            {!desk.demo &&
              desk.discoveryPrompt == null &&
              desk.discoveryCount != null && (
                <DiscoveryNotice count={desk.discoveryCount} />
              )}
            <FocusList desk={desk} open={open} today={today} retry={reload} />
          </div>
          <div className="today-right">
            {issueError && (
              <Problem message={issueError.message} retry={reload} />
            )}
            {(news.length > 0 || job || desk.job.error) && (
              <section className="worth">
                <SectionHead title="值得一读" />
                <Highlights items={news} open={open} />
                {job && (
                  <button className="highlight" onClick={() => open("job")}>
                    <span className="green-text">
                      <ShieldCheck size={17} />
                      虚构样例 <i>·</i> {jobState(job)}
                    </span>
                    <strong>
                      {job.purpose === "connection" ? "连接测试" : job.label} ·
                      查看引用
                    </strong>
                    <ArrowRight size={15} aria-hidden />
                  </button>
                )}
                {desk.job.error && (
                  <Problem message={desk.job.error.message} retry={reload} />
                )}
              </section>
            )}
          </div>
          <div className="sr-only" role="status">
            {busy ? "正在读取" : "已读取本机记录"}
          </div>
        </main>
      </div>
      {view && view !== "brief" && (
        <WorkspaceContext.Provider
          value={{ demo: !!desk.demo, deny: authLost }}
        >
          <DeskDialog
            {...{
              desk,
              view,
              open,
              close,
              logout,
              signingOut,
              reload,
              authLost,
              today,
            }}
          >
            <Navigation desk={desk} open={open} onHome={home} />
          </DeskDialog>
        </WorkspaceContext.Provider>
      )}
    </div>
  );
}

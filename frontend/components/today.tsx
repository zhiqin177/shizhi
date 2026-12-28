"use client";

import Link from "next/link";
import { FocusList } from "./focus-list";
import { DiscoveryNotice } from "./discovery-notice";
import { ScanConsent } from "./scan-consent";
import { QuickCreate } from "./tools";
import { Sidebar } from "./desk-navigation";
import { MainNav } from "./daily-reading/navigation";
import { useDesk } from "./use-desk";
import { WorkspaceContext } from "./use-work";
import { Logo } from "./brand";
import { Highlights, Problem, SectionHead, type Open } from "./lists";
import { DeskDialog } from "./sheets";
import {
  ArrowRight,
  ArrowsClockwise,
  List,
  MagnifyingGlass,
  MoonStars,
  Planet,
  Quotes,
  ShieldCheck,
  SignOut,
  Sun,
  WifiSlash,
} from "./icons";
import {
  activeProjects,
  dateLabel,
  highlights,
  hm,
  iso,
  jobState,
  stamp,
  type Dashboard,
} from "@/lib/today";

function Navigation({
  desk,
  open,
  account,
}: {
  desk: Dashboard;
  open: Open;
  account?: React.ReactNode;
}) {
  const pending = activeProjects(desk).reduce(
    (total, p) => total + p.pending,
    0,
  );
  return (
    <MainNav
      tools={() => open("tools")}
      account={account}
      shortcuts={
        <>
          {pending > 0 && (
            <Link prefetch={false} href="/projects?manage=1">
              待核对项目 · {pending}
            </Link>
          )}
          {highlights(desk).length > 0 && (
            <button onClick={() => open("news")}>
              <Planet />
              资讯线索
            </button>
          )}
          {desk.job.data && (
            <button onClick={() => open("job")}>
              <Quotes />
              摘要与引用
            </button>
          )}
        </>
      }
    />
  );
}
export function Intake() {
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
            <h1>暂时无法打开收录记录</h1>
            <p role="alert">{failure.message}</p>
            <button onClick={reload} className="outline-action" disabled={busy}>
              重新连接
            </button>
          </>
        ) : (
          <p role="status">正在读取收录记录…</p>
        )}
      </main>
    );
  const live = desk.live.data;
  const projects = activeProjects(desk);
  const today = desk.projects.data?.today ?? (live ? iso(live.as_of) : "");
  const pending = projects.filter((p) => p.pending > 0);
  const next = pending[0];
  const total = desk.library.data?.total;
  const news = highlights(desk);
  const DayIcon =
    live && Number(hm(live.as_of).slice(0, 2)) >= 18 ? MoonStars : Sun;
  const job = desk.job.data;
  const issueError = desk.live.error ?? desk.issue.error;
  const hasAside = !!(news.length || job || desk.job.error || issueError);
  return (
    <div className="reading-shell reading-management">
      <a className="skip" href="#today">
        跳到收录记录
      </a>
      <Sidebar>
        <Navigation
          desk={desk}
          open={open}
          account={
            <>
              <button onClick={() => open("status")}>
                <ArrowsClockwise />
                同步情况
              </button>
              <button disabled={signingOut} onClick={logout}>
                <SignOut />
                退出登录
              </button>
            </>
          }
        />
      </Sidebar>
      <div className="reading-tool-body">
        <header className="reading-tool-header">
          <div className="reading-tool-actions">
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
        <main id="today" className="work-main reading-intake" tabIndex={-1}>
          {failure && (
            <Problem
              message={failure.message + " 当前显示上次读取的记录。"}
              retry={reload}
            />
          )}
          <div className="reading-intake-log">
            <header className="reading-intake-title">
              <span>
                <DayIcon size={20} aria-hidden />
                {today ? dateLabel(today) : "今日"}
                {desk.demo && <small>虚构体验</small>}
              </span>
              <h1>收录与同步</h1>
              <p>
                核对各来源的收件记录和待处理事项。
                {total !== undefined &&
                  "已收录 " + total.toLocaleString("zh-CN") + " 条资料。"}
              </p>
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
            </header>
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
          {hasAside && (
            <aside className="reading-intake-extra">
              {issueError && (
                <Problem message={issueError.message} retry={reload} />
              )}
              {(news.length > 0 || job || desk.job.error) && (
                <section className="worth">
                  <SectionHead title="资讯线索与摘要" />
                  <Highlights items={news} open={open} />
                  {job && (
                    <button className="highlight" onClick={() => open("job")}>
                      <span className="green-text">
                        <ShieldCheck size={17} />
                        虚构样例 <i>·</i> {jobState(job)}
                      </span>
                      <strong>
                        {job.purpose === "connection" ? "连接测试" : job.label}{" "}
                        · 查看引用
                      </strong>
                      <ArrowRight size={15} aria-hidden />
                    </button>
                  )}
                  {desk.job.error && (
                    <Problem message={desk.job.error.message} retry={reload} />
                  )}
                </section>
              )}
            </aside>
          )}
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
            <nav className="reading-nav reading-drawer" aria-label="阅读导航">
              <Navigation desk={desk} open={open} />
            </nav>
          </DeskDialog>
        </WorkspaceContext.Provider>
      )}
    </div>
  );
}

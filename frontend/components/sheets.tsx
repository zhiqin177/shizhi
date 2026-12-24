import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Preview } from "./preview";
import { Find, type LookupPosition } from "./find";
import type { ReadError } from "@/lib/client";
import {
  activeProjects,
  highlights,
  stamp,
  type Dashboard,
  type View,
} from "@/lib/today";
import { Logo } from "./brand";
import { Modal } from "./dialog";
import { ArrowsClockwise, CaretRight, SignOut } from "./icons";
import { Entries, Highlights, Problem, ProjectRows, type Open } from "./lists";
import {
  ArticleInfo,
  BriefInfo,
  EntryInfo,
  JobInfo,
  ProjectInfo,
} from "./reading";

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
  const projects = activeProjects(desk);
  const live = desk.live.data;
  const entries = desk.library.data?.items;
  const job = desk.job.data;
  let label = "详情";
  let content: ReactNode = <p>这条记录已不可用，请返回今日。</p>;
  const fail = (message: string) => (
    <Problem message={message} retry={reload} />
  );
  if (view === "menu") {
    label = "导航";
    content = (
      <>
        <Logo />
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
        <p className="quiet">按最近更新排列，展示前 {entries.length} 条。</p>
        <Entries
          cards={entries}
          projects={projects}
          today={today}
          open={open}
        />
      </>
    ) : (
      <p>还没有收录资料。</p>
    );
  } else if (view === "brief") {
    label = "最近一期";
    if (desk.issue.error || desk.live.error)
      content = fail((desk.issue.error || desk.live.error)!.message);
    else if (desk.issue.data)
      content = (
        <>
          <BriefInfo
            key={desk.issue.data.as_of}
            initial={desk.issue.data}
            authLost={authLost}
          />
          {desk.issue.data.issue && (
            <a
              className="text-link"
              href={"/briefs/" + desk.issue.data.issue.cutoff}
            >
              打开完整简报 <CaretRight aria-hidden />
            </a>
          )}
        </>
      );
  } else if (view === "status") {
    label = "同步情况";
    content = live ? (
      <>
        <div className="eyebrow">
          {desk.demo ? "隔离的虚构体验" : "个人工作台"} · 上海时间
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
    content = <Highlights items={highlights(desk)} open={open} />;
  } else if (view === "job") {
    label = "摘要与引用";
    if (desk.job.error) content = fail(desk.job.error.message);
    else if (job) content = <JobInfo job={job} />;
  } else if (view.startsWith("entry:")) {
    label = "资料与出处";
    content = position?.ids.includes(view.slice(6)) ? (
      <Preview
        ids={position.ids}
        term={position.text}
        id={view.slice(6)}
        select={(id) => open(`entry:${id}`)}
        back={() => {
          close();
          open("find");
        }}
      />
    ) : (
      <EntryInfo key={view} id={view.slice(6)} authLost={authLost} />
    );
  } else if (view.startsWith("project:")) {
    label = "项目依据";
    const p = projects.find((p) => p.id === view.slice(8));
    if (desk.projects.error) content = fail(desk.projects.error.message);
    else if (p) content = <ProjectInfo project={p} />;
  } else if (view.startsWith("article:")) {
    label = "资讯摘录";
    const item = highlights(desk)[Number(view.slice(8))];
    if (item) content = <ArticleInfo item={item} />;
  }
  return (
    <Modal
      key={view}
      title={label}
      onClose={close}
      variant={
        view === "menu" ? "nav-drawer" : view === "find" ? "search-dialog" : ""
      }
    >
      {content}
      {view === "next" && (
        <Link prefetch={false} className="desk-cta" href="/projects">
          管理全部项目 <CaretRight />
        </Link>
      )}
      {view === "recent" && (
        <Link prefetch={false} className="desk-cta" href="/library">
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

"use client";

import Link from "next/link";
import { useState } from "react";
import { type Project, projects, read } from "@/lib/operations";
import { dueText } from "@/lib/today";
import { CalendarDots, CaretRight, Plus, Stack } from "./icons";
import { useRead } from "./use-work";
import { Heading, ReadState, Workspace } from "./work";
import { byScope, type Scope } from "@/lib/interaction";
import { ScopeChoices } from "./focus-list";
import { useLaunchAction } from "./tools";
import { ProjectForm } from "./project-form";

export const phases = {
  active: "跟进中",
  candidate: "候选",
  paused: "已暂停",
  completed: "已完成",
};
function List() {
  const { data, error, reload } = useRead("projects", (s) =>
    read("projects", projects, s),
  );
  const [state, choose] = useState<Project["state"]>(() =>
    typeof window !== "undefined" &&
    new URLSearchParams(location.search).get("state") === "candidate"
      ? "candidate"
      : "active",
  );
  const [scope, select] = useState<Scope>(() =>
    typeof window !== "undefined" &&
    new URLSearchParams(location.search).get("scope") === "review"
      ? "review"
      : "all",
  );
  const launch = useLaunchAction("new");
  const [creating, create] = useState(launch);
  if (!data) return <ReadState error={error} reload={reload} />;
  const group = data.projects.filter((p) => p.state === state);
  const visible = byScope(group, scope);
  const count = data.projects.reduce(
    (n, p) => n + (p.state === "active" ? p.pending : 0),
    0,
  );
  return (
    <>
      <Heading
        title="项目跟进"
        subtitle={
          count
            ? "有 " + count + " 项新进度待核对。确认前，今日仍按原安排提醒。"
            : "只把你选定的项目放进今日，按已确认的截止日排列。"
        }
      >
        <button className="work-button" onClick={() => create(true)}>
          <Plus size={18} />
          新建项目
        </button>
      </Heading>
      <div className="work-cols">
        <div>
          <div className="work-tabs" role="group" aria-label="项目状态">
            {(Object.keys(phases) as Project["state"][]).map((key) => (
              <button
                key={key}
                aria-pressed={state === key}
                onClick={() => {
                  choose(key);
                  select("all");
                }}
              >
                {phases[key]}
                <small>
                  {data.projects.filter((p) => p.state === key).length}
                </small>
              </button>
            ))}
          </div>
          {state === "active" && !!group.length && (
            <ScopeChoices items={group} value={scope} change={select} />
          )}
          {visible.length ? (
            <div className="work-list">
              {visible.map((p) => (
                <a
                  className="work-row project-link"
                  key={p.id}
                  href={"/projects/" + p.id}
                >
                  <span className="work-symbol">
                    <Stack size={21} />
                  </span>
                  <div className="row-text">
                    <div className="work-line">
                      <strong>{p.name}</strong>
                      {!!p.pending && (
                        <span className="work-badge warm">
                          {p.pending} 项待核对
                        </span>
                      )}
                    </div>
                    <p>{p.next_step || "下一步待补充"}</p>
                    <div className="work-meta">
                      <span>{p.stage || "阶段待补充"}</span>
                      <span>·</span>
                      <span>{p.linked} 条资料</span>
                    </div>
                  </div>
                  <span
                    className={
                      "due-label " + (p.bucket === "overdue" ? "warm" : "")
                    }
                  >
                    <CalendarDots size={16} aria-hidden />
                    {p.due ? dueText(p, data.today) : "期限未定"}
                  </span>
                  <CaretRight size={16} aria-hidden />
                </a>
              ))}
            </div>
          ) : (
            <div className="empty-box">
              {scope !== "all"
                ? "没有符合这个条件的项目。"
                : "暂无" + phases[state] + "项目。"}
              {scope !== "all" && (
                <button
                  type="button"
                  className="text-link"
                  onClick={() => select("all")}
                >
                  查看全部跟进项目
                </button>
              )}
              {state === "active" && scope === "all" && (
                <div>
                  {data.projects.some((p) => p.state === "candidate") ? (
                    <button
                      className="text-link"
                      onClick={() => choose("candidate")}
                    >
                      从候选中选择
                    </button>
                  ) : (
                    <button className="text-link" onClick={() => create(true)}>
                      创建第一个项目
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
        <aside className="work-stack" aria-label="跟进说明">
          <section className="work-panel">
            <h2>进度从哪里来</h2>
            <p>
              跟进项目后，可指定一份进度文件，或让原工具把进展放入专用文件夹。
            </p>
            <Link prefetch={false} className="desk-cta" href="/sources">
              管理进度来源 <CaretRight />
            </Link>
          </section>
          <div className="work-aside">
            候选、已暂停和已完成的项目不进入今日提醒。重新跟进后，进度来源需单独恢复。
          </div>
        </aside>
      </div>
      {creating && (
        <ProjectForm
          close={() => create(false)}
          save={(p) => {
            create(false);
            location.assign("/projects/" + p.id);
          }}
        />
      )}
    </>
  );
}
export function ProjectsPage() {
  return (
    <Workspace section="projects">
      <List />
    </Workspace>
  );
}

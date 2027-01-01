"use client";

import { useDeskQuery } from "./desk-navigation";
import Link from "next/link";
import { useState } from "react";
import { type Project, projects, read } from "@/lib/operations";
import { dueText, iso, shortDay } from "@/lib/today";
import {
  getPortfolio,
  folderLabel,
  statusLabels,
  type Summary,
} from "@/lib/project-reading";
import { CalendarDots, CaretRight, Plus, Stack } from "./icons";
import { useRead, useWorkspace } from "./use-work";
import { ProjectSetup } from "./project-start";
import { Heading, ReadState, Workspace } from "./work";
import { byScope, type Scope } from "@/lib/interaction";
import { ScopeChoices } from "./focus-list";
import { useLaunchAction } from "./tools";
import { ProjectForm } from "./project-form";
import { ProjectDiscovery } from "./project-discovery";

export const phases = {
  active: "跟进中",
  candidate: "候选",
  paused: "已暂停",
  completed: "已完成",
};
type ListData = { today: string; projects: (Project | Summary)[] };
function List({ reading = false }: { reading?: boolean }) {
  const { data, error, reload } = useRead<ListData>(
    reading ? "reading/projects" : "projects",
    (s) => (reading ? getPortfolio(s) : read("projects", projects, s)),
  );
  const params = useDeskQuery();
  const [state, choose] = useState<Project["state"]>(() => {
    const key = params.get("state");
    return key && Object.hasOwn(phases, key)
      ? (key as Project["state"])
      : "active";
  });
  const [scope, select] = useState<Scope>(() =>
    state === "active" && params.get("scope") === "review" ? "review" : "all",
  );
  const launch = useLaunchAction("new");
  const [creating, create] = useState(launch);
  const [fromApps, setFromApps] = useState(false);
  const { demo } = useWorkspace();
  const canRecognize =
    reading && !demo && process.env.NODE_ENV !== "development";
  const recognize = canRecognize ? () => setFromApps(true) : undefined;
  if (!data) return <ReadState error={error} reload={reload} />;
  const group = data.projects.filter((p) => p.state === state);
  const visible = byScope(group, scope);
  const count = data.projects.reduce(
    (n, p) =>
      n +
      (("following" in p ? p.following : p.state === "active") ? p.pending : 0),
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
        {reading && <ProjectDiscovery changed={reload} recognize={recognize} />}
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
                      {"intro" in p && p.folder_check && (
                        <span className="work-badge plain">
                          {folderLabel(p)}
                        </span>
                      )}
                      {!!p.pending && (
                        <span className="work-badge warm">
                          {p.pending} 项待核对
                        </span>
                      )}
                    </div>
                    {"intro" in p ? (
                      <>
                        {p.intro && <p className="project-brief">{p.intro}</p>}
                        <dl className="project-steps">
                          <div>
                            <dt>当前进度</dt>
                            <dd>{p.stage || "阶段待补充"}</dd>
                          </div>
                          <div>
                            <dt>
                              {p.recorded_status === "finished"
                                ? "原定安排"
                                : "下一步"}
                            </dt>
                            <dd>{p.next_step || "待补充"}</dd>
                          </div>
                        </dl>
                        <div className="work-meta">
                          <span className="work-badge plain">
                            {p.recorded_status
                              ? statusLabels[p.recorded_status]
                              : "待本人确认"}
                          </span>
                          <span>{p.linked} 条资料</span>
                          <span>
                            更新于{" "}
                            <time dateTime={iso(p.updated_at)}>
                              {shortDay(iso(p.updated_at), true)}
                            </time>
                          </span>
                        </div>
                      </>
                    ) : (
                      <>
                        <p>{p.next_step || "下一步待补充"}</p>
                        <div className="work-meta">
                          <span>{p.stage || "阶段待补充"}</span>
                          <span>·</span>
                          <span>{p.linked} 条资料</span>
                        </div>
                      </>
                    )}
                  </div>
                  <span
                    className={
                      "due-label " + (p.bucket === "overdue" ? "warm" : "")
                    }
                  >
                    <CalendarDots size={16} aria-hidden />
                    {p.due ? (
                      <time dateTime={p.due} title={shortDay(p.due, true)}>
                        {dueText(p, data.today)}
                      </time>
                    ) : (
                      "期限未定"
                    )}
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
            {reading && (
              <p>
                名称和导出清单只作候选。核验项目文件夹后可选择跟进，再由你记录是否在做。暂时完成仍按原安排提醒。
              </p>
            )}
            <p>
              候选、已暂停和已完成的项目不进入今日提醒。重新跟进后，进度来源需单独恢复。
            </p>
          </div>
        </aside>
      </div>
      {canRecognize && fromApps && (
        <ProjectSetup
          start={{ kind: "apps" }}
          cancel={() => {
            setFromApps(false);
            reload();
          }}
          connect={() => {
            setFromApps(false);
            window.location.assign("/sources");
          }}
          complete={(id) => {
            setFromApps(false);
            if (id) window.location.assign("/projects/" + id);
            else {
              choose("active");
              select("all");
              reload();
            }
          }}
        />
      )}
      {creating && (
        <ProjectForm
          verifyOnFollow={reading}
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

// Production routes choose the versioned view explicitly. A failed load
// must never switch a pending decision to the whole-change editor.
export function ReadingProjectsPage() {
  return (
    <Workspace section="projects">
      <List reading />
    </Workspace>
  );
}

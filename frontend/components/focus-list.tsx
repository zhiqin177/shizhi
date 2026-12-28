import { libraryReading } from "@/lib/reading-navigation";
import { useState } from "react";
import Link from "next/link";
import type { Project } from "@/lib/contracts";
import { byScope, scopes, type Scope } from "@/lib/interaction";
import { activeProjects, labels, type Dashboard } from "@/lib/today";
import { ArrowRight, Books, CaretRight, Plus, Stack } from "./icons";
import { Entries, Problem, ProjectRows, SectionHead, type Open } from "./lists";
import { useJourney } from "./library-journey";

export function ScopeChoices({
  items,
  value,
  change,
}: {
  items: Project[];
  value: Scope;
  change: (s: Scope) => void;
}) {
  return (
    <div className="scope-choices" role="group" aria-label="按优先事项筛选">
      {(Object.keys(scopes) as Scope[]).map((key) => {
        const count = byScope(items, key).length;
        return (
          <button
            type="button"
            key={key}
            aria-pressed={key === value}
            disabled={!count && value !== key}
            onClick={() => change(key)}
          >
            {scopes[key]}
            <small>{count}</small>
          </button>
        );
      })}
    </div>
  );
}
export function FocusList({
  desk,
  open,
  today,
  retry,
}: {
  desk: Dashboard;
  open: Open;
  today: string;
  retry: () => void;
}) {
  const projects = activeProjects(desk);
  const recents = desk.library.data?.items ?? [];
  const [scope, select] = useState<Scope>("all");
  const { state: { arrival }, send } = useJourney();
  const [category, filter] = useState<keyof typeof labels | "">(() =>
    arrival && "entry" in arrival && arrival.filtered
      ? recents.find((c) => c.id === arrival.entry)?.category ?? ""
      : "",
  );
  const types = Array.from(new Set(recents.map((c) => c.category)));
  const kind = category && types.includes(category) ? category : "";
  const selected = byScope(projects, scope);
  const articles = recents.filter((c) => !kind || c.category === kind);
  const candidates = desk.projects.data?.projects.filter(
    (p) => p.state === "candidate",
  ).length;
  const actions = (
    <section className="actions">
      <SectionHead
        title="接下来"
        more={projects.length ? "全部项目" : undefined}
        action={() => open("next")}
      />
      {desk.projects.error ? (
        <Problem message={desk.projects.error.message} retry={retry} />
      ) : projects.length ? (
        <div className="priority-board">
          <ScopeChoices items={projects} value={scope} change={select} />
          <div role="status" className="sr-only">
            {scopes[scope]}，共 {selected.length} 个项目
          </div>
          {selected.length ? (
            <ProjectRows
              projects={scope === "all" ? selected.slice(0, 3) : selected}
              today={today}
              open={open}
            />
          ) : (
            <p className="empty-box">
              这个分组的事项已处理完。可切回全部项目。
            </p>
          )}
        </div>
      ) : (
        <div className="empty-box starter">
          <Stack size={23} aria-hidden />
          <p>跟进项目后，下一步和截止日会显示在这里。</p>
          <Link
            className="start-link"
            prefetch={false}
            href={
              candidates ? "/projects?state=candidate" : "/projects?action=new"
            }
          >
            {candidates ? "选择候选项目" : "新建项目"}{" "}
            <Plus size={16} aria-hidden />
          </Link>
        </div>
      )}
    </section>
  );
  const recent = (
    <section className="recent">
      <SectionHead
        title="新收录"
        more={recents.length ? "查看收录" : undefined}
        action={() => open("recent")}
      />
      {desk.library.error ? (
        <Problem message={desk.library.error.message} retry={retry} />
      ) : recents.length ? (
        <div className="recent-board">
          {types.length > 1 && (
            <div
              className="scope-choices"
              role="group"
              aria-label="筛选最近收录"
            >
              <button
                type="button"
                aria-pressed={!kind}
                onClick={() => filter("")}
              >
                全部
              </button>
              {types.map((t) => (
                <button
                  type="button"
                  key={t}
                  aria-pressed={kind === t}
                  onClick={() => filter(t)}
                >
                  {labels[t]}
                </button>
              ))}
            </div>
          )}
          <Entries
            cards={articles.slice(0, !projects.length ? 6 : 4)}
            projects={projects}
            today={today}
            open={(view) => {
              if (view.startsWith("entry:"))
                send({ entry: view.slice(6), scroll: window.scrollY, filtered: !!kind });
              open(view);
            }}
          />
          <Link
            prefetch={false}
            className="open-library"
            href={kind ? "/library?category=" + kind : libraryReading}
          >
            <Books size={17} aria-hidden />
            {kind ? "查看全部" + labels[kind] : "打开知识库"}
            {!kind && (
              <small>
                {desk.library.data?.total.toLocaleString("zh-CN")} 条资料
              </small>
            )}
            <ArrowRight size={16} aria-hidden />
          </Link>
        </div>
      ) : (
        <div className="empty-box starter">
          <Books size={24} aria-hidden />
          <p>暂无资料。添加来源后，就能在这里回看问答和报告。</p>
          <Link prefetch={false} href="/sources" className="start-link">
            选择来源 <CaretRight size={15} aria-hidden />
          </Link>
        </div>
      )}
    </section>
  );
  return !projects.length && recents.length && !desk.projects.error ? (
    <>
      {recent}
      {actions}
    </>
  ) : (
    <>
      {actions}
      {recent}
    </>
  );
}

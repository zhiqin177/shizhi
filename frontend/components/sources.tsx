"use client";

import { useState } from "react";
import Link from "next/link";
import {
  type SourceKind,
  type Candidate,
  type Source,
  uid,
  read,
  projects,
  sources,
  isDaily,
} from "@/lib/operations";
import { Heading, ReadState, Result, Workspace } from "./work";
import { useRead, useWorkspace } from "./use-work";
import { SourceForm, schedule } from "./source-form";
import { DiscoveryPanel } from "./discovery";
import { useLaunchAction } from "./tools";
import { SourceCard } from "./source-card";
import { ClassificationDialog } from "./source-classification";
import { ProfileSection } from "./source-profiles";
import {
  type ClassificationTarget,
  listProfiles,
} from "@/lib/profile-contracts";
import {
  Books,
  CaretRight,
  CheckCircle,
  Clock,
  Plus,
  ShieldCheck,
} from "./icons";

const views = {
  all: "全部来源",
  enabled: "已启用",
  gap: "需关注",
  paused: "已暂停",
};
type Filter = keyof typeof views;
function matches(item: Source, view: Filter) {
  if (view === "all") return true;
  if (view === "paused") return !item.enabled;
  if (view === "enabled") return item.enabled;
  return (
    item.enabled &&
    !!item.recent &&
    ["partial", "failed", "interrupted"].includes(item.recent.state)
  );
}
function Manager() {
  const { demo, discovery } = useWorkspace();
  const { data, error, reload, update } = useRead(
    demo ? "sources-demo" : "sources",
    (s) =>
      Promise.all([read("sources", sources, s), read("projects", projects, s)]),
  );
  const profiles = useRead(demo ? "demo" : "profiles", (signal) =>
    demo ? Promise.resolve([]) : listProfiles(signal),
  );
  const [target, classify] = useState<ClassificationTarget>();
  const [installed, setInstalled] = useState<Candidate[]>([]);
  const launch = useLaunchAction("source", !demo);
  const [project] = useState(() =>
    launch
      ? uid.safeParse(new URLSearchParams(location.search).get("project")).data
      : undefined,
  );
  const [newKind, add] = useState<SourceKind | undefined>(
    launch ? (project ? "progress_file" : "orca") : undefined,
  );
  const [filter, select] = useState<Filter>("all");
  const [notice, set] = useState("");
  if (!data) return <ReadState error={error} reload={reload} />;
  if (!demo && profiles.loading) return <ReadState />;
  const [all, group] = data;
  const bindings = new Set(profiles.data?.map((row) => row.source_id));
  const list = all.filter(
    (source) => !source.managed_by_profile && !bindings.has(source.id),
  );
  function refresh() {
    classify(undefined);
    set("");
    reload();
    profiles.reload();
  }
  function complete(message: string) {
    refresh();
    select("all");
    set(message);
  }
  const active = group.projects.filter((p) => p.state === "active");
  const normal = list.filter((s) => !isDaily(s.kind)),
    daily = list.filter((s) => isDaily(s.kind));
  const requested = active.find((p) => p.id === project)?.id;
  function rows(items: typeof list) {
    return (
      <div
        className="work-list grants"
        hidden={!items.some((s) => matches(s, filter))}
      >
        {items.map((s) => (
          <SourceCard
            key={s.id}
            initial={s}
            hidden={!matches(s, filter)}
            icon={installed.find((a) => a.key === s.app_key)?.icon}
            onChange={(updated) =>
              update(([rows, group]) => [
                rows.map((item) =>
                  item.id === updated.id && item.version <= updated.version
                    ? updated
                    : item,
                ),
                group,
              ])
            }
            projectName={
              group.projects.find((p) => p.id === s.project_id)?.name
            }
          />
        ))}
      </div>
    );
  }
  return (
    <>
      <Heading
        title="资料来源"
        subtitle="逐个决定拾知能读什么。暂停后保留已收录的资料，原文件保持不变。"
      >
        {!demo && (
          <button className="work-button" onClick={() => add("orca")}>
            <Plus size={18} />
            添加来源
          </button>
        )}
      </Heading>
      <Result>{notice}</Result>
      {!demo && discovery && (
        <DiscoveryPanel
          grants={list}
          onSnapshot={setInstalled}
          profiles={{ items: profiles.data, classify }}
          refresh={refresh}
          complete={complete}
        />
      )}
      {!demo && (
        <div className="work-stack roomy source-profiles">
          {profiles.data ? (
            <ProfileSection
              items={profiles.data}
              projects={active}
              sources={all}
              classify={classify}
              complete={complete}
              refresh={refresh}
            />
          ) : (
            <ReadState error={profiles.error} reload={refresh} />
          )}
          {target && profiles.data && (
            <ClassificationDialog
              target={target}
              close={() => classify(undefined)}
              refresh={refresh}
              complete={complete}
            />
          )}
        </div>
      )}
      {!!list.length && (
        <div className="source-overview">
          <div
            className="scope-choices"
            role="group"
            aria-label="按读取状态筛选"
          >
            {(Object.keys(views) as Filter[]).map((key) => {
              const count = list.filter((s) => matches(s, key)).length;
              return (
                <button
                  key={key}
                  type="button"
                  aria-pressed={filter === key}
                  onClick={() => select(key)}
                  disabled={!count && key !== filter}
                >
                  {views[key]}
                  <small>{count}</small>
                </button>
              );
            })}
          </div>
          <span role="status">
            {filter === "all"
              ? list.filter((s) => s.enabled && s.automatic).length +
                " 个自动同步"
              : "显示 " +
                list.filter((s) => matches(s, filter)).length +
                " 个来源"}
          </span>
        </div>
      )}
      <div className="work-cols">
        <div className="work-stack roomy">
          {!list.some((s) => matches(s, filter)) && filter !== "all" && (
            <div className="empty-box">
              这个分组暂无来源。
              <button className="text-link" onClick={() => select("all")}>
                查看全部来源
              </button>
            </div>
          )}
          <section
            hidden={filter !== "all" && !daily.some((s) => matches(s, filter))}
            className="source-section"
          >
            <h2>Grok Bot 日报</h2>
            <p>{schedule}开启即持续允许读取所选位置，关闭即停止。</p>
            {daily.length ? (
              rows(daily)
            ) : (
              <div className="empty-box">
                尚未授权日报。先让 Grok Bot 投递到本机，再选择读取位置。
              </div>
            )}
            {!demo && (
              <button className="text-link" onClick={() => add("grok_file")}>
                <Plus size={16} />
                选择日报位置
              </button>
            )}
          </section>
          <section
            className="source-section"
            hidden={filter !== "all" && !normal.some((s) => matches(s, filter))}
          >
            <h2>研究、报告与进度</h2>
            <p>点开来源查看读取位置、最近一次结果和同步设置。</p>
            {normal.length ? (
              rows(normal)
            ) : (
              <div className="empty-box">
                暂无来源。可以先添加一份导出记录、报告收件箱或项目进度文件。
              </div>
            )}
          </section>
        </div>
        <aside className="work-stack" aria-label="收录说明">
          <section className="work-panel">
            <h2>什么会被收录</h2>
            <div className="source-guide">
              <Books size={19} />
              <p>
                <strong>各领域的研究</strong>
                过滤闲聊、需求陈述和操作指令。没有可靠回答时只留问题。
              </p>
              <CheckCircle size={19} />
              <p>
                <strong>只读指定位置</strong>
                文件夹只检查第一层。更换位置请关闭旧授权，再选择新位置。
              </p>
              <Clock size={19} />
              <p>
                <strong>日报单独授权</strong>重启后开关仍生效。不会替 Grok Bot
                搜索或调整投递时间。
              </p>
              <ShieldCheck size={19} />
              <p>
                <strong>留在本机</strong>收录不会开通外发权限。
              </p>
            </div>
            <Link prefetch={false} className="desk-cta" href="/models">
              查看模型与授权 <CaretRight />
            </Link>
          </section>
          <div className="work-aside">
            {demo
              ? "这里使用隔离的虚构文件。可试用开关和同步，不会添加私人位置。"
              : "只想放进一份报告？在知识库直接导入，不必持续读取文件夹。"}
            <Link prefetch={false} className="desk-cta" href="/library">
              打开知识库 <CaretRight />
            </Link>
          </div>
        </aside>
      </div>
      {!demo && newKind && (
        <SourceForm
          initial={newKind}
          initialProject={newKind === "progress_file" ? requested : undefined}
          projects={active}
          close={() => add(undefined)}
          added={(daily) => {
            add(undefined);
            select("all");
            set(
              daily
                ? "日报检查已开启，仅按所选位置核对。"
                : "来源已添加。展开来源可手动同步或查看自动同步结果。",
            );
            reload();
          }}
        />
      )}
    </>
  );
}
export function SourcesPage() {
  return (
    <Workspace section="sources">
      <Manager />
    </Workspace>
  );
}

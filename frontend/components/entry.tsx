"use client";

import { libraryReading } from "@/lib/reading-navigation";
import { useRef, useState } from "react";
import { NewsReceipt } from "./news-receipt";
import { RecordReader } from "./desktop-reader/catalogue";
import Link from "next/link";
import {
  type Entry,
  entry,
  projects,
  byId,
  read,
  decision,
  sameId,
  versionPage,
  write,
  deleted,
} from "@/lib/operations";
import { ReadError } from "@/lib/client";
import { labels, originNames, stamp } from "@/lib/today";
import { answerGap } from "@/lib/library";
import { readableTitle, readingTags } from "@/lib/readable";
import { CollectedTitle, ReportMarkdown } from "./report-markdown";
import {
  ActionError,
  Confirm,
  Heading,
  ReadState,
  Result,
  Workspace,
} from "./work";
import { useAction, useRead } from "./use-work";
import {
  EditEntry,
  GroupEntry,
  patchEntry,
  reasons,
  Revision,
} from "./entry-forms";
import {
  BookmarkSimple,
  CaretRight,
  ClockCounterClockwise,
  LinkSimple,
  NotePencil,
  Quotes,
  Trash,
} from "./icons";

type Operation = "edit" | "group" | "detach" | "delete" | "link" | "unlink";
function Related({ id }: { id: string }) {
  const { data, error, reload } = useRead(id, (s) =>
    byId("library", id, entry, s),
  );
  if (!data) return <ReadState error={error} reload={reload} />;
  return (
    <Link prefetch={false} className="desk-cta" href={"/library/" + id}>
      {readableTitle(data.title, data.excerpt)} <CaretRight />
    </Link>
  );
}
function GroupLinks({ item }: { item: Entry }) {
  const [shown, set] = useState(3);
  return (
    <>
      {item.related.slice(0, shown).map((id) => (
        <Related key={id} id={id} />
      ))}
      {item.related.length > shown && (
        <button className="text-link" onClick={() => set((n) => n + 3)}>
          更多同组资料
        </button>
      )}
    </>
  );
}
function VersionHistory({
  item,
  view,
  refresh,
}: {
  item: Entry;
  view: (id: string) => void;
  refresh: () => void;
}) {
  // The detail always owns the current text. Retain only the boundary IDs between pages.
  const [boundaries, set] = useState<string[]>([]);
  const before = boundaries.at(-1);
  const { data, error, reload } = useRead(before ?? "", async (signal) => {
    if (!before) return item;
    const page = await read(
      "library/" + item.id + "/versions?before=" + before,
      versionPage,
      signal,
    );
    if (
      page.id !== item.id ||
      page.version !== item.version ||
      !page.versions.length ||
      page.versions.some((v) => boundaries.includes(v.id))
    )
      throw new ReadError("stale", 409);
    return page;
  });
  const page = before ? data : item;
  const last = page?.versions.at(-1);
  return (
    <section className="work-history">
      <h2>
        <ClockCounterClockwise size={20} />
        原文与修订记录
      </h2>
      {(before || page?.has_earlier) && (
        <div className="work-actions">
          {before && (
            <button
              className="text-link"
              onClick={() => set(boundaries.slice(0, -1))}
            >
              较新记录
            </button>
          )}
          {page && <span className="quiet">第 {boundaries.length + 1} 批</span>}
          {page?.has_earlier && last && (
            <button
              className="text-link"
              onClick={() => set([...boundaries, last.id])}
            >
              更早记录
            </button>
          )}
        </div>
      )}
      {!page ? (
        <ReadState
          error={error}
          reload={
            error?.code === "stale" || error?.status === 404 ? refresh : reload
          }
        />
      ) : page.versions.length ? (
        <div className="editions">
          {page.versions.map((v) => (
            <button key={v.id} onClick={() => view(v.id)}>
              <span>
                <strong>{reasons[v.reason] ?? "历史版本"}</strong>
                <small>{readableTitle(v.title)}</small>
              </span>
              <span>{stamp(v.created_at)}</span>
              <CaretRight aria-hidden size={15} />
            </button>
          ))}
        </div>
      ) : (
        <p className="quiet">暂无历史版本。</p>
      )}
    </section>
  );
}

export function RecordView({ id }: { id: string }) {
  const source = useRef<HTMLElement>(null);
  const { data, error, install, reload } = useRead(id, (s) =>
    Promise.all([byId("library", id, entry, s), read("projects", projects, s)]),
  );
  const [dialog, show] = useState<Operation>();
  const [version, view] = useState("");
  const [project, choose] = useState("");
  const [message, notify] = useState("");
  const [removed, mark] = useState(false);
  const op = useAction();
  if (removed)
    return (
      <>
        <Heading title="已从知识库移除" />
        <p>原工具和本机文件保持不变。相同资料不会因下次同步重新导回。</p>
        <Link prefetch={false} className="desk-cta" href={libraryReading}>
          返回知识库 <CaretRight />
        </Link>
      </>
    );
  if (!data) return <ReadState error={error} reload={reload} back="library" />;
  const [item, team] = data;
  const daily = item.sources.some((s) => s.source === "grok_daily");
  const selected = team.projects.find((p) => p.id === project);
  const linked = team.projects.filter((p) => item.project_ids.includes(p.id));
  const other = team.projects.filter(
    (p) => p.state !== "candidate" && !item.project_ids.includes(p.id),
  );
  const path = "library/" + id;
  const close = () => show(undefined);
  const finish = (updated: Entry, msg: string) => {
    install([updated, team]);
    choose("");
    notify(msg);
    op.clear();
    close();
    window.scrollTo(0, 0);
  };
  function modify(target: "group" | "project", patch: object, msg: string) {
    void op.submit(
      () =>
        write(path + "/" + target, entry, "PUT", {
          ...decision(item),
          ...patch,
        }).then((r) => sameId(id, r)),
      (r) => finish(r, msg),
    );
  }
  const question = item.category === "question";
  const tags = readingTags(item.tags);
  const gap = item.missing && answerGap(item.missing);
  return (
    <>
      <Heading
        title={readableTitle(item.title, item.excerpt)}
        overline={
          <>
            <span className="work-badge">
              {daily ? "资讯 · 日报" : labels[item.category]}
            </span>
            {item.corrected && (
              <span className="work-badge blue">本人修订</span>
            )}
            <span>更新于 {stamp(item.updated_at)}</span>
          </>
        }
      >
        <button
          className="outline-action"
          disabled={op.disabled}
          aria-pressed={item.favorite}
          onClick={() =>
            void op.submit(
              () => patchEntry(item, { favorite: !item.favorite }),
              (r) => finish(r, r.favorite ? "已加入收藏。" : "已取消收藏。"),
            )
          }
        >
          <BookmarkSimple
            size={18}
            weight={item.favorite ? "fill" : "regular"}
          />
          {item.favorite ? "已收藏" : "收藏"}
        </button>
        <button
          className="work-button"
          disabled={op.disabled}
          onClick={() => show("edit")}
        >
          <NotePencil size={17} />
          修订资料
        </button>
      </Heading>
      <CollectedTitle key={item.title} title={item.title} question={question} />
      <Result>{message}</Result>
      {!dialog && <ActionError error={op.error} />}
      <div className="work-cols entry-cols">
        <div className="work-stack roomy">
          {daily && <NewsReceipt item={item} />}
          <section className="work-panel entry-copy">
            <h2>
              <Quotes weight="fill" size={19} />
              {item.corrected
                ? "当前内容"
                : question
                  ? "同轮回答"
                  : daily
                    ? "整份日报"
                    : "报告原文"}
            </h2>
            {gap ? (
              <p className="missing-copy">
                {gap.label} · {gap.note}
              </p>
            ) : (
              <RecordReader key={item.id} id={item.id} source={source}>
                <ReportMarkdown
                  key={item.version}
                  text={item.body || "暂无可读的原文。"}
                />
              </RecordReader>
            )}
            {!!tags.length && (
              <div className="work-meta">
                {tags.map((t) => (
                  <span className="work-badge plain" key={t}>
                    {t}
                  </span>
                ))}
              </div>
            )}
          </section>
          <VersionHistory
            key={item.version}
            item={item}
            view={view}
            refresh={reload}
          />
          <div>
            <button
              className="text-link danger-link"
              disabled={op.disabled}
              onClick={() => show("delete")}
            >
              <Trash size={17} />
              从知识库移除
            </button>
          </div>
        </div>
        <aside className="work-stack" aria-label="出处与关联">
          <section className="work-panel" ref={source}>
            <h2>出处</h2>
            {item.sources.length ? (
              item.sources.map((trace, i) => (
                <div className="entry-source" key={i}>
                  <strong>{originNames[trace.source]}</strong>
                  <div>{trace.locator || "暂缺定位线索"}</div>
                  <small>收录于 {stamp(trace.observed_at)}</small>
                </div>
              ))
            ) : (
              <p>暂缺出处信息。</p>
            )}
          </section>
          <section className="work-panel">
            <h2>关联项目</h2>
            {linked.length ? (
              linked.map((p) => (
                <div className="entry-project" key={p.id}>
                  <Link
                    prefetch={false}
                    className="desk-cta"
                    href={"/projects/" + p.id}
                  >
                    {p.name} <CaretRight />
                  </Link>
                  <button
                    className="text-link"
                    disabled={op.disabled}
                    onClick={() => {
                      choose(p.id);
                      show("unlink");
                    }}
                  >
                    解除关联
                  </button>
                </div>
              ))
            ) : (
              <p>还未关联项目。</p>
            )}
            {other.length ? (
              <button
                className="desk-cta"
                disabled={op.disabled}
                onClick={() => {
                  choose("");
                  show("link");
                }}
              >
                <LinkSimple size={16} />
                关联项目
              </button>
            ) : (
              <Link prefetch={false} className="desk-cta" href="/projects?manage=1">
                管理项目 <CaretRight />
              </Link>
            )}
          </section>
          <section className="work-panel">
            <h2>同组资料</h2>
            {item.related.length ? (
              <GroupLinks item={item} />
            ) : (
              <p>把重复或不同版本的资料归入同组。每份原文独立保留。</p>
            )}
            <div className="work-actions">
              <button
                className="outline-action"
                disabled={op.disabled}
                onClick={() => show("group")}
              >
                归入同组
              </button>
              {item.group_id && (
                <button
                  className="text-link"
                  disabled={op.disabled}
                  onClick={() => show("detach")}
                >
                  从组中拆出
                </button>
              )}
            </div>
          </section>
        </aside>
      </div>
      {version && <Revision id={version} item={item} close={() => view("")} />}
      {dialog === "edit" && (
        <EditEntry
          item={item}
          close={close}
          save={(v) => finish(v, "已保存修订，可在历史版本查看原文。")}
        />
      )}
      {dialog === "group" && (
        <GroupEntry
          item={item}
          close={close}
          save={(v) => finish(v, "已归组，每份原文分别保留。")}
        />
      )}
      {dialog === "link" && (
        <Confirm
          title="关联项目"
          action="确认关联"
          close={close}
          {...op}
          blocked={op.blocked || !selected}
          submit={() => {
            if (selected)
              modify(
                "project",
                { project_id: selected.id, linked: true },
                "已关联「" + selected.name + "」。",
              );
          }}
        >
          <p>
            将「{item.title}」关联至所选项目。不会修改项目进度或读取新资料。
          </p>
          <label className="work-field">
            选择项目
            <select
              data-initial
              value={project}
              onChange={(e) => choose(e.target.value)}
            >
              <option value="">请选择</option>
              {other.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
        </Confirm>
      )}
      {dialog === "unlink" && selected && (
        <Confirm
          title="解除关联"
          action="确认解除"
          close={close}
          {...op}
          submit={() =>
            modify(
              "project",
              { project_id: project, linked: false },
              "已解除与「" + selected.name + "」的关联。",
            )
          }
        >
          <p>只移除这份资料与「{selected.name}」的关联，资料和项目都会保留。</p>
        </Confirm>
      )}
      {dialog === "detach" && (
        <Confirm
          title="从组中拆出"
          action="确认拆出"
          close={close}
          {...op}
          submit={() => modify("group", {}, "已拆出，搜索时会单独显示。")}
        >
          <p>「{item.title}」将单独显示在检索结果中。所有原文和版本保留。</p>
        </Confirm>
      )}
      {dialog === "delete" && (
        <Confirm
          title="从知识库移除"
          action="确认移除"
          danger
          close={close}
          {...op}
          submit={() =>
            void op.submit(
              () => write(path, deleted, "DELETE", decision(item)),
              () => {
                mark(true);
                close();
                window.scrollTo(0, 0);
              },
            )
          }
        >
          <strong>{item.title}</strong>
          <p>
            在拾知中永久移除正文、历史版本和关联，已有简报中的相关引用将失效。以后同步会跳过相同资料。
          </p>
          <p className="quiet">
            原工具、原文件和同组的其他资料不受影响。此操作无法撤销。
          </p>
        </Confirm>
      )}
    </>
  );
}
export function EntryPage({ id }: { id: string }) {
  return (
    <Workspace section="library" child="资料与出处">
      <RecordView key={id} id={id} />
    </Workspace>
  );
}

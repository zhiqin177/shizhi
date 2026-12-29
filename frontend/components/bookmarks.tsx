"use client";
import { libraryReading } from "@/lib/reading-navigation";
import { useDeskQuery } from "./desk-navigation";
import { useState } from "react";
import Link from "next/link";
import { journal, type Bookmark } from "@/lib/journal";
import { stamp } from "@/lib/calendar";
import { type Project, projects, read } from "@/lib/operations";
import { useRead } from "./use-work";
import { Heading, Workspace, ReadState, Result } from "./work";
import {
  FindJournal,
  focusHere,
  SelectionDetail,
  revealSelection,
} from "./journal-controls";
import { BookmarkSimple, CaretRight, NotePencil, Trash } from "./icons";
import { EvidenceBody } from "./news-evidence";
import { SaveItem, Forget, type SavePlan } from "./save-item";
import { MethodInfo } from "./method-info";
import { Pager, LibraryRows, PageJump } from "./library";
import { query, getPage, clearFilters, pageSize } from "@/lib/library";

const names = { article: "资讯", method: "内置方法", recipe: "本人整理" };
function SavedInfo({
  item,
  save,
  forget,
}: {
  item: Bookmark;
  save: (plan: SavePlan) => void;
  forget: () => void;
}) {
  const { method, evidence } = item;
  const source = method ?? evidence;
  if (!source) return null;
  return (
    <article className="journal-detail saved-info">
      <div className="journal-eyebrow">
        {names[item.kind]} · {stamp(item.updated_at)} 保存
      </div>
      <div className="journal-title">
        <h2>{item.title}</h2>
      </div>
      <div className="work-actions saved-actions">
        {item.project_id && (
          <Link
            prefetch={false}
            className="text-link"
            href={"/projects/" + item.project_id}
          >
            {item.project_name || "关联项目"} <CaretRight aria-hidden />
          </Link>
        )}
        <button
          className="outline-action"
          onClick={(e) => {
            focusHere(e);
            save({ item: source });
          }}
        >
          <BookmarkSimple weight="fill" aria-hidden />
          修改关联
        </button>
        {evidence?.kind === "practice" && (
          <button
            className="text-link"
            onClick={(e) => {
              focusHere(e);
              save({
                item: evidence,
                author: evidence,
                existing: method ?? undefined,
              });
            }}
          >
            <NotePencil aria-hidden />
            {method ? "编辑方法" : "整理为方法"}
          </button>
        )}
        <button
          type="button"
          className="text-link journal-remove"
          onClick={(e) => {
            focusHere(e);
            forget();
          }}
        >
          <Trash aria-hidden />
          移出收藏
        </button>
      </div>
      {evidence?.archived && (
        <p className="work-note caution">
          原日报已修订。这是保存时的旧版，请先回查新日报。
        </p>
      )}
      {method && <MethodInfo item={method} />}
      {evidence && (
        <div className="journal-evidence">
          {method && <h3>整理依据 · {evidence.title}</h3>}
          <EvidenceBody data={evidence} />
        </div>
      )}
    </article>
  );
}
function SavedRecords({
  q,
  project,
  offset,
  turn,
  group,
}: {
  q: string;
  project: string;
  offset: number;
  turn: (n: number) => void;
  group: Project[];
}) {
  const path = query(
    { ...clearFilters, favorite: true, q, project_id: project, includeRecords: true },
    offset,
  );
  const { data, error, reload } = useRead(path, (s) =>
    getPage(path, offset, s),
  );
  const [removed, say] = useState(false);
  if (!data) return <ReadState error={error} reload={reload} />;
  return (
    <section aria-label="收藏的问答与报告">
      {removed && <Result>已取消收藏，资料仍在知识库。</Result>}
      <div className="work-line result-head">
        <h2>收藏资料 · {data.total}</h2>
        <PageJump key={path} data={data} turn={turn} />
      </div>
      {data.items.length ? (
        <LibraryRows
          term={q}
          data={data}
          key={path}
          group={group}
          refresh={reload}
          compact={false}
          save={() => {
            say(true);
            if (data.items.length === 1 && offset)
              turn(Math.max(offset - pageSize, 0));
            else reload();
          }}
        />
      ) : (
        <div className="empty-box">
          {q || project
            ? "没有符合条件的收藏资料。"
            : "还没有收藏问答或报告。点知识库里的书签即可收藏。"}
          <Link prefetch={false} href={libraryReading} className="desk-cta">
            打开知识库 <CaretRight aria-hidden />
          </Link>
        </div>
      )}
      <Pager offset={offset} size={pageSize} total={data.total} turn={turn} />
    </section>
  );
}
function Collection() {
  const [records, show] = useState(useDeskQuery().get("tab") === "library");
  const [filter, find] = useState({ q: "", project: "", offset: 0 });
  const [key, select] = useState("");
  const [notice, notify] = useState("");
  const [saving, save] = useState<SavePlan>();
  const [removing, forget] = useState<Bookmark>();
  const { q, project, offset } = filter;
  const available = useRead("projects", (s) => read("projects", projects, s));
  const { data, error, reload } = useRead(
    JSON.stringify({ filter, records }),
    async (s) => (records ? null : journal.saved(q, project, offset, s)),
  );
  const selected = data?.items.find((m) => m.target === key) ?? data?.items[0];
  const done = (message: string) => {
    save(undefined);
    forget(undefined);
    notify(message);
    if (removing && offset > 0 && data?.items.length === 1)
      find({ ...filter, offset: offset - 20 });
    else reload();
  };
  const reset = (next: typeof filter) => {
    find(next);
    select("");
    notify("");
  };
  return (
    <>
      <Heading title="我的收藏" subtitle="按项目找回问答、报告、资讯和方法。">
        <Link prefetch={false} className="outline-action" href="/methods">
          打开方法库
        </Link>
      </Heading>
      <div
        className="work-tabs saved-switch"
        role="group"
        aria-label="收藏分类"
      >
        {[false, true].map((library) => (
          <button
            type="button"
            key={String(library)}
            aria-pressed={records === library}
            onClick={() => {
              if (library === records) return;
              show(library);
              reset({ ...filter, offset: 0 });
              history.replaceState(
                history.state,
                "",
                library ? "/bookmarks?tab=library" : "/bookmarks?manage=1",
              );
            }}
          >
            {library ? "问答与报告" : "资讯与方法"}
          </button>
        ))}
      </div>
      <FindJournal
        hint={records ? "查收藏的问答与报告" : "查收藏、项目或模板"}
        active={!!q || !!project}
        submit={(value) => reset({ ...filter, q: value, offset: 0 })}
        reset={() => reset({ q: "", project: "", offset: 0 })}
      >
        <select
          className="work-input"
          aria-label="按项目筛选"
          value={project}
          onChange={(e) =>
            reset({ ...filter, project: e.target.value, offset: 0 })
          }
        >
          <option value="">所有项目</option>
          {available.data?.projects.map((p) => (
            <option value={p.id} key={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </FindJournal>
      <Result>{notice}</Result>
      {available.error && (
        <ReadState error={available.error} reload={available.reload} />
      )}
      {records ? (
        <SavedRecords
          q={q}
          project={project}
          offset={offset}
          group={available.data?.projects ?? []}
          turn={(n) => {
            reset({ ...filter, offset: n });
            window.scrollTo(0, 0);
          }}
        />
      ) : !data ? (
        <ReadState error={error} reload={reload} />
      ) : !selected ? (
        <div className="empty-box">
          {q || project || offset
            ? "没找到匹配的收藏。"
            : "还没有收藏。在 AI 观察或方法库里点「收藏」即可保存。"}
          {offset > 0 && (
            <button
              className="text-link"
              onClick={() => reset({ ...filter, offset: 0 })}
            >
              回到第一页
            </button>
          )}
          <Link prefetch={false} href="/news" className="text-link">
            查看 AI 观察
          </Link>
        </div>
      ) : (
        <div className="journal-grid">
          <aside className="journal-index" aria-label="收藏列表">
            <div className="journal-eyebrow">收藏 · {data.total}</div>
            <div className="journal-options">
              {data.items.map((item) => (
                <button
                  key={item.target}
                  aria-pressed={item.target === selected.target}
                  type="button"
                  onClick={(e) => {
                    revealSelection(e);
                    select(item.target);
                    notify("");
                  }}
                >
                  <strong>
                    {item.title}
                    <small>
                      {names[item.kind]}
                      {item.project_name && " · " + item.project_name}
                      {item.evidence?.archived && " · 旧版"}
                    </small>
                  </strong>
                  <CaretRight aria-hidden />
                </button>
              ))}
            </div>
            <Pager
              offset={offset}
              size={20}
              total={data.total}
              turn={(n) => reset({ ...filter, offset: n })}
            />
          </aside>
          <SelectionDetail>
            <SavedInfo
              key={selected.target}
              item={selected}
              save={save}
              forget={() => forget(selected)}
            />
          </SelectionDetail>
        </div>
      )}
      {saving && (
        <SaveItem plan={saving} close={() => save(undefined)} done={done} />
      )}
      {removing && (
        <Forget item={removing} close={() => forget(undefined)} done={done} />
      )}
    </>
  );
}
export function BookmarksPage() {
  return (
    <Workspace section="bookmarks">
      <Collection />
    </Workspace>
  );
}

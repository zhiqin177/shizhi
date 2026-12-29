"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  projects,
  read,
  uid,
  type Project,
  type Card,
  type Page,
  entry,
  decision,
  sameId,
  write,
} from "@/lib/operations";
import {
  answerGap,
  getPage,
  clearFilters,
  namesFor,
  pageSize,
  query,
  type Filters,
} from "@/lib/library";
import { filterTokens, pageOffset, startingFilters } from "@/lib/interaction";
import { labels, originNames, stamp } from "@/lib/today";
import {
  questionHeading,
  readableExcerpt,
  readableTitle,
} from "@/lib/readable";
import {
  BookmarkSimple,
  CaretLeft,
  CaretRight,
  ChatCircleText,
  FileArrowUp,
  FileText,
  MagnifyingGlass,
  BookOpen,
  Rows,
  ShieldCheck,
  SlidersHorizontal,
  X,
} from "./icons";
import { Heading, ReadState, Result, Workspace, ActionError } from "./work";
import { useRead, useWorkspace, useAction } from "./use-work";
import { Modal } from "./dialog";
import { Matched } from "./matched";
import { Preview } from "./preview";
import { CataloguePreview } from "./desktop-reader/catalogue";
import { entryTitle } from "./desktop-reader/sequence";
import {
  RecordLink,
  RecordOrigin,
  useJourney,
  type ListPlace,
} from "./library-journey";
import { useLaunchAction } from "./tools";
import { ImportReport } from "./import-report";

export function Pager({
  offset,
  size,
  total,
  turn,
}: {
  offset: number;
  size: number;
  total: number;
  turn: (next: number) => void;
}) {
  if (total <= size && !offset) return null;
  return (
    <div className="pager">
      <button
        type="button"
        className="outline-action"
        disabled={!offset}
        onClick={() => turn(Math.max(0, offset - size))}
      >
        <CaretLeft aria-hidden />
        上一页
      </button>
      <small>
        第 {Math.floor(offset / size) + 1} /{" "}
        {Math.max(1, Math.ceil(total / size))} 页
      </small>
      <button
        type="button"
        className="outline-action"
        disabled={offset + size >= total}
        onClick={() => turn(offset + size)}
      >
        下一页
        <CaretRight aria-hidden />
      </button>
    </div>
  );
}

function EntryRow({
  item,
  group,
  term,
  title,
}: {
  item: Card;
  group: Project[];
  term: string;
  title: string;
}) {
  const Icon = item.category === "question" ? ChatCircleText : FileText;
  const sources = [...new Set(item.sources.map((s) => originNames[s.source]))];
  const names = namesFor(item, group);
  return (
    <RecordLink id={item.id} className="work-row library-row">
      <span
        className={
          "work-symbol" + (item.category === "question" ? " blue" : "")
        }
      >
        <Icon size={20} />
      </span>
      <div className="row-text">
        <div className="work-meta">
          <span>{labels[item.category]}</span>
          {item.missing && (
            <span className="work-badge warm">
              {answerGap(item.missing).label}
            </span>
          )}
          {item.corrected && <span className="work-badge">已修订</span>}
          {item.favorite && (
            <span className="work-line green-text">
              <BookmarkSimple size={14} weight="fill" />
              已收藏
            </span>
          )}
          {!!item.related.length && (
            <span>同组 {1 + item.related.length} 份</span>
          )}
        </div>
        <strong>
          <Matched value={title} term={term} />
        </strong>
        <p>
          {item.missing ? (
            answerGap(item.missing).note
          ) : (
            <Matched
              value={readableExcerpt(item.excerpt, term) || "暂无可读摘录。"}
              term={term}
            />
          )}
        </p>
        <div className="work-meta">
          <span>{sources.join("、") || "来源待补充"}</span>·
          <span>{stamp(item.updated_at)}</span>
          {names.map((n) => (
            <span key={n} className="work-badge">
              {n}
            </span>
          ))}
        </div>
      </div>
      <CaretRight size={16} aria-hidden />
    </RecordLink>
  );
}

export function PageJump({
  data,
  turn,
}: {
  data: Page;
  turn: (n: number) => void;
}) {
  const pages = Math.ceil(data.total / pageSize);
  const [number, set] = useState(String(1 + data.offset / pageSize));
  const offset = pageOffset(number, pageSize, data.total);
  if (pages <= 1) return null;
  return (
    <form
      className="jump-pages"
      aria-label="选择页码"
      onSubmit={(e) => {
        e.preventDefault();
        if (offset !== null) turn(offset);
      }}
    >
      <input
        aria-label="跳转页码"
        autoComplete="off"
        inputMode="numeric"
        onFocus={(e) => e.currentTarget.select()}
        maxLength={6}
        value={number}
        aria-invalid={offset === null}
        onChange={(e) => set(e.target.value)}
      />
      <span>/ {pages} 页</span>
      <button type="submit" disabled={offset === null}>
        跳转
      </button>
      {offset === null && (
        <small role="status">请输入 1 到 {pages} 的页码</small>
      )}
    </form>
  );
}

export function LibraryRows({
  data,
  group,
  save,
  refresh,
  compact,
  term,
  filters,
}: {
  filters?: Filters;
  term: string;
  data: Page;
  group: Project[];
  save: (item: Card) => void;
  refresh: () => void;
  compact: boolean;
}) {
  const [preview, set] = useState("");
  const [changing, track] = useState("");
  const [feedback, say] = useState("");
  const op = useAction();
  function favorite(item: Card) {
    if (op.disabled) return;
    track(item.id);
    say("");
    void op.submit(
      () =>
        write("library/" + item.id, entry, "PATCH", {
          ...decision(item),
          favorite: !item.favorite,
        }).then((record) => sameId(item.id, record)),
      (record) => {
        save({ ...item, favorite: record.favorite, version: record.version });
        say(record.favorite ? "已加入收藏" : "已取消收藏");
      },
    );
  }
  return (
    <>
      <div
        className={"work-list library-items" + (compact ? " condensed" : "")}
      >
        {data.items.map((c) => {
          const title = readableTitle(
            c.category === "question" && !filters?.includeRecords
              ? questionHeading(c.title, term)
              : c.title,
            c.missing ? "" : c.excerpt,
            term,
          );
          return (
            <div className="catalogue-record" key={c.id}>
              <EntryRow item={c} group={group} term={term} title={title} />
              <div className="record-tools">
                <button
                  type="button"
                  className="preview-trigger"
                  aria-haspopup="dialog"
                  aria-label={"预览资料 · " + title}
                  onClick={(event) => {
                    event.currentTarget.focus({ preventScroll: true });
                    set(c.id);
                  }}
                >
                  <BookOpen size={17} aria-hidden />
                  <span>预览</span>
                </button>
                <button
                  type="button"
                  className="icon-button"
                  aria-label={
                    (c.favorite ? "取消收藏资料 · " : "收藏资料 · ") + title
                  }
                  title={c.favorite ? "取消收藏" : "收藏"}
                  aria-pressed={c.favorite}
                  disabled={op.disabled}
                  onClick={() => favorite(c)}
                >
                  <BookmarkSimple
                    weight={c.favorite ? "fill" : "regular"}
                    size={19}
                    aria-hidden
                  />
                </button>
              </div>
              {changing === c.id && (
                <div className="record-feedback">
                  <span className="sr-only" role="status">
                    {op.busy ? "正在保存…" : feedback}
                  </span>
                  <ActionError error={op.error} recheck={refresh} />
                </div>
              )}
            </div>
          );
        })}
      </div>
      {preview && (filters ? (
        <CataloguePreview
          start={{ id: preview, offset: data.offset }}
          filters={filters}
          close={() => set("")}
        />
      ) : (
        // Another list (e.g. bookmarks) may have additional restrictions.
        // Use only its displayed rows until its full filters are available.
        <Modal title="资料预览" variant="preview-dialog" onClose={() => set("")}>
          <Preview
            id={preview}
            ids={data.items.map((c) => c.id)}
            titles={data.items.map((c) => entryTitle(c, term))}
            term={term}
            select={set}
            back={() => set("")}
            label="回到列表"
          />
        </Modal>
      ))}
    </>
  );
}

function Catalogue({
  group,
  initial,
  resume,
  fromSearch,
}: {
  group: Project[];
  initial: Filters;
  resume?: ListPlace;
  fromSearch: boolean;
}) {
  const { send } = useJourney();
  const [filters, choose] = useState(initial);
  const [compact, density] = useState(resume?.compact ?? false);
  const [term, type] = useState(initial.q);
  const [offset, page] = useState(resume?.offset ?? 0);
  const returning = useRef(resume);
  const { demo } = useWorkspace();
  const launch = useLaunchAction("import", !demo);
  const [upload, open] = useState(launch);
  const [expanded, toggle] = useState(resume?.expanded ?? false);
  const [notice, notify] = useState<{ message: string; id?: string }>();
  const input = useRef<HTMLInputElement>(null);
  const path = query(filters, offset);
  const { data, error, reload, install } = useRead(path, (s) =>
    getPage(path, offset, s),
  );
  useEffect(() => {
    if (fromSearch) {
      window.scrollTo(0, 0);
      input.current?.focus({ preventScroll: true });
    }
  }, [fromSearch]);
  useEffect(() => {
    const saved = returning.current;
    if (!data || !saved) return;
    const frame = requestAnimationFrame(() => {
      returning.current = undefined;
      const anchor = document.querySelector<HTMLAnchorElement>(
        '.library-row[href="/library/' + saved.id + '"]',
      );
      if (!anchor) {
        notify({ message: "资料位置已变化，已重新读取当前结果。" });
        if (!data.items.length && offset)
          page(Math.max(0, (Math.ceil(data.total / pageSize) - 1) * pageSize));
        window.scrollTo(0, 0);
        input.current?.focus({ preventScroll: true });
        return;
      }
      window.scrollTo(0, saved.scroll);
      anchor.focus({ preventScroll: true });
      const box = anchor.getBoundingClientRect();
      if (box.top < 92 || box.bottom > window.innerHeight)
        anchor.scrollIntoView({ block: "center" });
    });
    return () => cancelAnimationFrame(frame);
  }, [data, offset]);
  useEffect(() => {
    function focus(e: KeyboardEvent) {
      if (
        !e.isComposing &&
        (e.metaKey || e.ctrlKey) &&
        e.key.toLowerCase() === "k" &&
        !document.querySelector("dialog[open]")
      ) {
        e.preventDefault();
        input.current?.focus();
      }
    }
    window.addEventListener("keydown", focus);
    return () => window.removeEventListener("keydown", focus);
  }, []);
  function apply(changes: Partial<Filters>) {
    notify(undefined);
    page(0);
    choose({ ...filters, ...changes });
  }
  const reset = () => {
    type("");
    apply({ ...clearFilters, includeRecords: false });
  };
  const missingProject =
    filters.project_id && !group.some((p) => p.id === filters.project_id);
  const tokens = filterTokens(filters, group);
  const filtered = !!tokens.length;
  function turn(n: number) {
    page(n);
    window.scrollTo(0, 0);
  }
  function saved(item: Card) {
    if (!data) return;
    if (filters.favorite && !item.favorite) {
      notify({ message: "已取消收藏，这条资料仍在知识库。" });
      if (data.items.length === 1 && offset)
        turn(Math.max(0, offset - pageSize));
      else reload();
      return;
    }
    install({
      ...data,
      items: data.items.map((c) => (c.id === item.id ? item : c)),
    });
  }
  const tags = data?.available_tags ?? (filters.tag ? [filters.tag] : []);
  return (
    <>
      <Heading
        title="知识库管理"
        subtitle="这里列出全部收录记录，可按项目、来源和标签筛选，含待核对的资料。"
      >
        <Link
          prefetch={false}
          href="/bookmarks?tab=library"
          className="outline-action"
        >
          我的收藏
        </Link>
        {!demo && (
          <button className="work-button" onClick={() => open(true)}>
            <FileArrowUp size={18} />
            导入报告
          </button>
        )}
      </Heading>
      {notice && (
        <Result>
          {notice.message}
          {notice.id && (
            <Link prefetch={false} href={"/library/" + notice.id}>
              打开报告 <CaretRight />
            </Link>
          )}
        </Result>
      )}
      <form
        role="search"
        className="library-search"
        onSubmit={(e) => {
          e.preventDefault();
          apply({ q: term.trim() });
        }}
      >
        <MagnifyingGlass size={22} aria-hidden />
        <input
          aria-label="搜索知识库"
          ref={input}
          aria-keyshortcuts="Meta+k Control+k"
          value={term}
          autoComplete="off"
          spellCheck={false}
          maxLength={140}
          placeholder="搜索问题、正文、报告或主题"
          onChange={(e) => type(e.target.value)}
        />
        {term && (
          <button
            type="button"
            className="icon-button"
            aria-label="清除关键词"
            onClick={() => {
              type("");
              apply({ q: "" });
              input.current?.focus();
            }}
          >
            <X size={17} />
          </button>
        )}
        <button type="submit" className="work-button">
          搜索
        </button>
      </form>
      <div className="catalogue-tabs">
        <div className="scope-choices" role="group" aria-label="快速分类">
          {(["", ...Object.keys(labels)] as Filters["category"][]).map(
            (kind) => (
              <button
                type="button"
                key={kind}
                aria-pressed={filters.category === kind}
                onClick={() => apply({ category: kind, missing: false })}
              >
                {kind ? labels[kind] : "全部"}
              </button>
            ),
          )}
        </div>
        <div className="catalogue-actions">
          <button
            className="text-link toggle-filters"
            aria-controls="filters"
            aria-expanded={expanded}
            onClick={() => toggle(!expanded)}
          >
            <SlidersHorizontal size={17} />
            {expanded ? "收起筛选" : "筛选资料"}
            {Object.entries(filters).filter(([k, v]) => k !== "q" && !!v)
              .length > 0 && " · 已筛选"}
          </button>
          <button
            className="density"
            type="button"
            aria-pressed={compact}
            onClick={() => density(!compact)}
          >
            <Rows size={17} aria-hidden />
            {compact ? "显示摘要" : "紧凑显示"}
          </button>
        </div>
      </div>
      {filtered && (
        <div className="filter-tokens" role="group" aria-label="当前筛选条件">
          {tokens.map((t) => (
            <button
              key={Object.keys(t.remove)[0]}
              type="button"
              title={t.name}
              aria-label={"移除筛选 · " + t.name}
              onClick={() => {
                if (t.remove.q === "") type("");
                apply(t.remove);
              }}
            >
              <span>{t.name}</span>
              <X size={14} aria-hidden />
            </button>
          ))}
          <button type="button" className="text-link" onClick={reset}>
            清除筛选
          </button>
        </div>
      )}

      <div className="work-cols library-cols">
        <section className="library-results" aria-label="检索结果">
          <div className="work-line result-head">
            <h2 aria-live="polite">
              {data
                ? (filters.q ? "匹配 " : "共 ") + data.total + " 条资料"
                : error
                  ? "资料暂不可用"
                  : "正在检索…"}
            </h2>
            {data && <PageJump key={path} data={data} turn={turn} />}
          </div>
          {filters.q && <p className="sr-only">已搜索「{filters.q}」</p>}
          {!data ? (
            <ReadState error={error} reload={reload} back="library" />
          ) : data.items.length ? (
            <RecordOrigin.Provider
              value={(id) =>
                send({
                  id,
                  filters,
                  offset,
                  expanded,
                  compact,
                  scroll: window.scrollY,
                })
              }
            >
              <LibraryRows
                key={path}
                data={data}
                group={group}
                compact={compact}
                term={filters.q}
                filters={filters}
                save={saved}
                refresh={reload}
              />
            </RecordOrigin.Provider>
          ) : (
            <div className="empty-box">
              {filtered
                ? "没有匹配的资料，试试更短的关键词或减少筛选条件。"
                : "知识库还是空的。可以添加来源，或导入一份已有报告。"}
              {filtered ? (
                <div>
                  <button className="text-link" onClick={reset}>
                    查看全部资料
                  </button>
                </div>
              ) : (
                <Link prefetch={false} className="desk-cta" href="/sources">
                  管理资料来源 <CaretRight />
                </Link>
              )}
            </div>
          )}
          {data && (
            <Pager
              size={pageSize}
              offset={offset}
              total={data.total}
              turn={turn}
            />
          )}
        </section>
        <aside
          aria-label="资料筛选"
          id="filters"
          className={"work-stack" + (expanded ? " expanded" : "")}
        >
          <section className="work-panel library-filters">
            <h2>筛选资料</h2>
            <div className="work-stack">
              <label className="work-field">
                所属项目
                <select
                  value={filters.project_id}
                  onChange={(e) => apply({ project_id: e.target.value })}
                >
                  <option value="">全部项目</option>
                  {missingProject && (
                    <option value={filters.project_id}>项目已不可用</option>
                  )}
                  {group
                    .filter((p) => p.state !== "candidate")
                    .map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                </select>
              </label>
              <label className="work-field">
                资料类型
                <select
                  value={filters.category}
                  onChange={(e) =>
                    apply({
                      category: e.target.value as Filters["category"],
                      missing: false,
                    })
                  }
                >
                  <option value="">全部类型</option>
                  {Object.entries(labels).map(([k, name]) => (
                    <option key={k} value={k}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="work-field">
                来自
                <select
                  value={filters.source}
                  onChange={(e) =>
                    apply({ source: e.target.value as Filters["source"] })
                  }
                >
                  <option value="">全部来源</option>
                  {Object.entries(originNames).map(([k, name]) => (
                    <option key={k} value={k}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="work-field">
                主题标签
                <select
                  value={filters.tag}
                  onChange={(e) => apply({ tag: e.target.value })}
                >
                  <option value="">全部标签</option>
                  {tags.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <div className="library-flags">
              <label className="work-check">
                <input
                  type="checkbox"
                  checked={filters.favorite}
                  onChange={(e) => apply({ favorite: e.target.checked })}
                />
                只看收藏
              </label>
              <label className="work-check">
                <input
                  type="checkbox"
                  checked={filters.missing}
                  onChange={(e) =>
                    apply({
                      missing: e.target.checked,
                      ...(e.target.checked && { category: "question" }),
                    })
                  }
                />
                只看暂无可靠回答的问题
              </label>
              <label className="work-check">
                <input
                  type="checkbox"
                  checked={!!filters.includeRecords}
                  onChange={(e) => apply({ includeRecords: e.target.checked })}
                />
                同时显示已过滤的历史记录
              </label>
            </div>
          </section>
          <div className="work-aside">
            <ShieldCheck size={17} aria-hidden />
            检索只在本机进行。默认隐藏工作指令、进度回执和没有主题的追问，保留有明确主题的待答问题。
          </div>
        </aside>
      </div>
      {upload && (
        <ImportReport
          close={() => open(false)}
          finish={(message, id) => {
            open(false);
            notify({ message, id });
            reload();
          }}
        />
      )}
    </>
  );
}

function Library() {
  const {
    state: { arrival, revision },
  } = useJourney();
  const resume = arrival && "id" in arrival ? arrival : undefined;
  const fromSearch = !!arrival && "keyword" in arrival;
  const params = useSearchParams();
  const project = uid.safeParse(params.get("project"));
  const { data, error, reload } = useRead("projects", (s) =>
    read("projects", projects, s),
  );
  return data ? (
    <Catalogue
      key={revision}
      group={data.projects}
      fromSearch={fromSearch}
      resume={resume}
      initial={
        resume?.filters ??
        (fromSearch
          ? { ...clearFilters, q: arrival.keyword }
          : startingFilters(params, project.success ? project.data : ""))
      }
    />
  ) : (
    <ReadState error={error} reload={reload} />
  );
}
export function LibraryPage() {
  return (
    <Workspace section="library">
      <Library />
    </Workspace>
  );
}

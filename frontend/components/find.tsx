import { libraryManagement } from "@/lib/reading-navigation";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { client } from "@/lib/client";
import { clearFilters, getPage, pageSize, query } from "@/lib/library";
import { localMatches, uniqueMatches, type Match } from "@/lib/interaction";
import { readableExcerpt, readableTitle } from "@/lib/readable";
import type { Dashboard } from "@/lib/today";
import { ArrowRight, CaretRight, MagnifyingGlass, X } from "./icons";
import { Matched } from "./matched";
import { Problem, type Open } from "./lists";
import { useRead } from "./use-work";
import { Preview } from "./preview";
import { WindowReader } from "./desktop-reader/catalogue";
import { useJourney } from "./library-journey";

// Debounce only the full-text request. Matching the open desk stays instant
// and the request key changes immediately so a slow old response cannot win.
function useLookup(term: string, offset: number) {
  const path = term ? query({ ...clearFilters, q: term }, offset) : "";
  return useRead(path, async (signal) => {
    if (!path) return null;
    await new Promise<void>((resolve) => {
      const timer = setTimeout(resolve, 220);
      signal.addEventListener(
        "abort",
        () => {
          clearTimeout(timer);
          resolve();
        },
        { once: true },
      );
    });
    if (signal.aborted) return null;
    return getPage(path, offset, signal);
  });
}
export type LookupPosition = {
  text: string;
  offset: number;
  ids: string[];
  titles: string[];
  news: number[];
  paged: boolean;
  scroll: number;
  selection: number;
};
export function Find({
  desk,
  open,
  position,
  remember,
  onApply,
}: {
  onApply?: () => void;
  desk?: Dashboard;
  open?: Open;
  position?: LookupPosition;
  remember?: (s: LookupPosition) => void;
}) {
  const { send } = useJourney();
  const [text, change] = useState(position?.text ?? "");
  const [composing, compose] = useState(false);
  const [offset, page] = useState(position?.offset ?? 0);
  const [selection, point] = useState(position?.selection ?? 0);
  const [reading, show] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const restore = useRef(position?.scroll);
  const key = composing ? "" : text.trim();
  const details = useRead("projects", (s) =>
    desk ? Promise.resolve(null) : client.projects(s),
  );
  const lookup = useLookup(key, offset);
  const local = offset ? [] : localMatches(key, desk, details.data?.projects);
  const rows = uniqueMatches(local, lookup.data?.items ?? [], key);
  const ids = rows.flatMap((row) => ("entry" in row ? [row.entry] : []));
  const titles = rows.flatMap((row) =>
    "entry" in row ? [readableTitle(row.title, row.detail, key)] : [],
  );
  const active = selection < rows.length ? selection : 0;
  const total = lookup.data?.total ?? 0;
  const more = offset + pageSize < total;
  // Local hits and project matches can precede full-text hits. Only cross
  // result pages if the displayed articles have the same order as that query.
  const result = lookup.data?.items;
  const paged = !!result && (more || offset > 0) && result.length === ids.length &&
    result.every((item, i) => item.id === ids[i]);
  const scope = desk ? "本页" : "项目";
  const localSummary = local.length
    ? scope + "匹配 " + local.length + " 项"
    : key
      ? ""
      : "输入关键词查找项目和资料";
  const current = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!reading) field.current?.focus({ preventScroll: true });
  }, [reading]);
  useEffect(() => {
    if (reading || lookup.loading) return;
    const pane = field.current?.closest(".modal-body");
    if (pane && restore.current !== undefined) {
      pane.scrollTop = restore.current;
      restore.current = undefined;
    } else if (selection > 0) current.current?.scrollIntoView({ block: "nearest" });
  }, [reading, lookup.loading, selection]);
  function update(value: string) {
    restore.current = undefined;
    change(value);
    page(0);
    point(0);
  }
  function choose(row: Match) {
    const selection = rows.indexOf(row);
    const scroll = field.current?.closest(".modal-body")?.scrollTop ?? 0;
    if (open && ("entry" in row || ("view" in row && row.view.startsWith("article:")))) {
      const news = rows.flatMap((r) =>
        "view" in r && r.view.startsWith("article:") ? [Number(r.view.slice(8))] : [],
      );
      remember?.({ text, offset, ids, titles, news, selection, scroll, paged });
    }
    if ("entry" in row) {
      if (open) {
        open(`entry:${row.entry}`);
      } else {
        restore.current = scroll;
        point(selection);
        show(row.entry);
      }
    } else if ("view" in row) open?.(row.view);
    else location.assign(row.href);
  }
  function step(next: number) {
    point(next);
    requestAnimationFrame(() =>
      current.current?.scrollIntoView({ block: "nearest" }),
    );
  }
  function turn(next: number) {
    page(next);
    point(0);
    field.current?.focus();
    const body = field.current?.closest(".modal-body");
    if (body) body.scrollTop = 0;
  }
  if (reading && paged)
    return (
      <WindowReader
        start={{ id: reading, offset }}
        filters={{ ...clearFilters, q: key }}
        back={() => show("")}
        label="返回结果"
      />
    );
  if (reading)
    return (
      <Preview
        term={key}
        ids={ids}
        titles={titles}
        id={reading}
        select={show}
        back={() => show("")}
      />
    );
  return (
    <>
      <div className="lookup-field">
        <div className="input-search">
          <MagnifyingGlass size={20} aria-hidden />
          <input
            data-initial
            autoComplete="off"
            spellCheck={false}
            ref={field}
            aria-label={desk ? "查找本页与知识库" : "查找项目和知识库"}
            aria-controls="quick-results"
            aria-activedescendant={
              !composing && rows.length ? "quick-result-" + active : undefined
            }
            placeholder="搜项目、问题或报告正文"
            maxLength={140}
            value={text}
            onCompositionStart={() => compose(true)}
            onCompositionEnd={(e) => {
              compose(false);
              update(e.currentTarget.value);
            }}
            onChange={(e) => update(e.target.value)}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing || composing || e.keyCode === 229)
                return;
              if (
                (e.key === "ArrowDown" || e.key === "ArrowUp") &&
                rows.length
              ) {
                e.preventDefault();
                step(
                  (active + (e.key === "ArrowDown" ? 1 : -1) + rows.length) %
                    rows.length,
                );
              }
              if (e.key === "Enter") {
                e.preventDefault();
                if (!e.repeat && rows[active]) choose(rows[active]);
              }
            }}
          />
          {text && (
            <button
              type="button"
              className="icon-button"
              aria-label="清空查找"
              onClick={() => {
                update("");
                field.current?.focus();
              }}
            >
              <X size={16} />
            </button>
          )}
        </div>
        <p className="quiet" role="status">
          {composing ? (
            "输入完成后查找"
          ) : (
            <>
              {localSummary}
              {key && localSummary && " · "}
              {key &&
                (lookup.loading
                  ? "正在查知识库…"
                  : lookup.error
                    ? "知识库查找未完成"
                    : total
                      ? "知识库匹配 " + total + " 条"
                      : "知识库没有匹配项")}
            </>
          )}
        </p>
      </div>
      {details.error && (
        <Problem message={details.error.message} retry={details.reload} />
      )}
      {lookup.error && (
        <Problem message={lookup.error.message} retry={lookup.reload} />
      )}
      <div
        className="matches"
        id="quick-results"
        role="group"
        aria-label="查找结果"
      >
        {!composing &&
          rows.map((r, i) => {
            const entry = "entry" in r;
            const detail =
              entry && r.detail ? readableExcerpt(r.detail, key) : r.detail;
            return (
              <button
                type="button"
                key={"entry" in r ? r.entry : "view" in r ? r.view : r.href}
                id={"quick-result-" + i}
                ref={i === active ? current : undefined}
                className={"row" + (i === active ? " pointed" : "")}
                onClick={() => choose(r)}
              >
                <span className="row-copy">
                  <strong>
                    {entry ? readableTitle(r.title, detail, key) : r.title}
                  </strong>
                  <small>{r.label}</small>
                  {key &&
                    detail &&
                    detail
                      .toLocaleLowerCase()
                      .includes(key.toLocaleLowerCase()) && (
                      <span className="lookup-hit">
                        <Matched value={detail} term={key} brief />
                      </span>
                    )}
                </span>
                <CaretRight aria-hidden />
              </button>
            );
          })}
      </div>
      {!rows.length && !lookup.loading && !lookup.error && key && (
        <p className="lookup-empty">
          换个短一点的词，或在知识库按来源和主题筛选。
        </p>
      )}
      {(offset > 0 || more) && (
        <div className="pager">
          <button
            type="button"
            className="outline-action"
            disabled={offset === 0}
            onClick={() => turn(offset - pageSize)}
          >
            上一页
          </button>
          <span>第 {1 + offset / pageSize} 页</span>
          <button
            type="button"
            className="outline-action"
            disabled={!more}
            onClick={() => turn(offset + pageSize)}
          >
            下一页
          </button>
        </div>
      )}
      <div className="lookup-foot">
        <small>↑ ↓ 选择 · 回车打开 · Esc 关闭</small>
        <Link
          prefetch={false}
          className="text-link"
          href={libraryManagement}
          onNavigate={(e) => {
            if (onApply) {
              e.preventDefault();
              onApply();
            }
            send({ keyword: key });
          }}
        >
          {key ? "在知识库继续筛选" : "去知识库筛选"} <ArrowRight size={16} />
        </Link>
      </div>
    </>
  );
}

import { useEffect, useEffectEvent, useRef, useState } from "react";
import { shortDay } from "@/lib/calendar";
import { dates, get, post, projects, type Scope } from "@/lib/reader-data";
import { CalendarDots } from "../icons";
import { useRead } from "../use-work";
import styles from "./library-filters.module.css";

type Choose = (scope: Scope) => void;

// The date index covers the entire query, independently of the visible feed page.
// Older dates use the same paged calendar as the rest of the reader.
export function LibraryFilters({
  scope,
  choose,
  calendar,
  revision,
}: {
  scope: Scope;
  choose: Choose;
  calendar: () => void;
  revision: number;
}) {
  const { section, q, project_id, day } = scope;
  const index = useRead(
    "library-days:" + JSON.stringify([section, q, project_id, revision]),
    (signal) =>
      post(
        "reading/feed/days",
        dates,
        { section, q, project_id, limit: 4 },
        signal,
      ),
  );
  const portfolio = useRead("library-projects", (signal) =>
    get("reading/projects", projects, signal),
  );
  const following = portfolio.data?.projects.filter((p) => p.following) ?? [];
  const missingProject =
    project_id && !following.some((p) => p.id === project_id);
  const days = index.data?.days.map((d) => d.day) ?? [];
  if (day && !days.includes(day)) days.unshift(day);

  const input = useRef<HTMLInputElement>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState({ base: q, text: q });
  // A search from the reader's modal may replace the current query.
  if (draft.base !== q) setDraft({ base: q, text: q });
  const term = draft.text.trim();
  const canClear = !!(q || day || project_id || term);
  const apply = useEffectEvent(() => {
    if (!input.current) return;
    if (
      input.current.closest("[hidden]") ||
      document.querySelector("dialog[open]")
    ) {
      setDraft({ base: q, text: q });
      return;
    }
    choose({ ...scope, q: term });
  });
  useEffect(() => {
    if (editing || term === q) return;
    const timer = window.setTimeout(apply, 300);
    return () => window.clearTimeout(timer);
  }, [editing, term, q]);

  return (
    <section className={styles.filters} aria-label="分类筛选">
      <div className={styles.dates} role="group" aria-label="按日期筛选">
        <CalendarDots size={19} aria-hidden />
        <button
          aria-pressed={!day}
          onClick={() => choose({ ...scope, q: term, day: undefined })}
        >
          全部日期
        </button>
        {days.map((date) => (
          <button
            key={date}
            aria-pressed={date === day}
            onClick={() => choose({ ...scope, q: term, day: date })}
          >
            {date === index.data?.today
              ? "今天"
              : shortDay(
                  date,
                  date.slice(0, 4) !== index.data?.today.slice(0, 4),
                )}
          </button>
        ))}
        {!!index.data?.next_before && (
          <button onClick={calendar} disabled={editing || term !== q}>
            更多日期
          </button>
        )}
        {index.error && (
          <button onClick={index.reload}>日期读取失败，重试</button>
        )}
      </div>
      <form
        className={styles.fields}
        role="search"
        aria-label="在当前分类中筛选"
        onSubmit={(e) => {
          e.preventDefault();
          if (!editing && q !== term) choose({ ...scope, q: term });
        }}
      >
        <input
          type="search"
          ref={input}
          placeholder="按主题或原文筛选"
          aria-label="按主题或原文筛选"
          maxLength={140}
          autoComplete="off"
          value={draft.text}
          onCompositionStart={() => setEditing(true)}
          onCompositionEnd={() => setEditing(false)}
          onChange={(e) => setDraft({ base: q, text: e.target.value })}
        />
        <select
          aria-label="按项目筛选"
          value={project_id ?? ""}
          disabled={!project_id && !following.length}
          onChange={(e) =>
            choose({
              ...scope,
              q: term,
              project_id: e.target.value || undefined,
            })
          }
        >
          <option value="">全部项目</option>
          {missingProject && (
            <option value={project_id} disabled>
              {portfolio.loading ? "已选项目" : "已选项目暂不可用"}
            </option>
          )}
          {following.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </form>
      {(portfolio.error || canClear) && (
        <div className={styles.actions}>
          {portfolio.error && (
            <button onClick={portfolio.reload}>项目读取失败，重试</button>
          )}
          {canClear && (
            <button
              onClick={() => {
                setDraft({ base: q, text: "" });
                choose({ section, q: "" });
              }}
            >
              清除筛选
            </button>
          )}
        </div>
      )}
    </section>
  );
}

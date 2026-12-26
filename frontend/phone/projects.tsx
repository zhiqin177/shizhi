import { useLayoutEffect } from "react";
import {
  ArrowLeft,
  CaretDown,
  FolderOpen,
  Stack,
  Waveform,
} from "@/components/icons";
import { shortDay } from "@/lib/calendar";
import type { Progress, Projects } from "./projection";

function Updated({ value }: { value: string }) {
  if (!value) return null;
  const [day, clock] = value.split("T");
  return (
    <time className="progress-updated" dateTime={value}>
      {shortDay(day, true)} {clock} 更新
    </time>
  );
}

function ProjectCard({ item }: { item: Progress }) {
  const Icon =
    item.glyph === "layers"
      ? Stack
      : item.glyph === "voice"
        ? Waveform
        : FolderOpen;
  const { alias, latest, stage, updated, next, due, history } = item;
  return (
    <article className="progress-item">
      <div className="progress-heading">
        <h2>
          <Icon aria-hidden size={21} />
          {alias}
        </h2>
        {stage && <span>{stage}</span>}
      </div>
      <p>{latest}</p>
      {(next || due) && (
        <dl>
          {next && (
            <div>
              <dt>下一步</dt>
              <dd>{next}</dd>
            </div>
          )}
          <div>
            <dt>截止日</dt>
            <dd>
              {due ? (
                <time dateTime={due}>{shortDay(due, true)}</time>
              ) : (
                "未提供"
              )}
            </dd>
          </div>
        </dl>
      )}
      {history.length ? (
        <details className="progress-log">
          <summary>
            <span>
              <span className="show-log">查看历程</span>
              <span className="hide-log">收起历程</span>
              <CaretDown size={15} aria-hidden />
            </span>
            <Updated value={updated} />
          </summary>
          <ol aria-label={alias + "的历程"}>
            {history.map(([day, text], index) => (
              <li key={index}>
                {day.includes("-") ? (
                  <time dateTime={day}>{shortDay(day, true)}</time>
                ) : (
                  <span>{day}</span>
                )}
                <p>{text}</p>
              </li>
            ))}
          </ol>
        </details>
      ) : (
        <Updated value={updated} />
      )}
    </article>
  );
}

export function ProjectList({
  data,
  backToList,
}: {
  data: Projects;
  backToList?: () => boolean;
}) {
  useLayoutEffect(() => {
    window.scrollTo(0, 0);
  }, []);
  return (
    <>
      <header className="stream-bar progress-bar">
        <a
          href="#feed"
          className="text-link"
          aria-label="返回阅读"
          onClick={(event) => {
            if (
              !event.metaKey &&
              !event.ctrlKey &&
              !event.shiftKey &&
              !event.altKey &&
              backToList?.()
            )
              event.preventDefault();
          }}
        >
          <ArrowLeft size={18} aria-hidden />
          返回
        </a>
        <h1>项目进度</h1>
        <small>只读</small>
      </header>
      <main className="progress-page">
        {data.items.length ? (
          <>
            {data.items.map((item, i) => (
              <ProjectCard key={JSON.stringify([i, item])} item={item} />
            ))}
            <p className="stream-end">仅显示已在电脑上为本机确认的项目进度</p>
          </>
        ) : (
          <div className="stream-empty" role="status">
            <h2>暂无可查看的项目进度</h2>
            <p>请在电脑上为这台手机确认要展示的项目摘要。</p>
          </div>
        )}
      </main>
    </>
  );
}

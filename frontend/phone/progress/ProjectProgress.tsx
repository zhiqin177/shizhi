import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { shortDay } from "@/lib/calendar";
import type { ProgressCard, ReadProjects } from "./contract";
import { observeProgress, type ProgressState } from "./observe";
import "./progress.css";

function Day({ value, year }: { value: string; year: string }) {
  if (value.includes("月")) return <span>{value}</span>;
  const day = value.slice(0, 10);
  return (
    <time dateTime={value}>
      {shortDay(day, day.slice(0, 4) !== year)}
      {value.length > 10 && " " + value.slice(11) + " 更新"}
    </time>
  );
}

function Card({ item, year }: { item: ProgressCard; year: string }) {
  const { alias, stage, latest, next, due, updated, history } = item;
  const [expanded, setExpanded] = useState(false);
  const title = useId();
  const log = useId();
  const label = expanded ? "收起历程" : "查看历程";
  const stamp = updated && <Day value={updated} year={year} />;
  return (
    <article className="pp-card" aria-labelledby={title}>
      <div className="pp-heading">
        <h2 id={title}>
          <i aria-hidden className={"pp-icon pp-" + (item.glyph ?? "folder")} />
          <span>{alias}</span>
        </h2>
        {stage && <span className="pp-stage">{stage}</span>}
      </div>
      <p className="pp-latest">{latest.replace(/。(?!$)/, "。\n")}</p>
      {(next || due) && (
        <dl className="pp-plan">
          {next && (
            <div>
              <dt>下一步</dt>
              <dd>{next}</dd>
            </div>
          )}
          <div>
            <dt>截止日</dt>
            <dd>{due ? <Day value={due} year={year} /> : "未提供"}</dd>
          </div>
        </dl>
      )}
      {history.length ? (
        <>
          <button
            type="button"
            className="pp-toggle"
            aria-expanded={expanded}
            aria-controls={log}
            onClick={() => setExpanded(!expanded)}
          >
            <span>
              {label}
              <span className="phone-sr"> · {alias}</span>
              <i
                aria-hidden
                className={expanded ? "pp-icon pp-up" : "pp-icon pp-right"}
              />
            </span>
            {stamp}
          </button>
          <ol id={log} aria-label={alias + "的历程"} hidden={!expanded}>
            {expanded &&
              history.map(([day, line], index) => (
                <li key={index}>
                  <Day value={day} year={year} />
                  <span className="pp-event">{line}</span>
                </li>
              ))}
          </ol>
        </>
      ) : (
        stamp && <p className="pp-stamp">{stamp}</p>
      )}
    </article>
  );
}

const faults = {
  denied: "这台手机已无法查看项目进度。请返回阅读。",
  invalid: "无法核对这次收到的项目进度。",
  rate: "读取较频繁，请稍等一分钟再试。",
  offline: "暂时连不上电脑，请检查连接后再试。",
};

type PageProps = {
  read: ReadProjects;
  back: () => void;
};

function ProgressOverlay({ read, back }: PageProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      className="pp-dialog"
      aria-label="项目进度"
      onCancel={(event) => {
        event.preventDefault();
        back();
      }}
    >
      <ProjectProgressPage read={read} back={back} />
    </dialog>
  );
}

export function ProjectProgressPage({ read, back }: PageProps) {
  const [state, setState] = useState<ProgressState>({ phase: "loading" });
  const [source, setSource] = useState({ read });
  function reload() {
    setState({ phase: "loading" });
    setSource({ read });
  }
  if (source.read !== read) reload();
  useEffect(() => observeProgress(source.read, setState), [source]);
  return <ProgressContent state={state} back={back} reload={reload} />;
}

// The session-bound reader already owns polling, cancellation and revocation.
// Share the exact same cards without running a second polling loop.
export function ProgressContent({
  state,
  back,
  reload,
}: {
  state: ProgressState;
  back: () => void;
  reload: () => void;
}) {
  return (
    <div className="pp-page">
      <header>
        <button type="button" onClick={back} aria-label="返回阅读">
          <i aria-hidden className="pp-icon pp-back" />
          返回
        </button>
        <h1>项目进度</h1>
        <span>只读</span>
      </header>
      <section
        className="pp-list"
        aria-label="只读项目列表"
        tabIndex={0}
        aria-busy={state.phase === "loading"}
      >
        {state.phase === "loading" && (
          <p className="pp-message" role="status">
            正在读取项目进度…
          </p>
        )}
        {state.phase === "error" && (
          <div className="pp-message">
            <p role="alert">{faults[state.reason]}</p>
            {state.reason !== "denied" && (
              <button type="button" onClick={reload}>
                重新读取
              </button>
            )}
          </div>
        )}
        {state.phase === "ready" &&
          (state.page.items.length ? (
            <>
              {/* No project IDs in v1. Only keep a disclosure open for the same approved history. */}
              {state.page.items.map((item) => (
                <Card
                  key={JSON.stringify([item.alias, item.history])}
                  item={item}
                  year={state.year}
                />
              ))}
              <p className="pp-note">
                仅展示已在电脑上为这台手机确认的项目摘要
              </p>
            </>
          ) : (
            <div className="pp-message" role="status">
              <h2>暂无可查看的项目进度</h2>
              <p>请在电脑上确认要给这台手机查看的项目摘要。</p>
            </div>
          ))}
      </section>
    </div>
  );
}

// Render in the second slot of the phone's reading bar. Do not probe legacy
// readers. A missing or replaced session must also unmount any open details.
export function ProjectProgressEntry({ read }: { read?: ReadProjects }) {
  const [opened, setOpened] = useState<{ read: ReadProjects } | null>(null);
  if (opened && opened.read !== read) setOpened(null);
  if (!read) return null;
  return (
    <>
      <button
        type="button"
        className="pp-entry"
        aria-haspopup="dialog"
        onClick={(event) => {
          event.currentTarget.focus({ preventScroll: true });
          setOpened({ read });
        }}
      >
        <i aria-hidden className="pp-icon pp-folder" />
        项目进度
      </button>
      {opened &&
        createPortal(
          <ProgressOverlay read={opened.read} back={() => setOpened(null)} />,
          document.body,
        )}
    </>
  );
}

import { createContext, useContext, useState, type ReactNode } from "react";
import type { Story } from "@/lib/reader-data";
import { Modal } from "../dialog";
import { DeskLink } from "../desk-navigation";
import { useAction, usePolling } from "../use-work";
import type { Open } from "./feed";
import {
  confirmDaily,
  latestDaily,
  previewDaily,
  rereadDaily,
  saveToProject,
  type Picked,
  type ProjectSignal,
  type Run,
} from "./organizer-data";
import styles from "./organizer.module.css";

const scope = { section: "all", q: "", daily_only: true } as const;
const labels = {
  waiting: "核对将发送的摘录",
  queued: "已确认，等待整理",
  running: "正在整理",
  done: "整理结果",
  fallback: "仅保留本机资料",
};
const lens = {
  announcement: "发布方消息",
  benchmark: "评测",
  feedback: "个人反馈",
  practice: "产品方法",
  lead: "待核实线索",
  noise: "不建议采用",
};

function inProgress(run: Run) {
  return run.state === "queued" || run.state === "running";
}

function RunDialog({
  initial,
  close,
  open,
}: {
  initial: Run;
  close: (completed: boolean) => void;
  open: Open;
}) {
  const [run, show] = useState(initial);
  const [checked, check] = useState(false);
  const [reading, read] = useState(false);
  const action = useAction();
  const polling = usePolling(
    inProgress(run) || reading ? run.id : null,
    (s) => rereadDaily(run, s),
    (next) => {
      action.clear();
      read(false);
      show(next);
      return inProgress(next);
    },
  );
  const n = run.materials.length;
  const done = run.state === "done";
  const leave = () => close(done);
  const review = () => {
    check(false);
    read(true);
    polling.reconnect();
  };
  return (
    <Modal title={labels[run.state]} onClose={leave} variant="reading-modal">
      <div className={styles.review}>
        <p>
          {run.target}
          {run.model && " · " + run.model} · 仅使用订阅额度
        </p>
        {run.can_confirm && (
          <p>
            仅发送下方 {n}{" "}
            条公开摘录及编号。标题和出处供你核对，项目资料、私人问答和收藏信息留在本机。不会切换到按量服务。
          </p>
        )}
        {inProgress(run) && (
          <p role="status">
            可以关闭窗口，稍后点「上次整理」查看进度。重读状态不会重复发送。
          </p>
        )}
        {run.error && <p role="alert">{run.error.message}</p>}
        {run.error?.code === "check_required" && (
          <DeskLink href="/models?tab=accounts">到模型与授权核对 ChatGPT 订阅 ›</DeskLink>
        )}
        {done && <p>AI 按公开摘录整理，判断和建议请结合原文核实。</p>}
        {run.sources.map((source, i) => {
          const note = run.summary?.items[i];
          const key = "article:" + source.id;
          return (
            <section key={source.id}>
              <h3>
                {source.ref} · {source.title}
              </h3>
              {note ? (
                <>
                  <small>
                    {lens[note.lens]} · {note.theme}
                  </small>
                  <h4>{note.headline}</h4>
                  <p>{note.summary}</p>
                  <p>
                    <strong>为什么值得看</strong> {note.why}
                  </p>
                  <p>
                    <strong>接下来核对</strong> {note.check}
                  </p>
                  <blockquote>“{note.quote}”</blockquote>
                  <details>
                    <summary>查看本次摘录</summary>
                    <p>{run.materials[i].text}</p>
                  </details>
                </>
              ) : (
                <blockquote>{run.materials[i].text}</blockquote>
              )}
              <button
                type="button"
                className={styles.link}
                onClick={() => {
                  // Return to the same feed when the source dialog is dismissed.
                  close(false);
                  open(
                    {
                      scope,
                      anchor: key,
                      link: {
                        key,
                        version: source.version,
                        title: source.title,
                      },
                    },
                    true,
                  );
                }}
              >
                查看出处 · {source.ref} ›
              </button>
            </section>
          );
        })}
        {run.can_confirm && !action.error && !reading && (
          <label className={styles.checkbox}>
            <input
              type="checkbox"
              checked={checked}
              disabled={action.busy}
              onChange={(e) => check(e.currentTarget.checked)}
            />
            我已核对这 {n} 条摘录，同意本次发送给 ChatGPT
          </label>
        )}
        {action.error && (
          <p role="alert">
            {action.error.message} 请先重读本次状态，系统不会自动重发。
          </p>
        )}
        {polling.fault && (
          <p role="alert">暂时读不到最新进度。{polling.fault.error.message}</p>
        )}
        <div className="reading-actions">
          {run.can_confirm && !action.error && !reading && (
            <button
              type="button"
              className="reading-primary"
              disabled={!checked || action.disabled}
              onClick={() => {
                check(false);
                void action.submit(() => confirmDaily(run), show);
              }}
            >
              {action.busy ? "正在确认…" : "确认发送 " + n + " 条并整理一次"}
            </button>
          )}
          {inProgress(run) ? (
            <button type="button" onClick={polling.reconnect}>
              刷新状态
            </button>
          ) : (
            <button
              type="button"
              disabled={action.busy || (reading && !polling.fault)}
              onClick={review}
            >
              {reading && !polling.fault ? "正在重读…" : "重读本次状态"}
            </button>
          )}
          <button type="button" onClick={leave}>
            {run.can_confirm ? "返回选材" : "回到阅读"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

const Selection = createContext<{
  items: Picked[];
  toggle: (item: Story) => void;
  busy: boolean;
} | null>(null);

export function DailyChoice({ item }: { item: Story }) {
  const choice = useContext(Selection);
  if (!choice || !item.key.startsWith("article:")) return null;
  if (item.corrected) return <small>本人核对过的资讯仅供本机阅读</small>;
  const picked = choice.items.some((i) => i.key === item.key);
  return (
    <label className={styles.checkbox}>
      <input
        type="checkbox"
        checked={picked}
        disabled={choice.busy || (!picked && choice.items.length >= 10)}
        aria-label={"选择整理 · " + item.title}
        onChange={() => choice.toggle(item)}
      />
      {picked ? "已选入本次整理" : "选入本次整理"}
    </label>
  );
}

export function DailyOrganizer({
  children,
  open,
  reset,
}: {
  children: ReactNode;
  open: Open;
  reset: () => void;
}) {
  const [items, set] = useState<Picked[] | null>(null);
  const [current, show] = useState<Run>();
  const [empty, setEmpty] = useState(false);
  const action = useAction();
  function toggle({ key, version, corrected, id }: Story) {
    action.clear();
    set((old) => {
      if (!old) return null;
      if (old.some((item) => item.key === key))
        return old.filter((item) => item.key !== key);
      return old.length < 10 ? [...old, { key, version, corrected, id }] : old;
    });
  }
  return (
    <Selection.Provider value={items && { items, toggle, busy: action.busy }}>
      <div className={styles.toolbar} data-choosing={!!items}>
        {items ? (
          <>
            <span aria-live="polite">已选 {items.length} / 10 条</span>
            <button
              type="button"
              className={styles.main}
              disabled={!items.length || action.disabled}
              onClick={() =>
                void action.submit(() => previewDaily(items), show)
              }
            >
              {action.busy ? "正在核对…" : "预览发送内容"}
            </button>
            <button
              type="button"
              disabled={action.busy}
              onClick={() => {
                action.clear();
                set(null);
              }}
            >
              取消
            </button>
            <small>只选公开资讯。预览在本机完成，确认前不会发送。</small>
          </>
        ) : (
          <>
            <button
              type="button"
              className={styles.main}
              disabled={action.busy}
              onClick={() => {
                action.clear();
                setEmpty(false);
                set([]);
              }}
            >
              智能整理
            </button>
            <span>选取公开资讯，逐条核对后发送</span>
            <button
              type="button"
              disabled={action.disabled}
              onClick={() => {
                void action.submit(latestDaily, (run) => {
                  setEmpty(!run);
                  show(run ?? undefined);
                });
              }}
            >
              {action.busy ? "正在读取…" : "上次整理"}
            </button>
            {empty && <small role="status">还没有整理记录。</small>}
          </>
        )}
        {action.error && (
          <small role="alert">
            {action.error.status === 422
              ? "选中内容可能含有敏感信息、链接或不完整的句子，请调整选材。"
              : action.error.message}
            {action.blocked && (
              <button type="button" onClick={reset}>
                重新读取列表
              </button>
            )}
          </small>
        )}
      </div>
      {children}
      {current && (
        <RunDialog
          initial={current}
          open={open}
          close={(done) => {
            show(undefined);
            if (done) reset();
          }}
        />
      )}
    </Selection.Provider>
  );
}

const field = { name: "名称", stage: "当前进度", next_step: "下一步" };
export function ProjectHint({
  item,
  hint,
  reset,
}: {
  item: Story;
  hint: ProjectSignal;
  reset: () => void;
}) {
  const action = useAction();
  const [saved, linked] = useState(false);
  const name = "「" + hint.name + "」";
  return (
    <div className={styles.hint}>
      {hint.basis === "linked" || saved ? (
        <span role="status">已收藏并关联到{name}</span>
      ) : (
        <>
          <span>
            本机匹配 · 此条资讯和{name}的{field[hint.basis]}都提到“{hint.term}”
          </span>
          <button
            type="button"
            disabled={action.disabled}
            onClick={() =>
              void action.submit(
                () => saveToProject(item, hint),
                () => linked(true),
              )
            }
          >
            {action.busy
              ? "正在保存…"
              : (item.favorite ? "关联到" : "收藏到") + name}
          </button>
          {action.error && (
            <span role="alert">
              {action.error.message}{" "}
              <button type="button" onClick={reset}>
                刷新列表
              </button>
            </span>
          )}
        </>
      )}
    </div>
  );
}

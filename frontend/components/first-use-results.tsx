import { useState } from "react";
import {
  type Receipt,
  canRetry,
  readReceipt,
  retrySource,
  resultText,
} from "@/lib/first-use";
import { pending } from "@/lib/operations";
import { issues } from "@/lib/source-issues";
import { route } from "@/lib/reading-navigation";
import { useAction, usePolling } from "./use-work";
import { Modal } from "./dialog";
import { Check, WarningCircle, ArrowsClockwise } from "./icons";
import { ActionError, PollNotice } from "./work";
import s from "./first-use.module.css";

export type Destination = "today" | "research" | "library";
function ReceiptRow({
  item,
  update,
  expanded,
  retry,
  disabled,
}: {
  item: Receipt;
  update: (value: Receipt) => void;
  expanded: boolean;
  retry: () => void;
  disabled: boolean;
}) {
  const job = item.recent;
  const active = pending(job.state);
  const problem =
    !active &&
    (job.state !== "done" ||
      job.stats.failed > 0 ||
      job.stats.issues.length > 0);
  const Icon = active ? ArrowsClockwise : problem ? WarningCircle : Check;
  const poll = usePolling(
    active ? job.id : null,
    (signal) => readReceipt(item, signal),
    (newer) => {
      update(newer);
      return pending(newer.recent.state);
    },
  );
  return (
    <div className={s.result} data-warning={problem}>
      <div>
        <Icon aria-hidden size={17} />
        <strong>{item.label}</strong>
        <small>{resultText(job)}</small>
      </div>
      {problem && expanded && (
        <>
          {job.stats.issues.length ? (
            job.stats.issues.map((key) => (
              <p key={key}>
                {Object.hasOwn(issues, key)
                  ? issues[key]
                  : "有内容未能读取，请到资料来源核对。"}
              </p>
            ))
          ) : (
            <p>{job.message || "请到资料来源核对读取位置和权限。"}</p>
          )}
          {canRetry(job) && (
            <button
              type="button"
              className={s.text}
              disabled={disabled}
              onClick={retry}
            >
              只重试这个来源
            </button>
          )}
        </>
      )}
      <PollNotice poll={poll} />
    </div>
  );
}

export function ImportResults({
  rows,
  manual,
  close,
  open,
}: {
  rows: Receipt[];
  manual: () => void;
  close: () => void;
  open: (d: Destination) => void;
}) {
  const [current, set] = useState(rows);
  const [expanded, reveal] = useState(false);
  const [earlier, keep] = useState<Receipt[]>([]);
  const action = useAction();
  function update(previous: Receipt, next: Receipt) {
    set((items) =>
      items.map((item) =>
        item.recent.id === previous.recent.id ? next : item,
      ),
    );
  }
  const active = current.some((r) => pending(r.recent.state));
  const problems = current.filter(
    ({ recent: r }) =>
      !pending(r.state) &&
      (r.state !== "done" || r.stats.failed || r.stats.issues.length),
  );
  const saved = [...earlier, ...current].filter(
    ({ recent: r }) => !pending(r.state) && (r.stats.added || r.stats.updated),
  );
  const added = saved.reduce((total, row) => total + row.recent.stats.added, 0);
  const updated = saved.reduce(
    (total, row) => total + row.recent.stats.updated,
    0,
  );
  const title = active
    ? "正在收录资料"
    : added
      ? "已新增 " + added + " 条资料"
      : updated
        ? "已更新 " + updated + " 条资料"
        : problems.length
          ? "有来源未能完成收录"
          : "本次没有新增资料";
  const news = saved.some((r) => r.kind === "grok_daily");
  const questions = saved.some(
    (r) => r.kind === "orca" || r.kind.endsWith("_history"),
  );
  const files = saved.some(
    (r) => r.kind === "ai_file" || r.kind === "ai_folder",
  );
  const exit = () => {
    if (!action.busy) close();
  };
  return (
    <Modal title={title} variant={s.card} onClose={exit}>
      <p aria-live="polite">
        {active
          ? "关闭后仍可在「资料来源」查看本次进度。"
          : problems.length
            ? problems.length + " 个来源需核对。已收录的资料会保留。"
            : "来源已保留，不会自动同步。可在「资料来源」调整收件计划。"}
      </p>
      <div className={s.results}>
        {current.map((item) => (
          <ReceiptRow
            key={item.id}
            item={item}
            expanded={expanded || !saved.length}
            update={(next) => update(item, next)}
            disabled={action.disabled}
            retry={() =>
              void action.submit(
                () => retrySource(item),
                (next) => {
                  keep((old) => [...old, item]);
                  update(item, next);
                },
              )
            }
          />
        ))}
      </div>
      <ActionError
        error={action.error}
        recheck={() => window.location.assign(route("sources"))}
      />
      {!!problems.length && !!saved.length && (
        <button
          type="button"
          className={s.text}
          aria-expanded={expanded}
          onClick={() => reveal(!expanded)}
        >
          {expanded ? "收起原因" : "查看未收录原因"}
        </button>
      )}
      {!active && (!!problems.length || !saved.length) && (
        <button
          type="button"
          className={s.text}
          disabled={action.disabled}
          onClick={manual}
        >
          手动添加资料
        </button>
      )}
      <footer className={s.actions}>
        <a href={route("sources")} className={s.text}>
          资料来源
        </a>
        {questions && (
          <button
            type="button"
            disabled={action.busy}
            className={news || files ? s.secondary : s.primary}
            onClick={() => open("research")}
          >
            研究问答
          </button>
        )}
        {files && (
          <button
            type="button"
            disabled={action.busy}
            className={news ? s.secondary : s.primary}
            onClick={() => open("library")}
          >
            去知识库
          </button>
        )}
        {news && (
          <button
            type="button"
            disabled={action.busy}
            className={s.primary}
            onClick={() => open("today")}
          >
            去阅读
          </button>
        )}
        {!news && !questions && !files && (
          <button
            type="button"
            className={s.primary}
            disabled={action.busy}
            onClick={exit}
          >
            {active ? "稍后查看" : "完成"}
          </button>
        )}
      </footer>
    </Modal>
  );
}

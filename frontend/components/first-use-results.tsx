import { useState } from "react";
import {
  type Receipt,
  canRetry,
  readReceipt,
  retrySource,
  resultText,
} from "@/lib/first-use";
import { pending } from "@/lib/operations";
import { receiptNotes, receiptText } from "@/lib/intake-window";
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
  const note = !active && job.window && receiptNotes(job.window);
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
      {note && <p>{note}</p>}
      {job.window?.resumed && <p>接续上次进度，仍按原确认时间收录。</p>}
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
  projects,
  unsupported,
  close,
  open,
}: {
  rows: Receipt[];
  manual: () => void;
  projects?: (start: "folder" | "manual" | "apps") => void;
  unsupported?: boolean;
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
  const period = rows[0]?.recent.window;
  const title = active
    ? "正在整理资料…"
    : problems.length
      ? "有来源未能完成收录"
      : !added && !updated
        ? "本次没有新增资料"
        : "本次收录完成";
  const counts = [
    added && "新增 " + added + " 条",
    updated && "更新 " + updated + " 条",
  ]
    .filter(Boolean)
    .join("，");
  const onlyFile =
    rows.length === 1 &&
    (rows[0].kind === "ai_file" || rows[0].kind === "ai_folder");
  const finished = current.filter((r) => !pending(r.recent.state)).length;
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
          ? "只核对所选时间内的资料。关闭后可在「资料来源」查看进度。"
          : problems.length
            ? problems.length + " 个来源需核对。已收录的资料会保留。"
            : "来源已保留，不会自动同步。可在「资料来源」调整收件计划。"}
      </p>
      {period && (
        <dl className={s.summary}>
          <div>
            <dt>收录时间</dt>
            <dd>{receiptText(period)}</dd>
          </div>
          <div>
            <dt>{onlyFile ? "收录来源" : "已核对"}</dt>
            <dd>
              {onlyFile ? (
                <bdi>
                  {rows[0].location.split("/").filter(Boolean).at(-1) ||
                    rows[0].label}
                </bdi>
              ) : (
                (active ? finished + " / " : "") +
                rows.length +
                (rows.every(
                  (r) => r.kind !== "ai_file" && r.kind !== "ai_folder",
                )
                  ? " 个应用"
                  : " 项来源")
              )}
            </dd>
          </div>
          {!active && counts && (
            <div>
              <dt>资料记录</dt>
              <dd>{counts}</dd>
            </div>
          )}
        </dl>
      )}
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
      {!active && !!saved.length && (news || questions) && (
        <p className={s.hint}>资讯在「全部」中阅读，研究问答单独显示。</p>
      )}
      <ActionError
        error={action.error}
        recheck={() => window.location.assign(route("sources"))}
      />
      {action.error?.code === "date_changed" && (
        <p className={s.hint}>
          请打开「资料来源」，点该来源的「按日期补收」重新选择。
        </p>
      )}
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
      {unsupported && (
        <p role="status" className={s.hint}>
          收录已提交，但本机服务没有返回项目清单。可以单独选择工作区，无需重复收录。
        </p>
      )}
      {projects && (
        <div className={s.entryExtras}>
          <span>在研项目</span>
          {!unsupported && (
            <button
              type="button"
              disabled={action.busy}
              onClick={() => projects("apps")}
            >
              从应用识别
            </button>
          )}
          <button
            type="button"
            disabled={action.busy}
            onClick={() => projects("folder")}
          >
            选择工作区 ›
          </button>
          <button
            type="button"
            disabled={action.busy}
            onClick={() => projects("manual")}
          >
            手动添加项目
          </button>
        </div>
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

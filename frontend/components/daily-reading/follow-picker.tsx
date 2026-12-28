"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { shortDay } from "@/lib/calendar";
import { ReadError } from "@/lib/client";
import {
  decideProject,
  folderLabel,
  folderNotice,
  getPortfolio,
  needsFolder,
  verifyFolder,
  getTimeline,
  type Summary,
} from "@/lib/project-reading";
import { DeskLink } from "../desk-navigation";
import { Modal } from "../dialog";
import { Plus } from "../icons";
import { useAction, useRead } from "../use-work";
import { ReadState } from "../work";
import styles from "./follow-picker.module.css";

type Props = { onChange: () => void };

function ProjectInfo({ project: p }: { project: Summary }) {
  return (
    <div className={styles.info}>
      <strong>{p.name}</strong>
      {p.intro && <span>{p.intro}</span>}
      <small>
        <b>
          {p.following ? "已跟进" : p.state === "paused" ? "已暂停" : "候选"}
        </b>
        {p.recorded_status === "finished" && " · 已完成"}
        {p.folder_check && " · " + folderLabel(p)}
        {" · "}
        {p.stage || "阶段待定"}
        {" · "}
        {p.due ? (
          <time dateTime={p.due}>截止日 {shortDay(p.due, true)}</time>
        ) : (
          "截止日待定"
        )}
      </small>
    </div>
  );
}

function unchanged(a: Summary, b: Summary) {
  return (
    a.stage === b.stage &&
    a.next_step === b.next_step &&
    a.risk === b.risk &&
    a.due === b.due &&
    a.recorded_status === b.recorded_status
  );
}

// Never apply the choice to a newer version than the one the reader saw.
async function changeFollow(p: Summary, signal: AbortSignal) {
  const page = await getTimeline(p.id, signal);
  signal.throwIfAborted();
  const latest = page.project;
  if (
    latest.version !== p.version ||
    latest.intro_version !== p.intro_version ||
    latest.name !== p.name ||
    latest.state !== p.state ||
    !unchanged(p, latest)
  ) {
    throw new ReadError("stale_version", 409);
  }
  const next = await decideProject(page, {
    action: "follow",
    following: !p.following,
  });
  if (!unchanged(p, next.project)) throw new ReadError("stale");
  return next.project;
}

function FollowDialog({ close, onChange }: Props & { close: () => void }) {
  const [recheck, check] = useState<Summary>();
  const { data, error, reload, update } = useRead(
    "reading/follow-picker",
    async (signal) => {
      const list = await getPortfolio(signal);
      // A lost receipt can still mean a committed change. Refresh the
      // underlying portfolio only when the re-read shows a different record.
      if (
        !signal.aborted &&
        recheck &&
        list.projects.find((p) => p.id === recheck.id)?.version !==
          recheck.version
      )
        onChange();
      return list;
    },
  );
  const [selected, select] = useState<Summary>();
  const [message, notify] = useState("");
  const [origin, remember] = useState<{ id: string; top: number }>();
  const row = useRef<HTMLButtonElement>(null);
  const back = useRef<HTMLButtonElement>(null);
  const recover = useRef<HTMLButtonElement>(null);
  const preflight = useRef<AbortController | null>(null);
  const op = useAction();

  useLayoutEffect(() => () => preflight.current?.abort(), []);

  useLayoutEffect(() => {
    if (op.error) {
      recover.current?.focus();
    } else if (selected) {
      back.current?.focus();
    } else if (origin && row.current) {
      const body = row.current.closest('[role="region"]');
      if (body) body.scrollTop = origin.top;
      row.current.focus({ preventScroll: true });
    }
  }, [selected, origin, data, op.error]);

  function returnToList() {
    if (op.busy) return;
    if (op.error) {
      check(selected);
      op.clear();
      reload();
    }
    select(undefined);
  }

  const checking = selected && !selected.following && needsFolder(selected);
  const canRetry = checking && op.error?.status === 422;

  function verify(p: Summary) {
    if (op.busy || (op.error && !canRetry)) return;
    void op.submit(
      () => verifyFolder(p),
      ({ project }) => {
        update((list) => ({
          ...list,
          projects: list.projects.map((item) =>
            item.id === project.id ? project : item,
          ),
        }));
        select(project);
      },
    );
  }

  function confirm(p: Summary) {
    if (op.busy || op.error) return;
    void op.submit(
      () => {
        preflight.current = new AbortController();
        return changeFollow(p, preflight.current.signal);
      },
      (next) => {
        update((list) => ({
          ...list,
          projects: list.projects.map((item) =>
            item.id === next.id ? next : item,
          ),
        }));
        notify(
          !next.following
            ? "已停止跟进，关联进度来源已停用。"
            : next.recorded_status === "finished"
              ? "已恢复跟进，完成状态保留，不再提醒。"
              : "已加入今日。",
        );
        select(undefined);
        onChange();
      },
    );
  }

  return (
    <Modal
      title={
        selected
          ? checking
            ? "先核验项目文件夹"
            : selected.following
              ? "停止跟进这个项目？"
              : "跟进这个项目？"
          : "选择跟进"
      }
      variant="reading-modal"
      onClose={selected ? returnToList : close}
    >
      {selected ? (
        <>
          <ProjectInfo project={selected} />
          <p className={styles.notice}>
            {checking
              ? folderNotice + " 核验后仍需你确认跟进。"
              : selected.following
                ? "从今日移除，并停用关联的进度来源。资料和历史保留，恢复跟进后需单独开启来源。"
                : selected.recorded_status === "finished"
                  ? "项目仍为已完成，不恢复提醒，也不会自动启用进度来源。"
                  : selected.state === "paused"
                    ? "恢复今日提醒，进度来源仍需单独开启。"
                    : "将这个项目加入今日。不会自动采纳进度建议或授权读取资料。"}
            阶段、截止日和本人状态保持不变。
          </p>
          {op.error && (
            <div className={styles.error} role="alert">
              {op.error.message}
              {!canRetry && (
                <>
                  {" "}
                  请先核对最新记录，系统不会重复提交。
                  <button
                    ref={recover}
                    type="button"
                    className={styles.outline}
                    onClick={returnToList}
                  >
                    重新读取
                  </button>
                </>
              )}
            </div>
          )}
          <div className={styles.controls}>
            <button
              ref={back}
              type="button"
              className={styles.outline}
              disabled={op.busy}
              onClick={returnToList}
            >
              返回
            </button>
            <button
              type="button"
              className={styles.primary}
              ref={canRetry ? recover : undefined}
              disabled={op.busy || (!!op.error && !canRetry)}
              onClick={() => (checking ? verify(selected) : confirm(selected))}
            >
              {op.busy
                ? checking
                  ? "正在选择并核验…"
                  : "正在保存…"
                : checking
                  ? canRetry
                    ? "重新选择并核验"
                    : "选择并核验文件夹"
                  : selected.following
                    ? "确认停止跟进"
                    : "确认跟进"}
            </button>
          </div>
        </>
      ) : (
        <>
          <p className={styles.hint}>
            只将选中的项目加入日程。进度、验收和期限仍由你确认。
          </p>
          {!data ? (
            <ReadState error={error} reload={reload} />
          ) : !data.projects.length ? (
            <p className={styles.notice}>
              暂无项目。可在项目管理中新建候选项目。
            </p>
          ) : (
            <ul className={styles.list}>
              {data.projects.map((p) => (
                <li key={p.id}>
                  <ProjectInfo project={p} />
                  <button
                    type="button"
                    ref={p.id === origin?.id ? row : undefined}
                    className={styles.outline}
                    aria-description={p.name}
                    onClick={(event) => {
                      remember({
                        id: p.id,
                        top:
                          event.currentTarget.closest('[role="region"]')
                            ?.scrollTop ?? 0,
                      });
                      notify("");
                      select(p);
                    }}
                  >
                    {p.following
                      ? "取消跟进"
                      : p.state === "paused"
                        ? "恢复跟进"
                        : "跟进项目"}
                  </button>
                  {p.id === origin?.id && message && (
                    <span className={styles.result} role="status">
                      {message}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
          <p className={styles.hint}>已完成的项目不会因历史更新自动重开。</p>
          <div className={styles.controls}>
            <DeskLink href="/projects?state=candidate">管理候选项目 ›</DeskLink>
            <button type="button" className={styles.primary} onClick={close}>
              完成
            </button>
          </div>
        </>
      )}
    </Modal>
  );
}

export function FollowPicker({ onChange }: Props) {
  const [opened, open] = useState(false);
  return (
    <>
      <button
        type="button"
        className={styles.trigger}
        aria-haspopup="dialog"
        onClick={() => open(true)}
      >
        <Plus size={16} aria-hidden /> 选择跟进
      </button>
      {opened && <FollowDialog close={() => open(false)} onChange={onChange} />}
    </>
  );
}

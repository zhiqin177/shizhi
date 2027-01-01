import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { DirectoryView } from "./project-directory";
import {
  changeDirectory,
  chooseDirectory,
  reviewCandidate,
  unbound,
  type Candidate,
  type Index,
  type Review,
} from "@/lib/project-index";
import { addCandidates, getChoices, getPending } from "@/lib/project-choices";
import { explain } from "@/lib/client";
import { revoked } from "@/lib/desk-reads";
import { getPortfolio } from "@/lib/project-reading";
import { Modal } from "./dialog";
import { useAction, useRead, useWorkspace } from "./use-work";
import { ReadState } from "./work";
import styles from "./project-discovery.module.css";

type Enter = (id: string) => void;
export function ProjectDiscovery({
  changed,
  enter,
  compact = false,
  recognize,
}: {
  recognize?: () => void;
  changed: () => void;
  enter?: Enter;
  compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const { demo, deny } = useWorkspace();
  const [pending, setPending] = useState(0);
  useEffect(() => {
    if (demo || open || compact) return;
    const controller = new AbortController();
    const { signal } = controller;
    let loading = false;
    async function count() {
      if (document.hidden || signal.aborted || loading) return;
      loading = true;
      try {
        const next = await getPending(signal);
        if (!signal.aborted) setPending(next.count);
      } catch (error) {
        if (signal.aborted) return;
        const fault = explain(error);
        if (revoked(fault)) deny(fault);
        if (fault.code === "restricted_mode" || fault.status === 404)
          controller.abort();
      } finally {
        loading = false;
      }
    }
    // Observe the saved count while this project page is visible. Never trigger a scan.
    void count();
    const timer = window.setInterval(count, 60_000);
    document.addEventListener("visibilitychange", count);
    window.addEventListener("focus", count);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", count);
      window.removeEventListener("focus", count);
    };
  }, [demo, open, deny, compact]);
  if (demo) return null;
  const trigger = (
    <button
      type="button"
      className={enter ? "text-link" : "outline-action"}
      aria-haspopup="dialog"
      onClick={() => setOpen(true)}
    >
      {compact ? "管理工作区 ›" : "发现本机项目"}
      {pending > 0 && (
        <span className={styles.pending}>{pending} 个项目待核对</span>
      )}
    </button>
  );
  return (
    <>
      {enter && !compact ? (
        <div className="reading-caption">
          {trigger} · 从授权文件夹查找项目，核对后再加入候选。
        </div>
      ) : (
        trigger
      )}
      {open && (
        <ProjectDiscoveryDialog
          pendingOnly={pending > 0}
          recognize={
            recognize &&
            (() => {
              setOpen(false);
              recognize();
            })
          }
          close={(dirty, next) => {
            setOpen(false);
            if (next) {
              if (enter) enter(next);
              else window.location.assign("/projects/" + next);
            } else if (dirty) changed();
          }}
        />
      )}
    </>
  );
}

export function ProjectDiscoveryDialog({
  close,
  pendingOnly,
  recognize,
}: {
  recognize?: () => void;
  pendingOnly: boolean;
  close: (dirty: boolean, next?: string) => void;
}) {
  const listing = useRead("reading/project-index/choices", getChoices);
  const portfolio = useRead("project-index/portfolio", getPortfolio);
  const action = useAction();
  const [dirty, markDirty] = useState(false);
  const [rootId, selectRoot] = useState("");
  const [receipt, setReceipt] = useState<{ text: string; project?: string }>();
  const feedback = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (action.error || receipt) feedback.current?.focus();
  }, [action.error, receipt]);

  function exit(next?: string) {
    if (!action.busy) close(dirty, next);
  }
  function reload() {
    action.clear();
    setReceipt(undefined);
    listing.reload();
    portfolio.reload();
  }
  const roots = listing.data?.roots ?? [];
  const root =
    roots.find((r) => r.id === rootId) ??
    roots.find((r) => r.entries.some((e) => e.state === "pending")) ??
    roots[0];
  const remaining = roots.reduce(
    (count, r) => count + r.entries.filter((e) => e.state === "pending").length,
    0,
  );
  const match = listing.data &&
    portfolio.data && {
      projects: new Map(portfolio.data.projects.map((p) => [p.id, p])),
      available: unbound(listing.data, portfolio.data.projects),
    };
  function run(work: () => Promise<Index>, done: (data: Index) => void) {
    setReceipt(undefined);
    void action.submit(work, (next) => {
      listing.reload();
      done(next);
    });
  }
  function choose() {
    run(
      () => chooseDirectory(false),
      (next) => {
        const added = next.roots.find(
          (r) => !roots.some((old) => old.id === r.id),
        );
        if (added) selectRoot(added.id);
        setReceipt({
          text: added
            ? "已授权「" +
              added.name +
              "」。找到 " +
              added.entries.length +
              " 项，可勾选加入候选。"
            : "目录列表已更新。",
        });
      },
    );
  }
  function change(kind: "refresh" | "schedule" | "revoke") {
    run(
      async () => {
        try {
          return await changeDirectory(
            root,
            kind === "schedule"
              ? { action: kind, automatic: !root.automatic }
              : { action: kind },
          );
        } catch (error) {
          // A failed rescan also advances the version and records the issue.
          if (kind === "refresh") listing.reload();
          throw error;
        }
      },
      (next) => {
        const current = next.roots.find((r) => r.id === root.id);
        setReceipt({
          text:
            kind === "revoke"
              ? "已撤销该目录授权，原项目保留。"
              : kind === "schedule"
                ? current?.automatic
                  ? "已开启每 30 分钟检查。"
                  : "已改为手动检查。"
                : current?.issue
                  ? "未能完成检查，保留上次结果。"
                  : "已重新检查目录，" +
                    (current?.entries.filter((e) => e.state === "pending")
                      .length ?? 0) +
                    " 项待核对。",
        });
      },
    );
  }
  function review(row: Candidate, choice: Review) {
    run(
      () => reviewCandidate(root, row.id, choice),
      (next) => {
        if (choice.action === "add" || choice.action === "bind") {
          const updated = next.roots
            .find((r) => r.id === root.id)
            ?.entries.find((e) => e.id === row.id);
          markDirty(true);
          portfolio.reload();
          setReceipt({
            text:
              choice.action === "add"
                ? "已加入候选。可到项目详情确认跟进。"
                : "已关联原项目，原来的跟进和进度保持不变。",
            project: updated?.project_id ?? undefined,
          });
        } else
          setReceipt({
            text:
              choice.action === "ignore"
                ? "已忽略，可在「已忽略」中恢复。"
                : "已放回待核对。",
          });
      },
    );
  }
  function batch(ids: string[]) {
    run(
      () => addCandidates(root, ids),
      () => {
        markDirty(true);
        portfolio.reload();
        setReceipt({
          text: "已加入 " + ids.length + " 个候选。未开启跟进，未写入进度。",
        });
      },
    );
  }
  const locked = action.disabled;
  const grant = (
    <div className={styles.grant}>
      <p>
        选择项目所在的上层文件夹，也可以只选一个项目。系统会请你核对位置后再检查。
      </p>
      <p className="quiet">
        只统计项目、源文件数量和修改时间，不读取代码或文档正文。位置保存在本机，默认只检查一次。
      </p>
      <div className="work-actions">
        <button
          type="button"
          className="work-button"
          disabled={!listing.data || locked || roots.length >= 12}
          onClick={choose}
        >
          选择工作区
        </button>
        {!roots.length && (
          <button
            type="button"
            className="text-link"
            disabled={action.busy}
            onClick={() => exit()}
          >
            暂时跳过
          </button>
        )}
        <button
          type="button"
          className="text-link"
          disabled={action.busy}
          onClick={reload}
        >
          重新读取记录
        </button>
      </div>
      {roots.length >= 12 && (
        <small>已授权 12 个目录。请先撤销不再使用的目录。</small>
      )}
    </div>
  );
  return (
    <Modal
      title={
        roots.length
          ? "核对本机项目"
          : recognize
            ? "发现本机项目"
            : "选择项目工作区"
      }
      variant={"work-dialog " + styles.modal}
      onClose={() => exit()}
    >
      <div className="work-stack">
        {remaining > 0 && (
          <div className={"work-actions " + styles.reminder}>
            <strong>{remaining} 个项目待核对</strong>
            <button
              className="text-link"
              type="button"
              disabled={action.busy}
              onClick={() => exit()}
            >
              稍后处理
            </button>
            <small>稍后可从「发现本机项目」继续。</small>
          </div>
        )}
        {recognize && (
          <div className="work-actions">
            <button
              type="button"
              className="outline-action"
              disabled={action.busy}
              onClick={recognize}
            >
              从应用识别
            </button>
            <small>直接勾选已授权应用中的项目，无需再次选择已知位置。</small>
          </div>
        )}
        {roots.length ? (
          <details className={styles.more}>
            <summary>选择其他工作区</summary>
            {grant}
          </details>
        ) : (
          grant
        )}
        {action.busy && (
          <p className="quiet" role="status">
            正在处理… 如已打开系统选择器，请选定文件夹或取消。
          </p>
        )}
        {(action.error || receipt) && (
          <div
            ref={feedback}
            tabIndex={-1}
            className={"work-note " + (action.error ? "caution" : "")}
            role={action.error ? "alert" : "status"}
          >
            <span>{action.error?.message ?? receipt?.text}</span>
            {action.error ? (
              <button type="button" className="text-link" onClick={reload}>
                重新读取
              </button>
            ) : (
              receipt?.project && (
                <button
                  type="button"
                  className="text-link"
                  onClick={() => exit(receipt.project)}
                >
                  打开项目 ›
                </button>
              )
            )}
          </div>
        )}
        {!match ? (
          <ReadState error={listing.error || portfolio.error} reload={reload} />
        ) : !root ? (
          <p className="quiet">尚未授权目录。选定后会先列出项目供你核对。</p>
        ) : (
          <>
            {roots.length > 1 && (
              <label className="work-field">
                已授权目录
                <select
                  disabled={locked}
                  value={root.id}
                  onChange={(e) => {
                    selectRoot(e.target.value);
                    setReceipt(undefined);
                    action.clear();
                  }}
                >
                  {roots.map((r, i) => (
                    <option key={r.id} value={r.id}>
                      {i + 1} · {r.name}（
                      {r.entries.filter((e) => e.state === "pending").length}{" "}
                      项待核对）
                    </option>
                  ))}
                </select>
              </label>
            )}
            <DirectoryView
              key={root.id + ":" + root.version}
              pendingOnly={
                pendingOnly &&
                root.entries.some((entry) => entry.state === "pending")
              }
              batch={batch}
              root={root}
              change={change}
              review={review}
              enter={exit}
              locked={locked}
              match={match}
            />
          </>
        )}
      </div>
    </Modal>
  );
}

import { useLayoutEffect, useRef, useState } from "react";
import { DirectoryView } from "./project-directory";
import {
  changeDirectory,
  chooseDirectory,
  getIndex,
  reviewCandidate,
  unbound,
  type Candidate,
  type Index,
  type Review,
} from "@/lib/project-index";
import { getPortfolio } from "@/lib/project-reading";
import { Modal } from "./dialog";
import { useAction, useRead, useWorkspace } from "./use-work";
import { ReadState } from "./work";
import styles from "./project-discovery.module.css";

type Enter = (id: string) => void;
export function ProjectDiscovery({
  changed,
  enter,
}: {
  changed: () => void;
  enter?: Enter;
}) {
  const [open, setOpen] = useState(false);
  const { demo } = useWorkspace();
  if (demo) return null;
  const trigger = (
    <button
      type="button"
      className={enter ? "text-link" : "outline-action"}
      aria-haspopup="dialog"
      onClick={() => setOpen(true)}
    >
      发现本机项目
    </button>
  );
  return (
    <>
      {enter ? (
        <div className="reading-caption">
          {trigger} · 从授权文件夹查找项目，核对后再加入候选。
        </div>
      ) : (
        trigger
      )}
      {open && (
        <DiscoveryDialog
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

function DiscoveryDialog({
  close,
}: {
  close: (dirty: boolean, next?: string) => void;
}) {
  const listing = useRead("reading/project-index", getIndex);
  const portfolio = useRead("project-index/portfolio", getPortfolio);
  const action = useAction();
  const [automatic, setAutomatic] = useState(false);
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
  const root = roots.find((r) => r.id === rootId) ?? roots[0];
  const match = listing.data &&
    portfolio.data && {
      projects: new Map(portfolio.data.projects.map((p) => [p.id, p])),
      available: unbound(listing.data, portfolio.data.projects),
    };
  function run(work: () => Promise<Index>, done: (data: Index) => void) {
    setReceipt(undefined);
    void action.submit(work, (next) => {
      listing.install(next);
      done(next);
    });
  }
  function choose() {
    run(
      () => chooseDirectory(automatic),
      (next) => {
        const added = next.roots.find(
          (r) => !roots.some((old) => old.id === r.id),
        );
        if (added) selectRoot(added.id);
        setReceipt({
          text: added
            ? "已授权「" + added.name + "」。请逐项核对。"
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
                  : "已重新检查目录。",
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
  const locked = action.disabled;
  return (
    <Modal
      title="发现本机项目"
      variant={"work-dialog " + styles.modal}
      onClose={() => exit()}
    >
      <div className="work-stack">
        <div className={styles.grant}>
          <p>
            请选择项目文件夹，或存放多个项目的工作区。拾知仅在本机记住授权位置、项目名称和源码统计，不读取代码或文档正文。找到项目后由你决定是否跟进。
          </p>
          <label className="work-check">
            <input
              type="checkbox"
              checked={automatic}
              disabled={locked}
              onChange={(e) => setAutomatic(e.target.checked)}
            />
            <span>
              拾知运行时，每 30 分钟检查新授权的目录
              <small>可随时改为手动检查，或撤销目录授权。</small>
            </span>
          </label>
          <div className="work-actions">
            <button
              type="button"
              className="work-button"
              disabled={!listing.data || locked || roots.length >= 12}
              onClick={choose}
            >
              选择并授权文件夹
            </button>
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
              key={root.id}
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

"use client";

import { libraryReading } from "@/lib/reading-navigation";
import Link from "next/link";
import { useLayoutEffect, useRef, useState } from "react";
import { ReadError } from "@/lib/client";
import type { Change } from "@/lib/operations";
import {
  decideProject,
  earlierTimeline,
  folderLabel,
  folderNotice,
  needsFolder,
  verifyFolder,
  getPortfolio,
  getTimeline,
  renameProject,
  saveIntro,
  scopedFields,
  statusLabels,
  type Choice,
  type Scope,
  type Status,
  type Summary,
  type Timeline,
} from "@/lib/project-reading";
import { fieldNames, stamp } from "@/lib/today";
import { ArrowRight, CaretRight, NotePencil } from "./icons";
import {
  ProjectDecision,
  type Editor,
  type Submission,
} from "./project-decision";
import { ComparisonFields, ProjectHistory } from "./project-detail";
import { Evidence, progressText } from "./project-form";
import { phases } from "./projects";
import { useAction, useRead, useWorkspace } from "./use-work";
import { ActionError, Heading, ReadState, Result, Workspace } from "./work";

type Controls = { disabled: boolean; open: (edit: Editor) => void };

function Review({
  p,
  change,
  returnToList,
  scope,
  disabled,
  open,
}: Controls & {
  p: Summary;
  change: Change;
  scope: Scope;
  returnToList?: () => void;
}) {
  const keys = scopedFields(scope, change);
  if (!keys.length) return null;
  const label = scope === "due" ? "期限" : "进度";
  return (
    <section className="proposal project-review" aria-label={"核对" + label}>
      <h2>核对{label}</h2>
      <div className="work-meta">建议时间 · {stamp(change.effective_at)}</div>
      <ComparisonFields p={p} c={change} keys={keys} explainDeadline />
      <div className="work-actions review-actions">
        <button
          className="text-link"
          disabled={disabled}
          onClick={() => open({ kind: "edit", scope, change })}
        >
          <NotePencil size={17} aria-hidden />
          编辑{label}建议
        </button>
        <button
          className="outline-action"
          disabled={disabled}
          onClick={() => open({ kind: "ignore", scope, change })}
        >
          忽略{label}建议
        </button>
        <button
          className="work-button"
          disabled={disabled}
          onClick={() => open({ kind: "accept", scope, change })}
        >
          采纳{label}
        </button>
      </div>
      <div className="work-line review-help">
        <span>
          {scope === "due"
            ? "只处理截止日，项目进度不变。"
            : "只处理进度，截止日需单独核对。"}
        </span>
        {returnToList ? (
          <button className="text-link" onClick={returnToList}>
            稍后处理
          </button>
        ) : (
          <Link prefetch={false} className="text-link" href="/projects?manage=1">
            稍后处理
          </Link>
        )}
      </div>
    </section>
  );
}

function atProject(id: string) {
  return (
    (location.pathname === "/today" &&
      location.hash === "#reading-projects/" + id) ||
    location.pathname === "/projects/" + id
  );
}

// The timeline arrives after native history restoration. Remember the
// offset on this history entry only, separately from the portfolio position.
function RelatedMaterials({ p }: { p: Summary }) {
  const link = useRef<HTMLAnchorElement>(null);
  useLayoutEffect(() => {
    const node = link.current;
    const top = history.state?.szProjectDetailTop;
    if (!node || !atProject(p.id) || !Number.isFinite(top) || top < 0) return;
    node.focus({ preventScroll: true });
    window.scrollTo({ top, behavior: "instant" });
    const reached = window.scrollY;
    const frame = requestAnimationFrame(() => {
      if (
        !node.isConnected ||
        !atProject(p.id) ||
        history.state?.szProjectDetailTop !== top
      )
        return;
      if (reached === window.scrollY && Math.abs(reached - top) > 1)
        window.scrollTo({ top, behavior: "instant" });
      const state = { ...history.state };
      delete state.szProjectDetailTop;
      history.replaceState(state, "");
    });
    return () => cancelAnimationFrame(frame);
  }, [p.id]);
  return (
    <a
      ref={link}
      className="desk-cta"
      href={"/library?project=" + p.id}
      onClick={(e) => {
        if (
          e.defaultPrevented ||
          e.button !== 0 ||
          e.metaKey ||
          e.ctrlKey ||
          e.shiftKey ||
          e.altKey ||
          !atProject(p.id)
        )
          return;
        history.replaceState(
          { ...history.state, szProjectDetailTop: Math.max(0, window.scrollY) },
          "",
        );
      }}
    >
      查看 {p.linked} 条关联资料 <CaretRight />
    </a>
  );
}

function Settings({
  p,
  disabled,
  open,
  verify,
}: Controls & { p: Summary; verify: () => void }) {
  const { demo } = useWorkspace();
  return (
    <aside className="work-stack" aria-label="相关资料与跟进设置">
      {p.folder_check && (
        <section className="work-panel">
          <h2>{folderLabel(p)}</h2>
          {p.folder_check.state === "verified" ? (
            <p>
              核验于 {stamp(p.folder_check.verified_at)}
              。仅记录当次结果，跟进和本人状态需另行确认。
            </p>
          ) : (
            <p>
              {p.folder_check.state === "legacy"
                ? "保留原跟进、安排和历史。补核后可恢复跟进或记录在做。"
                : "核验后仍是候选，由你决定是否跟进。"}
            </p>
          )}
          {!demo && (
            <>
              <p>{folderNotice}</p>
              <button
                type="button"
                className={needsFolder(p) ? "work-button" : "outline-action"}
                disabled={disabled}
                onClick={verify}
              >
                {needsFolder(p) ? "选择并核验文件夹" : "重新选择并核验"}
              </button>
            </>
          )}
        </section>
      )}
      <section className="work-panel">
        <div className="project-section">
          <h2>本人状态</h2>
          <span className="work-badge">
            {p.recorded_status ? statusLabels[p.recorded_status] : "待本人确认"}
          </span>
        </div>
        {p.following ? (
          <>
            <div
              className="project-state"
              role="group"
              aria-label="记录本人状态"
            >
              {(Object.keys(statusLabels) as Status[]).map((status) => (
                <button
                  key={status}
                  type="button"
                  aria-pressed={p.recorded_status === status}
                  disabled={
                    disabled ||
                    p.recorded_status === status ||
                    (needsFolder(p) && status !== "finished")
                  }
                  onClick={() => open({ kind: "status", status })}
                >
                  {statusLabels[status]}
                </button>
              ))}
            </div>
            <p>
              {p.recorded_status === "finished"
                ? "已结束提醒。核对既有建议不会重开项目。"
                : "暂时完成仍按原安排提醒。标记完成会停止提醒和进度读取。"}
            </p>
          </>
        ) : (
          <p>跟进后可记录本人状态。重新跟进不会自动重开已完成的项目。</p>
        )}
      </section>
      <section className="work-panel">
        <h2>跟进设置</h2>
        <p>
          {p.following
            ? "停止跟进会停用关联的进度来源。资料和历史都保留。"
            : "当前不提醒。选择跟进不会自动授权读取资料。"}
        </p>
        {p.state === "active" && (
          <>
            <Link prefetch={false} className="desk-cta" href="/sources">
              管理进度来源 <CaretRight />
            </Link>
            {!demo && (
              <Link
                prefetch={false}
                className="desk-cta"
                href={"/sources?action=source&project=" + p.id}
              >
                为此项目选择进度文件 <CaretRight size={16} />
              </Link>
            )}
          </>
        )}
        <div className="work-actions">
          <button
            className={p.following ? "outline-action" : "work-button"}
            disabled={disabled || (!p.following && needsFolder(p))}
            onClick={() => open({ kind: "follow", following: !p.following })}
          >
            {p.following
              ? "停止跟进"
              : p.state === "candidate"
                ? "选择跟进"
                : "恢复跟进"}
          </button>
          <button
            className="text-link"
            disabled={disabled}
            onClick={() => open({ kind: "name" })}
          >
            修改项目名称
          </button>
        </div>
      </section>
      <section className="work-panel">
        <h2>相关资料</h2>
        {p.linked ? (
          <RelatedMaterials p={p} />
        ) : (
          <>
            <p>
              {p.state === "candidate"
                ? "选择跟进后，可以从知识库关联资料。"
                : "暂无关联资料。打开一条知识库记录，即可关联项目。"}
            </p>
            <Link prefetch={false} className="desk-cta" href={libraryReading}>
              打开知识库 <CaretRight />
            </Link>
          </>
        )}
      </section>
    </aside>
  );
}

function NextReview({
  id,
  nextProject,
}: {
  id: string;
  nextProject?: (id: string) => void;
}) {
  const { data, error, reload } = useRead("portfolio:" + id, getPortfolio);
  if (!data) return <ReadState error={error} reload={reload} />;
  const next = data.projects.find((p) => p.following && p.pending);
  return (
    <div className="review-next">
      <p>{next ? "还有建议待核对。" : "已跟进项目的建议已全部核对。"}</p>
      {next && nextProject ? (
        <button className="work-button" onClick={() => nextProject(next.id)}>
          继续核对「{next.name}」<ArrowRight size={16} />
        </button>
      ) : (
        <Link
          prefetch={false}
          className="work-button"
          href={next ? "/projects/" + next.id : "/today"}
        >
          {next ? "继续核对「" + next.name + "」" : "回到今日"}{" "}
          <ArrowRight size={16} />
        </Link>
      )}
    </div>
  );
}

function resultFor(choice: Choice, p: Summary) {
  if (choice.action === "status")
    return "本人状态已记录为「" + statusLabels[choice.status] + "」。";
  if (choice.action === "follow")
    return !p.following
      ? "已停止跟进，关联进度来源已停用。"
      : p.recorded_status === "finished"
        ? "已恢复跟进，完成状态保留，不再提醒。"
        : "已加入今日，进度来源需单独开启。";
  const field = choice.scope === "progress" ? "进度" : "期限";
  const prefix =
    choice.action === "ignore"
      ? "已忽略这条" + field + "建议"
      : choice.action === "record"
        ? "已保存" + field
        : "已采纳" + field;
  return (
    prefix +
    (p.state === "completed"
      ? "，项目仍为完成。"
      : choice.scope === "progress"
        ? "，截止日不变。"
        : "，项目进度不变。")
  );
}

export function ReadingDetails({
  id,
  returnToList,
  nextProject,
}: {
  id: string;
  returnToList?: () => void;
  nextProject?: (id: string) => void;
}) {
  const {
    data: page,
    error,
    install,
    reload,
  } = useRead(id, (signal) => getTimeline(id, signal));
  const [edit, setEdit] = useState<Editor>();
  const [message, setMessage] = useState("");
  const [reviewed, mark] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const op = useAction();
  if (!page)
    return (
      <ReadState
        error={error}
        back={returnToList ? undefined : "projects"}
        reload={reload}
      />
    );

  const p = page.project;
  const fault =
    op.error?.status === 409 ? new ReadError("stale_version", 409) : op.error;
  const blocked = op.blocked || fault?.status === 409;
  const disabled = blocked || op.busy;
  function open(next: Editor) {
    if (disabled) return;
    op.clear();
    setLoadingHistory(false);
    setMessage("");
    setEdit(next);
  }
  function recheck() {
    op.clear();
    setLoadingHistory(false);
    setEdit(undefined);
    mark(false);
    setMessage("");
    reload();
  }
  function submit(current: Timeline, choice: Submission) {
    if (disabled) return;
    void op.submit(
      async () => {
        if (choice.action === "intro" || choice.action === "name") {
          if (choice.action === "intro") await saveIntro(p, choice.value);
          else await renameProject(p, choice.value);
          // A summary or legacy name response does not include fresh scope
          // versions. Re-read before the user can submit another decision.
          return null;
        }
        return decideProject(current, choice);
      },
      (next) => {
        setEdit(undefined);
        mark(
          !!p.pending &&
            !!next &&
            !next.project.pending &&
            next.project.following,
        );
        if (choice.action === "intro" || choice.action === "name") {
          setMessage(
            choice.action === "intro" ? "已保存项目简介。" : "已保存项目名称。",
          );
          reload();
        } else if (next) {
          install(next);
          setMessage(resultFor(choice, next.project));
        }
        window.scrollTo(0, 0);
      },
    );
  }
  function verify() {
    if (disabled) return;
    setMessage("");
    setLoadingHistory(false);
    void op.submit(
      () => verifyFolder(p),
      (next) => {
        install(next);
        setMessage("已核验文件夹，跟进和本人状态保持不变。");
      },
    );
  }
  const controls = { disabled, open };
  const pending = page.changes;
  const hasDifferentValues = (
    ["stage", "next_step", "risk", "due"] as const
  ).some(
    (key) =>
      new Set(
        pending
          .filter((c) => Object.hasOwn(c.fields, key))
          .map((c) => c.fields[key]),
      ).size > 1,
  );
  return (
    <>
      <Heading
        title={p.name}
        overline={
          <>
            <span className="work-badge">{phases[p.state]}</span>
            {!!pending.length && (
              <span className="work-badge warm">
                {pending.length} 条建议待核对
              </span>
            )}
            <span>更新于 {stamp(p.updated_at)}</span>
          </>
        }
        subtitle={p.intro || "暂无项目简介。"}
      >
        <button
          className="outline-action"
          disabled={disabled}
          onClick={() => open({ kind: "intro" })}
        >
          <NotePencil size={17} aria-hidden /> 编辑简介
        </button>
      </Heading>
      <Result>{message}</Result>
      {!edit && !loadingHistory && (
        <ActionError error={fault} recheck={recheck} />
      )}
      {reviewed && <NextReview id={id} nextProject={nextProject} />}
      <div className="work-cols">
        <div className="work-stack roomy">
          <section className="progress-summary" aria-label="项目安排">
            <div className="project-section">
              <h2>
                {p.state === "candidate"
                  ? "候选进度"
                  : p.recorded_status === "finished"
                    ? "原定安排"
                    : "当前安排"}
              </h2>
              {p.following && (
                <div className="work-actions">
                  <button
                    className="text-link"
                    disabled={disabled}
                    onClick={() => open({ kind: "record", scope: "progress" })}
                  >
                    记录进度
                  </button>
                  <button
                    className="outline-action"
                    disabled={disabled}
                    onClick={() => open({ kind: "record", scope: "due" })}
                  >
                    修改期限
                  </button>
                </div>
              )}
            </div>
            <dl>
              {(["stage", "next_step", "due", "risk"] as const).map((key) => (
                <div key={key}>
                  <dt>{fieldNames[key]}</dt>
                  <dd>
                    {key === "due" && !p.due
                      ? "期限待定"
                      : progressText(key, p[key])}
                    {returnToList ? (
                      <details className="reading-project-proof">
                        <summary>
                          {p.provenance[key]?.length ? "查看依据" : "暂无依据"}
                        </summary>
                        <Evidence items={p.provenance[key]} />
                      </details>
                    ) : (
                      <Evidence items={p.provenance[key]} />
                    )}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
          {!!pending.length &&
            (!p.following ? (
              <p className="work-aside">
                恢复跟进后，可以继续核对待处理的建议。
              </p>
            ) : (
              <>
                {hasDifferentValues && (
                  <p className="work-aside">
                    不同来源的建议有出入。请对照每条建议的依据，分别核对进度和期限。
                  </p>
                )}
                {(["progress", "due"] as const).map((scope) =>
                  pending.map((c) => (
                    <Review
                      key={scope + c.id}
                      p={p}
                      change={c}
                      returnToList={returnToList}
                      scope={scope}
                      {...controls}
                    />
                  )),
                )}
              </>
            ))}
          <div className="project-log">
            <ProjectHistory
              events={page.events}
              title={returnToList ? "开发历程" : "项目时间线"}
              expanded={!!returnToList}
            />
            {!edit && loadingHistory && fault && (
              <div className="project-history-error">
                <ActionError error={fault} recheck={recheck} />
              </div>
            )}
            {page.next_before && (
              <button
                className="outline-action"
                disabled={disabled}
                onClick={() => {
                  setMessage("");
                  setLoadingHistory(true);
                  void op.submit(
                    () => earlierTimeline(page),
                    (older) => {
                      install(older);
                      setLoadingHistory(false);
                    },
                  );
                }}
              >
                {op.busy && !edit ? "正在读取…" : "查看更早记录"}
              </button>
            )}
          </div>
        </div>
        <Settings p={p} {...controls} verify={verify} />
      </div>
      {edit && (
        <ProjectDecision
          project={p}
          edit={edit}
          busy={op.busy}
          blocked={blocked}
          error={fault}
          close={() => {
            if (!blocked) op.clear();
            setEdit(undefined);
          }}
          reload={recheck}
          submit={(choice) => submit(page, choice)}
        />
      )}
    </>
  );
}

// The legacy editor is available to previous consumers only. This route never
// turns a failed timeline read into a whole-change write.
export function ReadingProjectPage({ id }: { id: string }) {
  return (
    <Workspace section="projects" child="项目详情">
      <ReadingDetails key={id} id={id} />
    </Workspace>
  );
}

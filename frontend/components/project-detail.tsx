"use client";

import { libraryReading } from "@/lib/reading-navigation";
import Link from "next/link";
import { useState } from "react";
import {
  type Change,
  type ProjectDetail,
  type Project,
  type Progress,
  byId,
  projectDetail,
  read,
  projects,
} from "@/lib/operations";
import { fieldNames, stamp } from "@/lib/today";
import {
  ArrowRight,
  CalendarDots,
  CaretRight,
  ClockCounterClockwise,
  NotePencil,
  SealCheck,
  ShieldCheck,
} from "./icons";
import {
  ActionError,
  Confirm,
  Heading,
  ReadState,
  Result,
  Workspace,
} from "./work";
import { useAction, useRead, useWorkspace } from "./use-work";
import {
  Evidence,
  fields,
  progressText,
  ProjectForm,
  projectPatch,
  reviewChange,
} from "./project-form";
import { phases } from "./projects";

const actions: Record<string, string> = {
  candidate: "加入候选",
  folder_verified: "核验项目文件夹",
  follow: "开始跟进",
  active: "开始跟进",
  paused: "暂停跟进",
  completed: "标记完成",
  edit: "编辑项目",
  accepted: "采纳建议",
  ignored: "保留原安排",
  edited: "编辑后采纳",
  unfollow: "停止跟进",
  corroborated: "补充进度依据",
  status_working: "本人记录为在做",
  status_settled: "本人记录为暂时完成",
  status_finished: "本人记录为完成",
  progress_recorded: "本人更新进度",
  progress_accepted: "采纳进度",
  progress_edited: "修改后采纳进度",
  progress_ignored: "忽略进度建议",
  due_recorded: "本人更新期限",
  due_accepted: "采纳期限",
  due_edited: "修改后采纳期限",
  due_ignored: "忽略期限建议",
};
const transitions = {
  active: "恢复跟进",
  paused: "暂停跟进",
  completed: "标记完成",
};
type Move = keyof typeof transitions;

export function ProjectHistory({
  events,
  title = "变更历史",
  expanded = false,
}: {
  events: ProjectDetail["events"];
  title?: string;
  expanded?: boolean;
}) {
  return (
    <section className="work-history">
      <h2>
        <ClockCounterClockwise size={20} aria-hidden />
        {title}
      </h2>
      {!events.length && <p className="quiet">暂无历史记录。</p>}
      {events.map((event) => {
        const { current, previous } = event;
        return (
          <details key={event.id} open={expanded || undefined}>
            <summary>
              <span>
                {Object.hasOwn(actions, event.action)
                  ? actions[event.action]
                  : "项目记录"}
              </span>
              <span>{stamp(event.created_at)}</span>
              <CaretRight size={15} aria-hidden />
            </summary>
            <div>
              {previous?.name !== current.name && (
                <p>
                  名称 · {previous && previous.name + " → "}
                  {current.name}
                </p>
              )}
              {previous?.state !== current.state && (
                <p>
                  跟进状态 · {previous && phases[previous.state] + " → "}
                  {phases[current.state]}
                </p>
              )}
              {fields
                .filter((k) =>
                  previous ? previous[k] !== current[k] : current[k],
                )
                .map((key) => (
                  <p key={key}>
                    {fieldNames[key]} ·{" "}
                    {previous && progressText(key, previous[key]) + " → "}
                    {progressText(key, current[key])}
                  </p>
                ))}
              {["ignored", "progress_ignored", "due_ignored"].includes(
                event.action,
              ) && <p>原安排不变。</p>}
              <Evidence items={event.evidence} />
            </div>
          </details>
        );
      })}
    </section>
  );
}

export function ComparisonFields({
  p,
  c,
  keys,
  explainDeadline = false,
}: {
  p: Project;
  c: Change;
  keys: (keyof Progress)[];
  explainDeadline?: boolean;
}) {
  return (
    <>
      {keys.map((key) => (
        <div className="comparison" key={key}>
          <div>
            <h3>
              <SealCheck size={18} weight="fill" />
              已确认的{fieldNames[key]}
            </h3>
            <strong>
              {explainDeadline && key === "due" && p.due === null
                ? "期限待定"
                : progressText(key, p[key])}
            </strong>
            <Evidence items={p.provenance[key]} />
          </div>
          <ArrowRight size={20} aria-hidden />
          <div className="proposed">
            <h3>
              <CalendarDots size={18} />
              建议的{fieldNames[key]}
            </h3>
            <strong>
              {explainDeadline && key === "due" && c.fields.due === null
                ? "改为待定"
                : progressText(key, c.fields[key])}
            </strong>
            <Evidence items={c.evidence} />
          </div>
        </div>
      ))}
    </>
  );
}

function Comparison({
  p,
  c,
  disabled,
  edit,
  apply,
}: {
  p: ProjectDetail;
  c: Change;
  disabled: boolean;
  edit: () => void;
  apply: (a: "accept" | "ignore") => void;
}) {
  const keys = fields.filter((k) => Object.hasOwn(c.fields, k));
  const dateOnly = keys.length === 1 && keys[0] === "due";
  return (
    <section className="proposal">
      <h2>{dateOnly ? "是否调整截止日？" : "是否采纳这份进度？"}</h2>
      <div className="work-meta">建议时间 · {stamp(c.effective_at)}</div>
      <ComparisonFields p={p} c={c} keys={keys} />
      <div className="work-actions review-actions">
        <button className="text-link" disabled={disabled} onClick={edit}>
          <NotePencil size={18} />
          编辑后采纳
        </button>
        <button
          className="outline-action"
          disabled={disabled}
          onClick={() => apply("ignore")}
        >
          {dateOnly ? "保留原日期" : "保留原安排"}
        </button>
        <button
          className="work-button"
          disabled={disabled}
          onClick={() => apply("accept")}
        >
          {dateOnly ? "确认改期" : "采纳建议"}
        </button>
      </div>
      <div className="work-line review-help">
        <ShieldCheck size={17} aria-hidden />
        <span>只更新拾知。保留原安排会关闭这条建议。</span>
        <Link prefetch={false} className="text-link" href="/projects?manage=1">
          稍后处理
        </Link>
      </div>
    </section>
  );
}

function ContinueReview({ id }: { id: string }) {
  const { data, error, reload } = useRead("review:" + id, (s) =>
    read("projects", projects, s),
  );
  if (!data) return <ReadState error={error} reload={reload} />;
  const queue = data.projects.filter(
    (p) => p.state === "active" && p.pending > 0,
  );
  const first = queue[0];
  return (
    <div className="review-next">
      <p role="status">
        {queue.length
          ? "还有 " + queue.length + " 个项目待核对"
          : "跟进中的新进度已全部核对。"}
      </p>
      {first ? (
        <Link
          prefetch={false}
          className="work-button"
          href={"/projects/" + first.id}
        >
          继续核对「{first.name}」<ArrowRight size={16} />
        </Link>
      ) : (
        <Link prefetch={false} className="work-button" href="/today">
          回到今日 <ArrowRight size={16} />
        </Link>
      )}
    </div>
  );
}
function Details({ id }: { id: string }) {
  const {
    data: p,
    error,
    install,
    reload,
  } = useRead(id, (s) => byId("projects", id, projectDetail, s));
  const { demo } = useWorkspace();
  const [reviewed, mark] = useState(false);
  const [edit, setEdit] = useState<Change | "edit">();
  const [move, setMove] = useState<Move>();
  const [message, setMessage] = useState("");
  const op = useAction();
  if (!p) return <ReadState error={error} back="projects" reload={reload} />;
  const active = p.state === "active",
    candidate = p.state === "candidate";
  function finish(next: ProjectDetail, text: string) {
    mark(!!p?.pending && !next.pending && next.state === "active");
    setMove(undefined);
    setEdit(undefined);
    setMessage(text);
    install(next);
    op.clear();
    window.scrollTo(0, 0);
  }
  const label = (state: Move) => (candidate ? "选择跟进" : transitions[state]);
  function transition(state: Move) {
    op.clear();
    setMove(state);
  }
  const changes = p.changes.filter((c) => c.state === "pending");
  return (
    <>
      <Heading
        title={p.name}
        overline={
          <>
            <span className="work-badge">{phases[p.state]}</span>
            {!!changes.length && (
              <span className="work-badge warm">{changes.length} 项待核对</span>
            )}
            <span>更新于 {stamp(p.updated_at)}</span>
          </>
        }
        subtitle={
          active && changes.length
            ? "确认之前，今日仍按已确认的进度提醒。"
            : undefined
        }
      >
        <button
          className="outline-action"
          disabled={op.disabled}
          onClick={() => setEdit("edit")}
        >
          <NotePencil size={17} />
          编辑项目
        </button>
        {!active && (
          <button
            className="work-button"
            disabled={op.disabled}
            onClick={() => transition("active")}
          >
            {label("active")}
          </button>
        )}
      </Heading>
      <Result>{message}</Result>
      {reviewed && active && <ContinueReview id={id} />}
      {!move && <ActionError error={op.error} />}
      <div className="work-cols">
        <div className="work-stack roomy">
          {active
            ? changes.map((c) => (
                <Comparison
                  p={p}
                  c={c}
                  key={c.id}
                  disabled={op.disabled}
                  edit={() => setEdit(c)}
                  apply={(action) => {
                    setMessage("");
                    void op.submit(
                      () => reviewChange(p, c, action),
                      (next) =>
                        finish(
                          next,
                          action === "accept"
                            ? "已采纳新进度，今日将按新安排提醒。"
                            : "已保留原安排，核对记录已保存。",
                        ),
                    );
                  }}
                />
              ))
            : !!changes.length && (
                <div className="work-aside">
                  恢复跟进后，可以继续核对待处理的进度。
                </div>
              )}
          <section className="progress-summary">
            <h2>{candidate ? "候选进度" : "当前安排"}</h2>
            <dl>
              {(["next_step", "stage", "due", "risk"] as const).map((key) => (
                <div key={key}>
                  <dt>{fieldNames[key]}</dt>
                  <dd>
                    {progressText(key, p[key])}
                    <Evidence items={p.provenance[key]} />
                  </dd>
                </div>
              ))}
            </dl>
          </section>
          <ProjectHistory events={p.events} />
        </div>
        <aside className="work-stack" aria-label="相关资料与跟进设置">
          <section className="work-panel">
            <h2>相关资料</h2>
            {p.linked ? (
              <a className="desk-cta" href={"/library?project=" + id}>
                查看 {p.linked} 条关联资料 <CaretRight />
              </a>
            ) : (
              <p>
                暂无关联资料。
                {candidate
                  ? "选择跟进后，就可以从知识库关联资料。"
                  : "打开一条知识库记录，即可关联项目。"}
              </p>
            )}
            {!p.linked && !candidate && (
              <Link prefetch={false} className="desk-cta" href={libraryReading}>
                打开知识库 <CaretRight />
              </Link>
            )}
          </section>
          <section className="work-panel">
            <h2>跟进设置</h2>
            <p>
              {active
                ? "新资料中的进度会先交给你核对，不会自动改期。"
                : candidate
                  ? "选择跟进后，项目才会出现在今日。"
                  : "当前不再提醒。恢复跟进后，原来的进度来源仍需手动开启。"}
            </p>
            {active && (
              <Link prefetch={false} className="desk-cta" href="/sources">
                管理进度来源 <CaretRight />
              </Link>
            )}
            {active && !demo && (
              <Link
                prefetch={false}
                href={"/sources?action=source&project=" + p.id}
                className="desk-cta"
              >
                为此项目选择进度文件 <CaretRight size={16} />
              </Link>
            )}
            {!candidate && p.state !== "completed" && (
              <div className="work-actions">
                {active && (
                  <button
                    className="outline-action"
                    disabled={op.disabled}
                    onClick={() => transition("paused")}
                  >
                    暂停跟进
                  </button>
                )}
                <button
                  className="outline-action"
                  disabled={op.disabled}
                  onClick={() => transition("completed")}
                >
                  标记完成
                </button>
              </div>
            )}
          </section>
        </aside>
      </div>
      {edit && (
        <ProjectForm
          project={p}
          change={edit === "edit" ? undefined : edit}
          close={() => setEdit(undefined)}
          save={(next) =>
            finish(
              next,
              edit === "edit"
                ? "已保存项目修改。"
                : "已按修改后的内容更新项目。",
            )
          }
        />
      )}
      {move && (
        <Confirm
          title={label(move)}
          close={() => setMove(undefined)}
          action={"确认" + label(move)}
          {...op}
          submit={() =>
            void op.submit(
              () => projectPatch(p, { state: move }),
              (next) =>
                finish(
                  next,
                  move === "active"
                    ? "项目已加入今日，进度来源需单独开启。"
                    : "提醒和该项目的进度读取已暂停，历史保留。",
                ),
            )
          }
        >
          <strong>{p.name}</strong>
          <p>
            {move === "active"
              ? "将加入今日提醒。只跟进此项目，进度文件需另行授权。"
              : "项目将退出今日提醒，同时暂停这个项目的进度来源。资料与历史保留，日后可以恢复跟进。"}
          </p>
        </Confirm>
      )}
    </>
  );
}
export function ProjectPage({ id }: { id: string }) {
  return (
    <Workspace section="projects" child="项目详情">
      <Details id={id} />
    </Workspace>
  );
}

"use client";

import { useState } from "react";
import { labels, stamp } from "@/lib/calendar";
import { clearFilters, getPage, pageSize, query } from "@/lib/library";
import { getPortfolio, getTimeline } from "@/lib/project-reading";
import { ReadError } from "@/lib/client";
import {
  previewCard,
  confirmCard,
  progressCard,
  logDay,
  type Shared,
  type Source,
  type ProgressCard,
  type Preview,
  type DeviceScope,
} from "@/lib/device-scope";
import { CaretRight, ShieldCheck } from "./icons";
import { Modal } from "./dialog";
import { ActionError, ReadState } from "./work";
import { useAction, useRead } from "./use-work";
import { SharedContent } from "./device-card";

export type ShareMode = "research" | "projects" | "progress";
const names = {
  research: "研究摘要",
  projects: "项目摘要",
  progress: "项目进度",
};

type Pick = {
  id: string;
  version: number;
  intro_version?: number;
  name?: string;
};

function ResearchPicker({ choose }: { choose: (s: Pick) => void }) {
  const [text, setText] = useState("");
  const [{ term, offset }, setPage] = useState({ term: "", offset: 0 });
  const path = query({ ...clearFilters, q: term }, offset);
  const { data, error, reload } = useRead(path, (s) =>
    getPage(path, offset, s),
  );
  const items = data?.items.filter((item) => !item.missing);
  return (
    <div className="work-stack">
      <form
        className="device-search"
        onSubmit={(e) => {
          e.preventDefault();
          setPage({ term: text.trim(), offset: 0 });
        }}
      >
        <input
          className="work-input"
          type="search"
          aria-label="查找研究资料"
          maxLength={140}
          placeholder="搜索本机资料"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button className="outline-action">查找</button>
      </form>
      {!data ? (
        <ReadState error={error} reload={reload} />
      ) : (
        <>
          {items?.length ? (
            <div className="device-picks">
              {items.map((item) => (
                <button
                  key={item.id}
                  onClick={() =>
                    choose({
                      id: item.id,
                      version: item.version,
                      name: item.title,
                    })
                  }
                >
                  <span>
                    {item.title}
                    <small>
                      {labels[item.category]} · {stamp(item.updated_at)} 更新
                    </small>
                  </span>
                  <CaretRight aria-hidden size={18} />
                </button>
              ))}
            </div>
          ) : (
            <p className="empty-box">
              本页没有可选资料。缺少可靠回答的条目已隐藏。
            </p>
          )}
          <div className="work-actions device-page">
            <button
              className="outline-action"
              disabled={!offset}
              onClick={() => setPage({ term, offset: offset - pageSize })}
            >
              上一页
            </button>
            <span className="work-meta" role="status">
              第 {1 + offset / pageSize} 页
            </span>
            <button
              className="outline-action"
              disabled={offset + pageSize >= data.total}
              onClick={() => setPage({ term, offset: offset + pageSize })}
            >
              下一页
            </button>
          </div>
        </>
      )}
    </div>
  );
}

function ProjectPicker({ choose }: { choose: (s: Pick) => void }) {
  const { data, error, reload } = useRead("portfolio", getPortfolio);
  const [filter, setFilter] = useState("");
  if (!data) return <ReadState error={error} reload={reload} />;
  const projects = data.projects.filter(
    (p) =>
      p.state === "active" &&
      p.name.toLowerCase().includes(filter.trim().toLowerCase()),
  );
  return (
    <>
      <input
        className="work-input"
        type="search"
        aria-label="查找在研项目"
        value={filter}
        placeholder="搜索在研项目"
        onChange={(e) => setFilter(e.target.value)}
      />
      {projects.length ? (
        <div className="device-picks">
          {projects.map((p) => (
            <button
              key={p.id}
              onClick={() =>
                choose({
                  id: p.id,
                  version: p.version,
                  intro_version: p.intro_version,
                  name: p.name,
                })
              }
            >
              <span>
                {p.name}
                <small>{p.stage || "进行中"}</small>
              </span>
              <CaretRight aria-hidden size={18} />
            </button>
          ))}
        </div>
      ) : (
        <p className="empty-box">
          没有匹配的在研项目。仅可选择正在跟进的项目。
        </p>
      )}
    </>
  );
}

async function bindProject(pick: Pick, signal: AbortSignal): Promise<Source> {
  const { project, scope_versions } = await getTimeline(pick.id, signal);
  if (
    project.state !== "active" ||
    project.version !== pick.version ||
    (pick.intro_version !== undefined &&
      project.intro_version !== pick.intro_version)
  )
    throw new ReadError("stale");
  return {
    kind: "projects",
    id: project.id,
    version: project.version,
    intro_version: project.intro_version,
    scope_versions,
  };
}

function clean(card: ProgressCard): ProgressCard {
  return {
    ...card,
    alias: card.alias.trim(),
    stage: card.stage.trim(),
    latest: card.latest.trim(),
    next: card.next.trim(),
    history: card.history.map(([day, line]) => [day.trim(), line.trim()]),
  };
}

function ProgressFields({
  card,
  update,
}: {
  card: ProgressCard;
  update: (p: ProgressCard) => void;
}) {
  const change = (patch: Partial<ProgressCard>) =>
    update({ ...card, ...patch });
  function editLog(i: number, field: 0 | 1, value: string) {
    const history = card.history.map((entry, index) => {
      if (index !== i) return entry;
      const next: [string, string] = [...entry];
      next[field] = value;
      return next;
    });
    change({ history });
  }
  return (
    <>
      <div className="device-fields">
        <label className="work-field">
          项目别名
          <input
            required
            value={card.alias}
            maxLength={32}
            placeholder="另取一个不含原名的称呼"
            onChange={(e) => change({ alias: e.target.value })}
          />
        </label>
        <label className="work-field">
          当前阶段（可选）
          <input
            value={card.stage}
            maxLength={24}
            onChange={(e) => change({ stage: e.target.value })}
          />
        </label>
      </div>
      <label className="work-field">
        近期进度
        <textarea
          required
          rows={3}
          maxLength={140}
          placeholder="用自己的话写已完成的事，最多 140 字"
          value={card.latest}
          onChange={(e) => change({ latest: e.target.value })}
        />
      </label>
      <label className="work-field">
        下一步（可选）
        <input
          value={card.next}
          maxLength={120}
          placeholder="还有什么要核对？"
          onChange={(e) => change({ next: e.target.value })}
        />
      </label>
      <div className="device-fields">
        <label className="work-field">
          更新时间（可选）
          <input
            type="datetime-local"
            value={card.updated}
            onChange={(e) => change({ updated: e.target.value })}
          />
        </label>
        <label className="work-field">
          截止日（可选）
          <input
            type="date"
            value={card.due}
            onChange={(e) => change({ due: e.target.value })}
          />
        </label>
      </div>
      {(card.updated || card.due) && (
        <div className="work-actions device-clear">
          {card.updated && (
            <button
              type="button"
              className="text-link"
              onClick={() => change({ updated: "" })}
            >
              清空更新时间
            </button>
          )}
          {card.due && (
            <button
              type="button"
              className="text-link"
              onClick={() => change({ due: "" })}
            >
              清空截止日
            </button>
          )}
        </div>
      )}
      <p className="device-hint">
        日期留空就不分享，不会从原项目补齐。填写截止日后，预览时还需单独确认。
      </p>
      <div className="device-split">
        <span>项目历程（可选，最多 5 条）</span>
        <button
          type="button"
          className="text-link"
          disabled={card.history.length >= 5}
          onClick={() => change({ history: [...card.history, ["", ""]] })}
        >
          添加历程
        </button>
      </div>
      {card.history.map(([day, line], i) => (
        <div className="device-log" key={i}>
          <label className="work-field">
            日期 {i + 1}
            <input
              required
              value={day}
              maxLength={14}
              placeholder="12 月 26 日"
              onChange={(e) => editLog(i, 0, e.target.value)}
            />
          </label>
          <label className="work-field">
            历程 {i + 1}
            <input
              required
              maxLength={64}
              value={line}
              onChange={(e) => editLog(i, 1, e.target.value)}
            />
          </label>
          <button
            type="button"
            className="text-link"
            aria-label={"移除历程 " + (i + 1)}
            onClick={() =>
              change({ history: card.history.filter((_, j) => i !== j) })
            }
          >
            移除
          </button>
        </div>
      ))}
      {card.history.length > 0 && (
        <small className="device-hint">
          日期可写 12 月 26 日或 2026-12-26。
        </small>
      )}
    </>
  );
}

type EditorProps = {
  label: string;
  scope: DeviceScope;
  mode: ShareMode;
  existing?: Shared;
  back: () => void;
  close: () => void;
  refresh: () => void;
  saved: (msg: string) => void;
};

function Compose({
  source,
  name,
  mode,
  existing,
  scope,
  label,
  close,
  back,
  refresh,
  saved,
}: EditorProps & { source: Source; name?: string }) {
  const action = useAction();
  const [text, setText] = useState(
    existing && "summary" in existing ? existing.summary : "",
  );
  const [card, setCard] = useState<ProgressCard>(
    existing && "progress" in existing
      ? existing.progress
      : {
          alias: "",
          stage: "",
          latest: "",
          next: "",
          due: "",
          updated: "",
          history: [],
        },
  );
  const [review, setReview] = useState<Preview>();
  const [allowDue, setDue] = useState(false);
  const due = review?.kind === "progress" ? review.proof.progress.due : "";
  const problem = action.error?.status === 422;
  const draft = mode === "progress" ? clean(card) : text.trim();
  const valid =
    typeof draft === "string" ? !!draft : progressCard.safeParse(draft).success;
  return (
    <Modal
      key={review ? "preview" : "edit"}
      title={review ? "核对手机可见内容" : "填写" + names[mode]}
      variant="work-dialog device-modal"
      onClose={() => {
        if (!action.busy) close();
      }}
    >
      <div className="device-stack">
        {action.blocked ? (
          <div role="alert" className="device-warning">
            <strong>请重新核对授权和资料</strong>
            <p>
              {action.error &&
              (action.error.status === 0 || action.error.status >= 500)
                ? review
                  ? "暂时无法核实是否已分享。请重新读取手机可见内容，避免重复提交。"
                  : "暂时无法核实预览结果。请检查本机服务，再重新读取。"
                : "资料、项目简介或授权可能已更新。请重新读取，核对最新内容后再操作。"}
            </p>
            {action.error?.status === 409 && !review && (
              <p>
                也请检查是否使用了重复的别名，或已达到每台手机 20 条的上限。
              </p>
            )}
            <button className="outline-action" onClick={refresh}>
              重新读取
            </button>
          </div>
        ) : review ? (
          <>
            <div className="device-kicker">
              <ShieldCheck size={20} aria-hidden />「{label}」将看到以下内容
            </div>
            <div className="device-preview" data-private="true">
              <SharedContent
                value={
                  review.kind === "progress"
                    ? review.proof.progress
                    : review.proof
                }
              />
            </div>
            {review.proof.replaces && (
              <p className="device-warning">
                确认后会替换这台手机上同一
                {source.kind === "projects"
                  ? "项目的摘要或进度"
                  : "资料的研究摘要"}
                ，未填写的字段也会一并撤下。
              </p>
            )}
            {!!due && (
              <label className="work-check">
                <input
                  type="checkbox"
                  checked={allowDue}
                  disabled={action.busy}
                  onChange={(e) => setDue(e.target.checked)}
                />
                同意这台手机查看截止日 {due}
              </label>
            )}
            <p className="device-hint">
              请核对姓名、原名、联系方式和内部信息是否已去除。确认后，手机下次读取时可在
              {review.kind === "progress" ? "「项目进度」" : "「今日阅读」"}
              里查看。
            </p>
            <ActionError error={action.error} recheck={refresh} />
            <div className="work-actions end">
              <button
                className="outline-action"
                disabled={action.busy}
                onClick={() => {
                  setReview(undefined);
                  setDue(false);
                  action.clear();
                }}
              >
                返回修改
              </button>
              <button
                className="work-button"
                disabled={action.disabled || (!!due && !allowDue)}
                onClick={() =>
                  action.submit(
                    () => confirmCard(scope, review, allowDue),
                    () => saved(names[mode] + "已分享给「" + label + "」。"),
                  )
                }
              >
                {action.busy ? "正在确认…" : "确认分享"}
              </button>
            </div>
          </>
        ) : (
          <form
            className="device-stack"
            autoComplete="off"
            data-private="true"
            onSubmit={(e) => {
              e.preventDefault();
              if (valid)
                void action.submit(
                  () => previewCard(scope, source, draft),
                  setReview,
                );
            }}
          >
            {name && <p className="device-local">仅电脑可见 · {name}</p>}
            <p className="device-hint">
              请手动改写，去掉原名、原文、地址及账号。预览不会向「{label}
              」分享内容。
            </p>
            <fieldset className="device-stack" disabled={action.busy}>
              {mode === "progress" ? (
                <ProgressFields
                  card={card}
                  update={(v) => {
                    setCard(v);
                    action.clear();
                  }}
                />
              ) : (
                <label className="work-field">
                  脱敏摘要
                  <textarea
                    rows={4}
                    required
                    maxLength={140}
                    value={text}
                    placeholder="只写愿意在手机上看到的内容"
                    onChange={(e) => {
                      setText(e.target.value);
                      action.clear();
                    }}
                  />
                  <small>{[...text].length} / 140 字</small>
                </label>
              )}
            </fieldset>
            {mode === "progress" &&
              card.history.some(
                ([when]) =>
                  when.trim() && !logDay.safeParse(when.trim()).success,
              ) && (
                <p className="device-warning" role="status">
                  请检查历程中的日期，填写有效的月日或年月日。
                </p>
              )}
            {problem ? (
              <p className="device-warning" role="alert">
                暂时无法预览。请改写原句，去掉原名、链接和个人信息，并检查日期是否有效。
              </p>
            ) : (
              <ActionError error={action.error} recheck={refresh} />
            )}
            <div className="work-actions end">
              <button
                type="button"
                className="outline-action"
                disabled={action.busy}
                onClick={back}
              >
                取消
              </button>
              <button
                className="work-button"
                disabled={!valid || action.disabled}
              >
                {action.busy ? "正在核对…" : "预览手机内容"}
              </button>
            </div>
          </form>
        )}
      </div>
    </Modal>
  );
}

function ProjectDraft({ pick, ...props }: EditorProps & { pick: Pick }) {
  const { data, error } = useRead(pick.id, (s) => bindProject(pick, s));
  if (!data)
    return (
      <Modal
        title="核对项目版本"
        onClose={props.close}
        variant="work-dialog device-modal"
      >
        <ReadState error={error} reload={props.refresh} />
      </Modal>
    );
  return <Compose {...props} source={data} name={pick.name} />;
}

export function DeviceEditor(props: EditorProps) {
  const { existing, mode, back, close } = props;
  const [pick, choose] = useState<Pick | undefined>(
    existing
      ? {
          id: existing.source_id,
          version: existing.source_version,
          intro_version:
            "progress" in existing ? existing.intro_version : undefined,
        }
      : undefined,
  );
  if (pick)
    return mode === "research" ? (
      <Compose
        {...props}
        source={{ kind: "research", id: pick.id, version: pick.version }}
        name={pick.name}
      />
    ) : (
      <ProjectDraft {...props} pick={pick} />
    );
  return (
    <Modal
      title={mode === "research" ? "选择研究资料" : "选择在研项目"}
      variant="work-dialog device-modal"
      onClose={close}
    >
      <div className="device-stack" data-private="true">
        <p className="device-hint">
          以下名称仅电脑可见。选好后，再为「{props.label}」单独填写{names[mode]}
          。
        </p>
        {mode === "research" ? (
          <ResearchPicker choose={choose} />
        ) : (
          <ProjectPicker choose={choose} />
        )}
        <div className="work-actions end">
          <button className="outline-action" onClick={back}>
            返回
          </button>
        </div>
      </div>
    </Modal>
  );
}

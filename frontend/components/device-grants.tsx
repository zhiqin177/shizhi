"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { stamp } from "@/lib/calendar";
import {
  existing,
  readCandidates,
  readRevisions,
  reviewCopy,
  reviewProgress,
  reviewSummary,
  type Candidate,
  type CopyTarget,
  type DevicePolicy,
  type Mode,
  type Revisions,
  type Setting,
} from "@/lib/device-policy";
import { projectsSchema, type ProgressCard } from "@/phone/progress/contract";
import { InspectionState } from "./reading-access";
import { useAction, useRead } from "./use-work";
import s from "./reading-access.module.css";
import d from "./device-policy.module.css";

export const grantNames = {
  research: "研究摘要",
  projects: "项目摘要",
  progress: "项目进度",
  public_news: "资讯原文",
};
export type Editor = {
  scope: DevicePolicy;
  save: (run: () => Promise<void>, message: string) => void;
  refresh: () => void;
};

export function StepHeading({ title }: { title: string }) {
  const el = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    const node = el.current;
    if (!node) return;
    const box = node.closest(".modal-body");
    if (box) box.scrollTop = 0;
    node.focus({ preventScroll: true });
  }, [title]);
  return (
    <h3 tabIndex={-1} ref={el}>
      {title}
    </h3>
  );
}

export function ProgressDetails({ value: c }: { value: ProgressCard }) {
  return (
    <div className={d.text}>
      <strong>{c.alias}</strong>
      {c.glyph && (
        <p>
          图标 · {{ layers: "叠层", voice: "声音", folder: "文件夹" }[c.glyph]}
        </p>
      )}
      {c.stage && <p>阶段 · {c.stage}</p>}
      <p>{c.latest}</p>
      {c.next && <p>下一步 · {c.next}</p>}
      <p>截止日 · {c.due || "未提供"}</p>
      {c.updated && <p>更新时间 · {c.updated.replace("T", " ")}</p>}
      {!!c.history.length && <strong>项目历程</strong>}
      {c.history.map(([day, line], index) => (
        <p key={index}>
          {day} · {line}
        </p>
      ))}
    </div>
  );
}

function Picker({
  scope,
  mode,
  pick,
  refresh,
}: Pick<Editor, "scope" | "refresh"> & {
  mode: Mode;
  pick: (item: Candidate) => void;
}) {
  const kind: Setting = mode === "progress" ? "projects" : mode;
  const [input, setInput] = useState("");
  const [{ offset, query, serial }, page] = useState({
    offset: 0,
    query: "",
    serial: 0,
  });
  const { data, error } = useRead(
    ["devices:choices", scope.phoneId, kind, scope.version, serial].join(":"),
    (signal) => readCandidates(scope, kind, query, offset, signal),
  );
  const load = (offset: number, term = query) =>
    page({ offset, query: term, serial: serial + 1 });
  const original = mode === "public_news";
  const full =
    (original
      ? scope.copies.length
      : scope.summaries.length + scope.progress.length) >= 20;
  return (
    <>
      <StepHeading
        title={
          original
            ? "选择一条资讯"
            : kind === "research"
              ? "选择研究资料"
              : "选择在研项目"
        }
      />
      <p>
        {original
          ? "只列出已核实且正文超出摘录的资讯。缺少原文或出处有冲突的条目会跳过。"
          : "标题和更新时间只在本机用于选取资料，不会填入手机内容。"}
      </p>
      <form
        className={d.bar}
        onSubmit={(e) => {
          e.preventDefault();
          load(0, input.trim());
        }}
      >
        <input
          className={d.input}
          type="search"
          value={input}
          maxLength={140}
          autoComplete="off"
          aria-label="搜索标题"
          placeholder="搜索标题"
          onChange={(e) => setInput(e.target.value)}
        />
        <button className={s.action}>查找</button>
        {query && (
          <button
            type="button"
            className={s.link}
            onClick={() => {
              setInput("");
              load(0, "");
            }}
          >
            清除
          </button>
        )}
      </form>
      {data ? (
        <>
          {full && (
            <p className={s.warning}>
              已达到 20 项上限。仍可核对或替换已有条目，新增前请先撤下一项。
            </p>
          )}
          {!data.items.length && (
            <p className={s.empty} role="status">
              {data.more
                ? "本页没有可核准的条目，请继续翻页。"
                : "没有可选条目。可清除搜索或返回重新选择。"}
            </p>
          )}
          {data.items.map((item) => {
            const old = existing(scope, mode, item.id);
            const status = old
              ? "article_id" in old
                ? old.title
                  ? "已核准 · 查看"
                  : "原授权已失效"
                : "progress" in old
                  ? "已有进度"
                  : "已有摘要"
              : original
                ? "预览原文"
                : "选择";
            return (
              <button
                className={d.item}
                key={item.id}
                type="button"
                disabled={full && !old}
                onClick={() => pick(item)}
              >
                <span className={s.copy}>
                  <strong>{item.title}</strong>
                  <span>更新于 {stamp(item.updated_at)}</span>
                </span>
                <span>{status}</span>
              </button>
            );
          })}
          {(offset > 0 || data.more) && (
            <div className={d.bar}>
              <button
                type="button"
                className={s.action}
                disabled={!offset}
                onClick={() => load(offset - 12)}
              >
                上一页
              </button>
              <p>第 {offset / 12 + 1} 页</p>
              <button
                type="button"
                className={s.action}
                disabled={!data.more}
                onClick={() => load(offset + 12)}
              >
                下一页
              </button>
            </div>
          )}
        </>
      ) : (
        <InspectionState error={error} reload={refresh} />
      )}
    </>
  );
}

export function OriginalReview({
  scope,
  item,
  save,
  refresh,
}: { item: CopyTarget } & Editor) {
  const { data, error } = useRead(
    "devices:copy:" + scope.phoneId + ":" + scope.version + ":" + item.id,
    (signal) => reviewCopy(scope, item, signal),
  );
  if (!data) return <InspectionState error={error} reload={refresh} />;
  return (
    <>
      <StepHeading
        title={data.approved ? "已核准的单条原文" : "核对单条原文"}
      />
      <p>只涉及下方这一条。整份日报和其他条目不在本次范围内。</p>
      <article className={s.note}>
        <strong>{data.title}</strong>
        <p className={d.text}>{data.text}</p>
      </article>
      {data.replaces && (
        <p className={s.warning}>
          这条资讯的旧授权已失效。确认后将替换为上方版本。
        </p>
      )}
      {!data.approved && (
        <button
          type="button"
          className={s.primary}
          onClick={() => save(data.confirm, "已为这台设备核准这条原文。")}
        >
          仅核准这条原文
        </button>
      )}
    </>
  );
}

const empty: ProgressCard = {
  alias: "",
  stage: "",
  latest: "",
  next: "",
  updated: "",
  due: "",
  history: [],
};
function ProgressFields({
  value,
  change,
}: {
  value: ProgressCard;
  change: (card: ProgressCard) => void;
}) {
  const field = (
    key: "alias" | "stage" | "latest" | "next",
    label: string,
    max: number,
    required = false,
  ) => (
    <label className={d.field}>
      {label}
      {required ? "（必填）" : "（选填）"}
      <input
        className={d.input}
        required={required}
        value={value[key]}
        maxLength={max}
        onChange={(e) => change({ ...value, [key]: e.target.value })}
      />
    </label>
  );
  const updateHistory = (index: number, part: number, line: string) => {
    const history = value.history.slice();
    history[index] = [...history[index]];
    history[index][part] = line;
    change({ ...value, history });
  };
  return (
    <>
      <div className={d.grid}>
        {field("alias", "手机上的项目别名", 32, true)}
        {field("stage", "当前阶段", 24)}
      </div>
      {field("latest", "最新进度", 140, true)}
      {field("next", "下一步", 120)}
      <label className={d.field}>
        项目图标（选填）
        <select
          className={d.input}
          value={value.glyph ?? ""}
          onChange={(e) => {
            const glyph = e.target.value;
            const next = { ...value };
            if (glyph === "folder" || glyph === "voice" || glyph === "layers")
              next.glyph = glyph;
            else delete next.glyph;
            change(next);
          }}
        >
          <option value="">不指定</option>
          <option value="folder">文件夹</option>
          <option value="layers">叠层</option>
          <option value="voice">声音</option>
        </select>
      </label>
      <p>
        截止日和更新时间分别选填。留空就不向手机提供，也不会修改电脑上的项目。
      </p>
      <div className={d.grid}>
        <label className={d.field}>
          截止日
          <input
            type="date"
            className={d.input}
            value={value.due}
            onChange={(e) => change({ ...value, due: e.target.value })}
          />
        </label>
        <label className={d.field}>
          更新时间
          <input
            type="datetime-local"
            className={d.input}
            value={value.updated}
            onChange={(e) => change({ ...value, updated: e.target.value })}
          />
        </label>
      </div>
      {value.history.map(([date, line], index) => (
        <div className={d.history} key={index}>
          <label className={d.field}>
            历程日期 {index + 1}
            <input
              className={d.input}
              type="date"
              required
              value={date}
              onChange={(e) => updateHistory(index, 0, e.target.value)}
            />
          </label>
          <label className={d.field}>
            历程内容 {index + 1}
            <input
              className={d.input}
              required
              maxLength={64}
              value={line}
              onChange={(e) => updateHistory(index, 1, e.target.value)}
            />
          </label>
          <button
            type="button"
            className={s.link}
            aria-label={"移除历程 " + (index + 1)}
            onClick={() =>
              change({
                ...value,
                history: value.history.filter((_, i) => i !== index),
              })
            }
          >
            移除
          </button>
        </div>
      ))}
      {value.history.length < 5 && (
        <button
          type="button"
          className={s.link}
          onClick={() =>
            change({ ...value, history: [...value.history, ["", ""]] })
          }
        >
          ＋ 添加一条历程（最多 5 条）
        </button>
      )}
    </>
  );
}

type Review = Awaited<ReturnType<typeof reviewProgress | typeof reviewSummary>>;
function CheckDraft({
  review,
  save,
  edit,
}: {
  review: Review;
  save: Editor["save"];
  edit: () => void;
}) {
  const [dates, allow] = useState<string[]>([]);
  const progress = "progress" in review ? review.progress : null;
  const labels = progress
    ? [
        progress.due && "截止日 · " + progress.due,
        progress.updated && "更新时间 · " + progress.updated.replace("T", " "),
        progress.history.length
          ? "上述 " + progress.history.length + " 条历程及各自日期"
          : "",
      ].filter(Boolean)
    : [];
  return (
    <>
      <StepHeading title="核对手机将显示的内容" />
      {review.replaces && (
        <p className={s.warning}>
          {review.schema_version === "phone.summary.preview.v1" &&
          review.title === "研究摘要"
            ? "确认后会替换这份资料的旧摘要。"
            : "同一项目只保留一项。确认后将替换已有摘要或整张进度卡，未填写的旧字段会一并撤下。"}
        </p>
      )}
      <article className={s.note}>
        {"summary" in review ? (
          <>
            <strong>{review.title}</strong>
            <p className={d.text}>{review.summary}</p>
          </>
        ) : (
          <ProgressDetails value={review.progress} />
        )}
      </article>
      {labels.map((label) => (
        <label className={d.check} key={label}>
          <input
            type="checkbox"
            checked={dates.includes(label)}
            onChange={(e) =>
              allow(
                e.target.checked
                  ? [...dates, label]
                  : dates.filter((d) => d !== label),
              )
            }
          />
          单独允许显示{label}
        </label>
      ))}
      <div className={d.bar}>
        <button className={s.action} type="button" onClick={edit}>
          返回修改
        </button>
        <button
          className={s.primary}
          type="button"
          disabled={labels.some((label) => !dates.includes(label))}
          onClick={() => save(review.confirm, "已为这台设备保存核准内容。")}
        >
          {review.replaces ? "确认替换并授权" : "确认仅授权这一条"}
        </button>
      </div>
    </>
  );
}

function Draft({
  scope,
  item,
  mode,
  save,
  refresh,
  versions,
}: Editor & {
  item: Candidate;
  mode: "research" | "projects" | "progress";
  versions?: Revisions;
}) {
  const [text, setText] = useState("");
  const [fields, fill] = useState(empty);
  const [review, show] = useState<Review>();
  const action = useAction();
  if (action.blocked)
    return (
      <InspectionState error={action.error ?? undefined} reload={refresh} />
    );
  if (review)
    return (
      <CheckDraft review={review} save={save} edit={() => show(undefined)} />
    );
  const card = projectsSchema.shape.items.element.safeParse({
    ...fields,
    alias: fields.alias.trim(),
    stage: fields.stage.trim(),
    latest: fields.latest.trim(),
    next: fields.next.trim(),
    history: fields.history.map(([day, line]) => [day, line.trim()]),
  });
  const duplicate =
    mode === "progress"
      ? scope.progress.some(
          (p) =>
            p.source_id !== item.id && p.progress.alias === fields.alias.trim(),
        )
      : scope.summaries.some(
          (p) =>
            (p.kind !== mode || p.source_id !== item.id) &&
            p.summary === text.trim(),
        );
  const valid =
    !duplicate &&
    (mode === "progress" ? !!versions && card.success : !!text.trim());
  return (
    <>
      <StepHeading title={"填写" + grantNames[mode]} />
      <p>仅在电脑核对 · {item.title}</p>
      <p>请用自己的话改写，去掉原名、原文、路径、链接和账号。</p>
      <form
        autoComplete="off"
        onSubmit={(e) => {
          e.preventDefault();
          if (!valid) return;
          if (mode === "progress") {
            if (card.success && versions)
              void action.submit(
                () => reviewProgress(scope, item, versions, card.data),
                show,
              );
          } else
            void action.submit(
              () => reviewSummary(scope, mode, item, text.trim()),
              show,
            );
        }}
      >
        <fieldset
          className={d.form}
          disabled={action.busy}
          onChange={action.clear}
        >
          {mode === "progress" ? (
            <ProgressFields value={fields} change={fill} />
          ) : (
            <label className={d.field}>
              脱敏摘要（最多 140 字）
              <input
                className={d.input}
                maxLength={140}
                required
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
            </label>
          )}
        </fieldset>
        {duplicate && (
          <p className={s.warning} role="alert">
            {mode === "progress"
              ? "这台设备上另一个项目已用这个别名。请换一个。"
              : "这台设备上另一项的摘要完全相同。请修改后再预览。"}
          </p>
        )}
        {action.error && (
          <p className={s.warning} role="alert">
            {action.error.status === 422
              ? "检查文字是否含原文、名称或个人信息，并核实日期格式。"
              : action.error.message}
          </p>
        )}
        <button className={s.primary} disabled={!valid || action.disabled}>
          {action.busy ? "正在核对…" : "预览手机内容"}
        </button>
      </form>
    </>
  );
}

function ProgressDraft(props: Editor & { item: Candidate }) {
  const { scope, item, refresh } = props;
  const { data, error } = useRead(
    "devices:versions:" + scope.phoneId + ":" + scope.version + ":" + item.id,
    (signal) => readRevisions(scope, item, signal),
  );
  return data ? (
    <Draft {...props} mode="progress" versions={data} />
  ) : (
    <InspectionState error={error} reload={refresh} />
  );
}

export function AddGrant({ mode, ...props }: Editor & { mode: Mode }) {
  const [item, pick] = useState<Candidate>();
  if (!item) return <Picker {...props} mode={mode} pick={pick} />;
  return (
    <>
      {mode === "public_news" ? (
        <OriginalReview {...props} item={item} />
      ) : mode === "progress" ? (
        <ProgressDraft {...props} item={item} />
      ) : (
        <Draft {...props} item={item} mode={mode} />
      )}
      <button className={s.link} type="button" onClick={() => pick(undefined)}>
        重新选取资料
      </button>
    </>
  );
}

import { createContext, useContext, useState } from "react";
import Link from "next/link";
import {
  journal,
  type Evidence,
  type Facts,
  type Channel,
} from "@/lib/journal";
import { kindNames, shortDay, iso, stamp } from "@/lib/calendar";
import { ExternalSource } from "./edition";
import { useAction, useDirty } from "./use-work";
import { ActionError, Confirm } from "./work";
import { Modal } from "./dialog";
import { BookOpen } from "./icons";

const factNames: Record<keyof Facts, string> = {
  scope: "范围与场景",
  task: "评测任务",
  conditions: "环境与样本",
  comparison: "对照",
  result: "结果",
  limitation: "局限",
};
const factKeys = Object.keys(factNames) as (keyof Facts)[];
export const channelNames: Record<Channel, string> = {
  official: "发布方",
  independent: "独立评测",
  community: "社区反馈",
  practice: "产品实践",
  unknown: "未核来源",
};
const roles = {
  official: "announcement",
  independent: "benchmark",
  community: "feedback",
} as const;
export function reviewKind(e: Evidence) {
  if (
    !e.url ||
    e.archived ||
    e.channel === "unknown" ||
    e.channel === "practice"
  )
    return;
  return roles[e.channel];
}

export const NewsOrigin = createContext<
  ((article: Evidence, report: string) => void) | undefined
>(undefined);

export function Attribution({
  data: e,
  canLeave,
}: {
  data: Evidence;
  canLeave?: () => boolean;
}) {
  const remember = useContext(NewsOrigin);
  return (
    <>
      <div className="evidence-time">
        <span>
          {e.source}转述 · {channelNames[e.channel]}
        </span>
        <span>
          {e.stated_date
            ? shortDay(iso(e.published_at), true) + " 发布"
            : "原文日期未注明"}
        </span>
        <span>{stamp(e.received_at)} 收录</span>
      </div>
      <div className="work-line evidence-links">
        {e.origin_ids.map((id, i) => (
          <Link
            key={id}
            className="text-link"
            prefetch={false}
            href={"/library/" + id}
            onNavigate={(event) => {
              if (canLeave && !canLeave()) return event.preventDefault();
              remember?.(e, id);
            }}
          >
            <BookOpen aria-hidden size={16} />
            {e.archived ? "回查更新后的日报" : "回查日报"}
            {e.origin_ids.length > 1 ? " " + (i + 1) : ""}
          </Link>
        ))}
        <ExternalSource url={e.url} />
        {!e.url && <span className="work-quiet">未附原文链接</span>}
      </div>
    </>
  );
}
export function EvidenceBody({ data: e }: { data: Evidence }) {
  const keys = factKeys.filter((k) => e.facts[k]);
  return (
    <>
      <p className="evidence-copy">{e.excerpt}</p>
      {keys.length > 0 && (
        <dl className="evidence-facts">
          {keys.map((k) => (
            <div key={k}>
              <dt>{factNames[k]}</dt>
              <dd>{e.facts[k]}</dd>
            </div>
          ))}
        </dl>
      )}
      {e.kind === "feedback" && (
        <p className="evidence-limit">仅代表个人体验，不能据此推断整体表现。</p>
      )}
      {e.kind === "lead" && (
        <p className="edition-caveat">
          缺少可核对的原文、类别或唯一版本，暂不作为升级依据。
        </p>
      )}
      <Attribution data={e} />
    </>
  );
}
type Props = {
  item: Evidence;
  close: () => void;
  done: (message: string) => void;
};
export function Review({ item, close, done }: Props) {
  const [topic, rename] = useState(item.topic);
  const [facts, set] = useState(item.facts);
  const action = useAction();
  const changed =
    topic !== item.topic || factKeys.some((k) => facts[k] !== item.facts[k]);
  const leave = useDirty(changed);
  const dismiss = () => {
    if (!action.busy && leave()) close();
  };
  const kind = reviewKind(item);
  if (!kind) return null;
  const save = () => {
    const values = { ...facts };
    for (const k of factKeys) values[k] = values[k].trim();
    void action.submit(
      () => journal.review(item, { topic: topic.trim(), kind, facts: values }),
      () => done("已记录本人核对。受影响的旧摘录会隐藏。"),
    );
  };
  const valid =
    /^[A-Za-z0-9一-龥][A-Za-z0-9一-龥 ._+-]{2,83}$/.test(topic.trim()) &&
    /[A-Za-z一-龥]/.test(topic) &&
    /\d/.test(topic);
  const incomplete =
    !facts.result.trim() || (kind === "benchmark" && !facts.task.trim());
  return (
    <Modal title="核对证据" onClose={dismiss} variant="work-dialog">
      <form
        className="work-stack review-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid && !incomplete) save();
        }}
      >
        <div className="work-aside">
          <strong>{item.title}</strong>
          <p>{item.excerpt}</p>
          <Attribution data={item} canLeave={() => !action.busy && leave()} />
        </div>
        <p className="work-quiet">
          请对照原文核对同一个版本。证据类别固定为「{kindNames[kind]}
          」。确认后，这条记录会更新，历史简报会隐藏旧摘录。
        </p>
        <label className="work-field">
          模型与版本
          <input
            value={topic}
            maxLength={84}
            autoComplete="off"
            required
            placeholder="如 弦音 2.0"
            onChange={(e) => rename(e.target.value)}
          />
        </label>
        {!valid && <p className="error-line">请填写单个模型名和数字版本。</p>}
        {factKeys.map((key) => {
          const required =
            key === "result" || (key === "task" && kind === "benchmark");
          return (
            <label className="work-field" key={key}>
              {factNames[key]}
              {required ? "（必填）" : ""}
              <input
                maxLength={240}
                autoComplete="off"
                value={facts[key]}
                required={required}
                onChange={(e) => set({ ...facts, [key]: e.target.value })}
              />
            </label>
          );
        })}
        <ActionError error={action.error} />
        <div className="work-actions end">
          <button
            className="outline-action"
            type="button"
            disabled={action.busy}
            onClick={dismiss}
          >
            取消
          </button>
          <button
            type="submit"
            className="work-button"
            disabled={action.disabled || !valid || incomplete}
          >
            {action.busy ? "正在保存…" : "确认核对"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
export function RemoveNews({ item, close, done }: Props) {
  const action = useAction();
  return (
    <Confirm
      title="移除这条资讯？"
      action="确认移除"
      danger
      close={close}
      busy={action.busy}
      blocked={action.blocked}
      error={action.error}
      submit={() =>
        action.submit(
          () => journal.remove(item),
          () => done("已移除这条资讯，原始日报仍保留。"),
        )
      }
    >
      <p>
        「{item.title}」将从 AI
        观察移除。已出刊的资讯会标为撤回，相同条目不会再次自动收录。原始日报和本地文件仍保留。
      </p>
      <p>相关收藏和本人整理的方法也会删除，无法恢复。</p>
    </Confirm>
  );
}

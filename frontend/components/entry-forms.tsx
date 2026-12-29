import { useState } from "react";
import {
  type Card,
  type Entry,
  byId,
  decision,
  editionBody,
  entry,
  write,
  sameId,
} from "@/lib/operations";
import { clearFilters, getPage, parseTags, query } from "@/lib/library";
import { labels, stamp } from "@/lib/today";
import { readableTitle } from "@/lib/readable";
import { CollectedTitle, ReportMarkdown } from "./report-markdown";
import { Modal } from "./dialog";
import { ActionError, ReadState } from "./work";
import { useAction, useRead, useDirty } from "./use-work";
import { ReportKindOptions } from "./import-report";
import { Pager } from "./library";
import { Check } from "./icons";

type Props = { item: Entry; close: () => void; save: (item: Entry) => void };
export function patchEntry(item: Entry, patch: object) {
  return write("library/" + item.id, entry, "PATCH", { ...decision(item), ...patch }).then((r) =>
    sameId(item.id, r),
  );
}
export function EditEntry({ item, close, save }: Props) {
  const [title, setTitle] = useState(item.title);
  const [category, setKind] = useState(item.category);
  const [tags, setTags] = useState(item.tags.join("，"));
  const [body, setBody] = useState(item.body);
  const values = parseTags(tags);
  const op = useAction();
  const patch = {
    ...(item.title !== title.trim() && { title: title.trim() }),
    ...(item.category !== category && { category }),
    ...(item.body !== body && { body: body.trim() }),
    ...(JSON.stringify(item.tags) !== JSON.stringify(values) && { tags: values }),
  };
  const changed = !!Object.keys(patch).length;
  const discard = useDirty(changed && !op.busy);
  const cancel = () => {
    if (!op.busy && discard()) close();
  };
  const issue = !title.trim()
    ? "请填写标题。"
    : values.length > 16 || values.some((t) => [...t].length > 32)
      ? "最多 16 个标签，每个最多 32 字。"
      : body !== item.body && !body.trim()
        ? "修订后的正文不能为空。"
        : [...body].length > 120000
          ? "正文最多 12 万字。"
          : "";
  return (
    <Modal title="修订资料" variant="work-dialog" onClose={cancel}>
      <form
        className="work-stack"
        autoComplete="off"
        onSubmit={(e) => {
          e.preventDefault();
          if (changed && !issue) void op.submit(() => patchEntry(item, patch), save);
        }}
      >
        <label className="work-field">
          标题
          <input
            disabled={op.busy}
            data-initial
            value={title}
            required
            maxLength={300}
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        {item.category !== "question" && (
          <label className="work-field">
            资料类型
            <select
              disabled={op.busy}
              value={category}
              onChange={(e) => setKind(e.target.value as Entry["category"])}
            >
              <ReportKindOptions />
            </select>
          </label>
        )}
        <label className="work-field">
          主题标签
          <input
            disabled={op.busy}
            value={tags}
            placeholder="用逗号隔开，例如语音、可用性"
            onChange={(e) => setTags(e.target.value)}
          />
          <small>用逗号隔开，最多 16 个，每个 32 字以内。</small>
        </label>
        <label className="work-field">
          {item.category === "question" ? "回答" : "正文"}
          <textarea
            disabled={op.busy}
            value={body}
            rows={6}
            spellCheck={false}
            onChange={(e) => setBody(e.target.value)}
          />
          <small>
            正文最多 12 万字，原文和历次版本保留。只保存你修改的字段，后续同步不会覆盖这些修订。
          </small>
        </label>
        {issue && (
          <p role="alert" className="error-line">
            {issue}
          </p>
        )}
        <ActionError error={op.error} />
        <div className="work-actions end">
          <button className="outline-action" type="button" onClick={cancel} disabled={op.busy}>
            取消
          </button>
          <button className="work-button" disabled={op.disabled || !changed || !!issue} type="submit">
            {op.busy ? "正在保存…" : "保存修订"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export const reasons: Record<string, string> = {
  import: "首次收录",
  answer: "补充回答",
  update: "来源更新",
  manual: "本人修订",
};
export function Revision({ item, id, close }: { item: Entry; id: string; close: () => void }) {
  const { data, error, reload } = useRead(id, (s) =>
    byId("library/" + item.id + "/versions", id, editionBody, s),
  );
  return (
    <Modal title="查看历史版本" onClose={close} variant="work-dialog">
      {data ? (
        <>
          <div className="work-meta">
            {reasons[data.reason] ?? "历史记录"} · {labels[data.category]} · {stamp(data.created_at)}
          </div>
          <h3 className="sheet-title">{readableTitle(data.title)}</h3>
          <CollectedTitle key={data.title} title={data.title} question={data.category === "question"} />
          <ReportMarkdown text={data.body || "此版本只保留了问题。"} />
        </>
      ) : (
        <ReadState error={error} reload={reload} />
      )}
    </Modal>
  );
}

export function GroupEntry({ item, close, save }: Props) {
  const size = 6;
  const [term, type] = useState("");
  const [q, set] = useState("");
  const [offset, page] = useState(0);
  const [target, select] = useState<Card>();
  const op = useAction();
  const path = query({ ...clearFilters, q, includeRecords: true }, offset, size);
  const { data, error, reload } = useRead(path, (s) => getPage(path, offset, s));
  const choices = data?.items.filter((c) => c.id !== item.id && !item.related.includes(c.id));
  function confirm(other: Card) {
    void op.submit(
      () =>
        write("library/" + item.id + "/group", entry, "PUT", {
          ...decision(item),
          other_id: other.id,
          other_version: other.version,
        }).then((r) => sameId(item.id, r)),
      save,
    );
  }
  return (
    <Modal
      title="归入同组"
      variant="work-dialog"
      onClose={() => {
        if (!op.busy) close();
      }}
    >
      <div className="work-stack">
        <p className="quiet">
          选另一份资料，检索时同组只显示一条，原文与版本分别保留。
          {item.group_id ? "当前条目会移出原组。" : ""}
        </p>
        <form
          className="group-search"
          onSubmit={(e) => {
            e.preventDefault();
            select(undefined);
            page(0);
            set(term.trim());
          }}
        >
          <input
            className="work-input"
            aria-label="检索待归组资料"
            data-initial
            value={term}
            maxLength={140}
            autoComplete="off"
            placeholder="输入另一份资料的关键词"
            onChange={(e) => type(e.target.value)}
          />
          <button className="outline-action" type="submit">
            查找
          </button>
        </form>
        {!data ? (
          <ReadState error={error} reload={reload} />
        ) : (
          <>
            {choices?.length ? (
              <div className="group-choices">
                {choices.map((c) => (
                  <button key={c.id} aria-pressed={c.id === target?.id} onClick={() => select(c)}>
                    <span>
                      {readableTitle(c.title, c.excerpt)}
                      <small>
                        {labels[c.category]} · {stamp(c.updated_at)}
                      </small>
                    </span>
                    {target?.id === c.id && <Check size={18} />}
                  </button>
                ))}
              </div>
            ) : (
              <p className="quiet">当前页没有其他可归组资料。</p>
            )}
            <Pager
              total={data.total}
              size={size}
              offset={offset}
              turn={(n) => {
                select(undefined);
                page(n);
              }}
            />
          </>
        )}
        {target && (
          <div className="work-aside">
            将「{item.title}」与「{target.title}」归在同组。
          </div>
        )}
        <ActionError error={op.error} />
        <div className="work-actions end">
          <button className="outline-action" onClick={close} disabled={op.busy}>
            取消
          </button>
          <button
            className="work-button"
            disabled={op.disabled || !target}
            onClick={() => {
              if (target) confirm(target);
            }}
          >
            {op.busy ? "正在归组…" : "确认归组"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

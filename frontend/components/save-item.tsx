import { useState } from "react";
import {
  journal,
  type Bookmark,
  type Evidence,
  type Method,
} from "@/lib/journal";
import { projects, read, type Project } from "@/lib/operations";
import {
  collectMethod,
  draftMethod,
  type MethodForm,
} from "@/lib/authored-method";
import { useRead, useAction, useDirty } from "./use-work";
import { ActionError, Confirm, ReadState } from "./work";
import { Modal } from "./dialog";

export type SavePlan = {
  item: Method | Evidence;
  author?: Evidence;
  existing?: Method;
};
type Props = { close: () => void; done: (message: string) => void };
function Editor({
  value,
  set,
}: {
  value: MethodForm;
  set: (d: MethodForm) => void;
}) {
  const field = (key: keyof MethodForm) => ({
    value: value[key],
    onChange: (
      event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>,
    ) => set({ ...value, [key]: event.target.value }),
  });
  return (
    <>
      <label className="work-field">
        方法标题
        <input required maxLength={300} {...field("title")} />
      </label>
      <label className="work-field">
        适用场景
        <input
          required
          maxLength={300}
          placeholder="什么情况下用"
          {...field("applies")}
        />
      </label>
      <label className="work-field">
        不适用的情况
        <input
          required
          maxLength={300}
          placeholder="哪些条件会影响结论"
          {...field("limit")}
        />
      </label>
      <label className="work-field">
        操作步骤
        <textarea
          required
          rows={4}
          placeholder="每行一步，写 2 到 8 步"
          maxLength={2407}
          {...field("steps")}
        />
      </label>
      <label className="work-field">
        一个例子
        <input required maxLength={300} {...field("example")} />
      </label>
      <label className="work-field">
        可复用模板
        <textarea
          required
          minLength={8}
          rows={4}
          maxLength={1200}
          placeholder="写下每次使用时要填写或核对的内容"
          {...field("template")}
        />
      </label>
    </>
  );
}
function ProjectSelect({
  group,
  id,
  change,
}: {
  group: Project[];
  id: string;
  change: (id: string) => void;
}) {
  const list = group.filter((p) => p.state === "active" || p.id === id);
  return (
    <label className="work-field">
      关联项目
      <select value={id} onChange={(e) => change(e.target.value)}>
        <option value="">不关联项目</option>
        {id && !list.some((p) => p.id === id) && (
          <option value={id} disabled>
            原关联已不可用
          </option>
        )}
        {list.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
            {p.state === "active" ? "" : "（已停止跟进）"}
          </option>
        ))}
      </select>
      <small>只能新关联已跟进的项目。这里不会改动项目进度。</small>
    </label>
  );
}
export function SaveItem({
  plan: { item, author, existing },
  close,
  done,
}: Props & { plan: SavePlan }) {
  const { data, error, reload } = useRead("project-list", (s) =>
    read("projects", projects, s),
  );
  const [project, select] = useState(item.project_id ?? "");
  const [draft, set] = useState(() =>
    author ? draftMethod(existing, author) : null,
  );
  const [hint, explain] = useState("");
  const action = useAction();
  const dirty =
    project !== (item.project_id ?? "") ||
    Boolean(
      draft &&
      author &&
      JSON.stringify(draft) !== JSON.stringify(draftMethod(existing, author)),
    );
  const leave = useDirty(dirty);
  const title = author
    ? existing
      ? "编辑我的方法"
      : "整理为方法"
    : item.saved_version
      ? "修改关联"
      : "加入收藏";
  const dismiss = () => {
    if (!action.busy && leave()) close();
  };
  const save = () => {
    const recipe = draft ? collectMethod(draft) : undefined;
    if (recipe?.error) {
      explain(recipe.error);
      return;
    }
    if (draft && !recipe?.value) return;
    const target = "id" in item ? item.id : item.key;
    const params = {
      project_id: project || null,
      version: item.saved_version,
      article_version: "id" in item ? item.version : item.article_version,
      recipe: recipe?.value,
    };
    void action.submit(
      () => journal.save(target, params),
      (saved) =>
        done(
          (author
            ? "已保存到方法库和收藏"
            : item.saved_version
              ? "已更新收藏"
              : "已加入收藏") +
            (saved.project_name
              ? "，关联到「" + saved.project_name + "」。"
              : "。"),
        ),
    );
  };
  return (
    <Modal title={title} onClose={dismiss} variant="work-dialog">
      {!data ? (
        <ReadState error={error} reload={reload} />
      ) : (
        <form
          className="work-stack"
          onSubmit={(e) => {
            e.preventDefault();
            save();
          }}
        >
          <div className="work-aside">
            <strong>{item.title}</strong>
            <p>
              {author
                ? author.excerpt
                : "excerpt" in item
                  ? item.excerpt
                  : item.applies}
            </p>
            {author && (
              <p className="work-quiet">
                本人整理的步骤单独保存，保留原文与出处。
              </p>
            )}
          </div>
          {draft && (
            <Editor
              value={draft}
              set={(v) => {
                explain("");
                set(v);
              }}
            />
          )}
          <ProjectSelect group={data.projects} id={project} change={select} />
          {hint && (
            <div className="error-line" role="alert">
              {hint}
            </div>
          )}
          <ActionError error={action.error} />
          <div className="work-actions end">
            <button
              type="button"
              className="outline-action"
              disabled={action.busy}
              onClick={dismiss}
            >
              取消
            </button>
            <button
              type="submit"
              className="work-button"
              disabled={
                action.disabled ||
                Boolean(((item.saved_version && !author) || existing) && !dirty)
              }
            >
              {action.busy
                ? "保存中…"
                : author
                  ? "保存方法"
                  : item.saved_version
                    ? "保存关联"
                    : "确认收藏"}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
export function Forget({ item, close, done }: Props & { item: Bookmark }) {
  const action = useAction();
  return (
    <Confirm
      title="移出收藏？"
      action="确认移出"
      danger
      busy={action.busy}
      blocked={action.blocked}
      error={action.error}
      close={close}
      submit={() =>
        action.submit(
          () => journal.forget(item.target, item.version),
          () => done("已移出收藏，原始资料仍在。"),
        )
      }
    >
      <p>
        将移除「{item.title}」和相关项目的关联。
        {item.kind === "recipe"
          ? "你整理的这份方法和模板也会一并删除，无法恢复。"
          : "原始资料和项目保持不变。"}
      </p>
    </Confirm>
  );
}

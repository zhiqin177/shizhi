import { useState } from "react";
import {
  filterHints,
  toggleBatch,
  type ProjectHints,
} from "@/lib/project-hints";
import {
  contentsOf,
  importSelected,
  joined,
  type ImportResult,
} from "@/lib/project-import";
import { useAction } from "../use-work";
import {
  Card,
  Primary,
  Side,
  CheckAll,
  SearchRows,
  when,
  type Controls,
} from "./common";
import s from "./start.module.css";

const explanation = {
  added: "已加入在研",
  existing: "已在跟进，没有重复添加",
  inactive: "已有项目记录，保留原状态",
  candidate: "已存为候选，未加入在研",
  registered: "应用只提供了名称，缺少项目位置",
  container: "这里可能包含多个项目。可在这个位置查找一次，不会开启定时检查。",
  missing: "这里没有找到独立的项目代码",
  unavailable: "项目位置不可访问，可能已迁移或不在允许范围内",
  limited: "本次未能核对完，可减少勾选数量再试",
  weak: "仅发现单个脚本，暂不计入在研",
  similar: "与其他目录同名或结构相似，请确认是独立项目",
  ignored: "之前已忽略，保持原决定",
  changed: "核对时目录发生变化，请重新识别",
} satisfies Record<ImportResult["status"], string>;

type Props = Pick<Controls, "go" | "complete"> & {
  data: ProjectHints;
  initial: ImportResult[];
};

// Successful rows are never submitted again, even when the rest need attention.
export function ImportReview({ data, initial, go, complete }: Props) {
  const [items, update] = useState(initial);
  const action = useAction();
  const [expanded, show] = useState<Map<string, ProjectHints>>(() => new Map());
  const hints = new Map(
    [data, ...expanded.values()].flatMap((source) =>
      source.groups.flatMap((group) =>
        group.items.map(
          (item) =>
            [item.id, { label: item.label, name: group.name, source }] as const,
        ),
      ),
    ),
  );
  function expand(item: ImportResult) {
    const first = item.hint_ids[0];
    void action.submit(
      () => contentsOf(data, first),
      (children) => show((prev) => new Map(prev).set(first, children)),
    );
  }
  function addChildren(
    item: ImportResult,
    children: ProjectHints,
    ids: string[],
  ) {
    void action.submit(
      () => importSelected(children, ids),
      (rows) =>
        update((prev) => prev.flatMap((row) => (row === item ? rows : [row]))),
    );
  }
  const pending = items.filter((item) => !joined(item));
  const added = items.filter((i) => i.status === "added").length;
  const known = items.filter((i) => i.status === "existing").length;
  const close = () => complete();
  const retry = () => go({ kind: "apps" });

  function resolve(item: ImportResult) {
    const first = item.hint_ids[0];
    const scope =
      item.status === "weak" ? "save_candidate_once" : "follow_separately_once";
    void action.submit(
      () => importSelected(hints.get(first)!.source, [first], scope),
      ([result]) =>
        update((prev) =>
          prev.map((row) =>
            row === item ? { ...result, hint_ids: item.hint_ids } : row,
          ),
        ),
    );
  }

  return (
    <Card
      title="项目核对结果"
      close={close}
      op={action}
      recheck={retry}
      busyLabel="正在重新核对这个项目…"
      footer={
        <>
          {pending.length > 0 && <Side onClick={retry}>重新识别</Side>}
          <Primary onClick={close}>查看在研项目</Primary>
        </>
      }
    >
      <p role="status">
        新加入 {added} 个，已在跟进 {known} 个。
        {pending.length > 0 && "以下项目未加入在研。"}
      </p>
      {pending.length > 0 && (
        <div className={s.rows} aria-label="未加入在研的项目" role="group">
          {pending.map((item) => {
            const key = item.hint_ids[0];
            const { name, label } = hints.get(key)!;
            const status = item.status;
            const children = expanded.get(key);
            function controlFor() {
              switch (status) {
                case "container":
                  if (!children)
                    return { caption: "在此查找", run: () => expand(item) };
                  if (children.groups.length) return null;
                  return {
                    caption: "补充位置",
                    run: () => go({ kind: "manual", name }),
                  };
                case "similar":
                case "weak":
                  return {
                    caption: status === "weak" ? "存为候选" : "单独加入",
                    run: () => resolve(item),
                  };
                case "registered":
                case "missing":
                case "unavailable":
                  return {
                    caption: "补充位置",
                    run: () => go({ kind: "manual", name }),
                  };
                case "ignored":
                  return { caption: "管理", run: () => go({ kind: "manage" }) };
                case "inactive":
                case "candidate":
                  return {
                    caption: "查看记录",
                    run: () => complete(item.project_id!),
                  };
                default:
                  return null;
              }
            }
            const control = controlFor();
            return (
              <div className={s.single} key={key}>
                <div className={s.row}>
                  <span className={s.name}>
                    <bdi>{label}</bdi>
                    {item.hint_ids.length > 1 && <em> · 同一文件夹</em>}
                    <small>
                      {children
                        ? children.groups.length
                          ? "只勾选要跟进的项目，不读代码正文。"
                          : "没有找到可加入的项目。"
                        : explanation[status]}
                    </small>
                  </span>
                  {control && (
                    <button
                      type="button"
                      className={s.link}
                      disabled={action.disabled}
                      onClick={control.run}
                    >
                      {control.caption}
                    </button>
                  )}
                </div>
                {!!children?.groups.length && (
                  <ChildProjects
                    data={children}
                    disabled={action.disabled}
                    add={(ids) => addChildren(item, children, ids)}
                  />
                )}
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

function ChildProjects({
  data,
  disabled,
  add,
}: {
  data: ProjectHints;
  disabled: boolean;
  add: (ids: string[]) => void;
}) {
  const [ids, set] = useState<string[]>([]);
  const [query, search] = useState("");
  const [now] = useState(() => Date.now());
  const items = filterHints(data, query).flatMap((g) => g.items);
  const shown = items.map((i) => i.id);
  const hidden = ids.filter((id) => !shown.includes(id)).length;
  return (
    <div className={s.group} role="group" aria-label="这个位置的项目">
      {data.matched_count > 6 && (
        <SearchRows what="搜索这里的项目" change={search} value={query} />
      )}
      <CheckAll
        ids={ids}
        visible={shown}
        toggle={() => set(toggleBatch(ids, shown))}
        busy={disabled}
        caption={
          "已选 " +
          ids.length +
          " / " +
          data.matched_count +
          (hidden ? "（含筛选外 " + hidden + " 项）" : "")
        }
      />
      {!items.length && <p>没有匹配的项目。</p>}
      {items.map((i) => (
        <label key={i.id} className={s.row}>
          <input
            type="checkbox"
            disabled={disabled}
            checked={ids.includes(i.id)}
            onChange={() => set(toggleBatch(ids, [i.id]))}
          />
          <span className={s.name}>
            <bdi>{i.label}</bdi>
          </span>
          <small>{when(i.latest_at, now)}</small>
        </label>
      ))}
      <button
        type="button"
        className={s.link}
        disabled={disabled || !ids.length}
        onClick={() => add(ids)}
      >
        加入在研（{ids.length}）
      </button>
    </div>
  );
}

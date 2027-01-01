import { useState } from "react";
import { stamp } from "@/lib/calendar";
import { getChoices, eligible, type ChoiceRoot } from "@/lib/project-choices";
import { matchSelected, toggleBatch } from "@/lib/project-hints";
import {
  followProjects,
  inspectWorkspace,
  timeOfDay,
} from "@/lib/project-daily";
import { useAction, useRead } from "../use-work";
import { ReadState } from "../work";
import base from "../first-use.module.css";
import s from "./start.module.css";
import {
  Card,
  Side,
  Primary,
  Option,
  CheckAll,
  CheckTime,
  SearchRows,
  type Selection,
  type Controls,
} from "./common";

type WorkspaceProps = Controls & { selection?: Selection; refresh?: boolean };
export function Workspace({ selection, refresh, go, cancel }: WorkspaceProps) {
  const listing = useRead("project-start:choices", getChoices);
  const action = useAction();
  const roots = listing.data?.roots;
  function choose(current?: ChoiceRoot) {
    if (!roots) return;
    void action.submit(
      () => inspectWorkspace(roots, current),
      ({ root }) =>
        go({ kind: "choices", root, selection, newWorkspace: !current }),
    );
  }
  function back() {
    if (selection) go({ kind: "hints", selection });
    else go({ kind: "add" });
  }
  return (
    <Card
      title={
        selection
          ? "选择项目所在的工作区"
          : refresh
            ? "重新检查工作区"
            : "选择工作区"
      }
      close={cancel}
      op={action}
      recheck={() => {
        action.clear();
        listing.reload();
      }}
      footer={
        <>
          <Side onClick={back}>{selection ? "返回勾选" : "上一步"}</Side>
          <button className={s.link} type="button" onClick={cancel}>
            稍后再说
          </button>
          <Primary
            disabled={!roots || roots.length >= 12}
            onClick={() => choose()}
          >
            {roots?.length ? "选择其他位置" : "选择文件夹"}
          </Primary>
        </>
      }
    >
      <p>
        {selection
          ? "选一个包含这些项目的上层文件夹，不必一个个添加。"
          : "选择项目或上层文件夹，核对后再决定跟进哪些项目。"}
      </p>
      {!roots ? (
        <ReadState error={listing.error} reload={listing.reload} />
      ) : roots.length ? (
        <div className={base.scroll}>
          <p className={base.hint}>已授权的工作区 · 选择后重新检查</p>
          {roots.map((root, i) => (
            <Option
              key={root.id}
              label={
                (roots.filter((x) => x.name === root.name).length > 1
                  ? i + 1 + " · "
                  : "") + root.name
              }
              disabled={action.disabled}
              detail={root.issue ?? "上次检查 " + stamp(root.checked_at)}
              action={() => choose(root)}
            />
          ))}
        </div>
      ) : (
        <Option
          label="选择工作区"
          detail="在系统窗口中选择文件夹"
          action={() => choose()}
          disabled={action.disabled}
        />
      )}
      <p className={base.hint}>
        只核对项目结构、源文件数量和修改时间，不读取代码正文。位置保存在本机，新位置默认只检查一次。
      </p>
      {roots && roots.length >= 12 && (
        <p className={base.notice}>
          已授权 12 个位置。可从「管理工作区」撤销不再使用的位置。
        </p>
      )}
      {!!roots?.length && (
        <button
          type="button"
          disabled={action.disabled}
          className={base.text}
          onClick={() => go({ kind: "manage" })}
        >
          管理工作区
        </button>
      )}
    </Card>
  );
}

function note(block: ChoiceRoot["entries"][number]["batch_block"]) {
  switch (block) {
    case "weak":
      return "仅找到单个脚本，请单独核对";
    case "similar":
      return "有同名或相似项目，请单独核对";
    case "overlap":
      return "位置重叠，请核对工作区";
    case "handled":
      return "已处理";
    case "unavailable":
      return "暂时不能加入";
    default:
      return "";
  }
}
type ReviewProps = Controls & {
  root: ChoiceRoot;
  selection?: Selection;
  fresh?: string[];
  newWorkspace?: boolean;
};
export function FolderChoices(props: ReviewProps) {
  const { selection, root, go, cancel } = props;
  const match = useRead(
    "project-start:match:" + root.id + ":" + root.version,
    async () => {
      // Matching only resolves selected hashes against this authorized snapshot.
      return selection
        ? matchSelected(root, selection.data, selection.ids)
        : { matches: [], unmatched: [] };
    },
  );
  if (!match.data && selection)
    return (
      <Card
        title="核对在研项目"
        close={cancel}
        footer={
          <>
            <Side onClick={cancel}>稍后再说</Side>
            <Primary onClick={() => go({ kind: "apps" })}>重新选择应用</Primary>
          </>
        }
      >
        <ReadState error={match.error} reload={match.reload} />
      </Card>
    );
  const rows = match.data?.matches ?? [];
  const wanted = selection ? rows.map((m) => m.entry_id) : props.fresh;
  const entries = root.entries.filter(
    (e) => e.state === "pending" && (!wanted || wanted.includes(e.id)),
  );
  const sameFolder = rows.filter((m) => m.hint_ids.length > 1).length;
  const unverified = match.data?.unmatched.length ?? 0;
  const linked = rows.filter((m) => m.review === "linked").length;
  const back = () =>
    go(selection ? { kind: "hints", selection } : { kind: "folder" });
  const retry = () =>
    go(selection ? { kind: "match", selection } : { kind: "folder" });
  if (!entries.length || root.issue || root.overlap)
    return (
      <Card
        title={
          root.issue || root.overlap
            ? "请重新核对工作区"
            : linked
              ? "已有项目已关联"
              : selection
                ? "这个位置没有匹配的项目"
                : "没有找到可识别的项目"
        }
        close={cancel}
        footer={
          <>
            <Side onClick={cancel}>稍后再说</Side>
            <button
              type="button"
              className={s.link}
              onClick={() => go({ kind: "manual" })}
            >
              手动添加
            </button>
            <Primary onClick={retry}>重新选择</Primary>
          </>
        }
      >
        <p>
          {root.issue ||
            (root.overlap
              ? "该位置与其他工作区重叠，请到管理工作区核对。"
              : linked
                ? linked + " 个项目已经关联，未重复加入。"
                : "「" + root.name + "」里没有可以直接匹配的待选项目。")}
        </p>
        {unverified > 0 && (
          <p>
            另有 {unverified}{" "}
            条线索未核实位置。可以从工作区清单自行选择，不会按名字自动关联。
          </p>
        )}
        {!root.issue &&
          !root.overlap &&
          selection &&
          root.entries.some((e) => e.state === "pending") && (
            <Option
              label="从此工作区选择"
              detail="检查未加入的项目"
              action={() =>
                go({ kind: "choices", root, newWorkspace: props.newWorkspace })
              }
            />
          )}
        <Option
          label="管理工作区"
          detail="查看已关联、待核对和已忽略的项目"
          action={() => go({ kind: "manage" })}
        />
        <div className={s.callout}>
          <strong>请选择项目所在的文件夹</strong>
          <small>
            选择有源文件的项目，或多个项目共同的上层目录。无需提供 PRD。
          </small>
        </div>
        <p className={base.hint}>没有加入新项目，也没有更改已有进度。</p>
      </Card>
    );
  return (
    <ConfirmWorkspace
      {...props}
      entries={entries}
      merged={sameFolder}
      unmatched={unverified}
      linked={linked}
      back={back}
      restart={retry}
    />
  );
}

function ConfirmWorkspace({
  root,
  selection,
  fresh,
  newWorkspace,
  entries,
  merged,
  unmatched,
  linked,
  back,
  restart,
  cancel,
  complete,
  go,
}: ReviewProps & {
  entries: ChoiceRoot["entries"];
  merged: number;
  unmatched: number;
  linked: number;
  back: () => void;
  restart: () => void;
}) {
  const [ids, set] = useState<string[]>(() =>
    selection ? entries.filter((e) => eligible(root, e)).map((e) => e.id) : [],
  );
  const [q, search] = useState("");
  const [saved, receipt] = useState<number>();
  const [daily, enable] = useState(!!newWorkspace && !root.automatic && !fresh);
  const [at, setTime] = useState("09:00");
  const action = useAction();
  const term = q.normalize("NFKC").trim().toLowerCase();
  const shown = entries.filter((row) =>
    [row.name, row.parent_name].some((t) =>
      t.normalize("NFKC").toLowerCase().includes(term),
    ),
  );
  const visible = shown
    .filter((row) => eligible(root, row))
    .map((row) => row.id);
  const blocked = entries.some((row) => !eligible(root, row));
  const hidden = ids.filter((id) => !visible.includes(id)).length;
  const limit = 128;
  function toggle(keys: string[]) {
    if (ids.length >= limit && keys.some((k) => ids.includes(k)))
      set(ids.filter((k) => !keys.includes(k)));
    else set(toggleBatch(ids, keys));
  }
  function submit() {
    if (!ids.length) return;
    void action.submit(
      () => followProjects(root, ids, daily ? at : null),
      (added) => {
        if (entries.length > limit) receipt(added.length);
        else complete();
      },
    );
  }
  if (saved !== undefined)
    return (
      <Card
        title={"已加入 " + saved + " 个在研项目"}
        close={() => complete()}
        footer={
          <>
            <Side onClick={() => complete()}>返回在研项目</Side>
            <Primary
              onClick={() =>
                go({
                  kind: "pending",
                  earlier: true,
                  ids: entries
                    .filter((e) => !ids.includes(e.id))
                    .map((e) => e.id),
                })
              }
            >
              核对剩余项目
            </Primary>
          </>
        }
      >
        <p>
          「<bdi>{root.name}</bdi>」本次清单共 {entries.length} 项。其余{" "}
          {entries.length - saved} 项未加入，不会自动跟进。
        </p>
      </Card>
    );
  return (
    <Card
      title={
        selection ? "核对在研项目" : fresh ? "核对待选项目" : "选择在研项目"
      }
      close={cancel}
      op={action}
      recheck={restart}
      footer={
        <>
          <Side onClick={back}>{selection ? "返回勾选" : "更换工作区"}</Side>
          <Primary
            disabled={
              !ids.length || (daily && !timeOfDay.safeParse(at).success)
            }
            onClick={submit}
          >
            确认加入在研
          </Primary>
        </>
      }
    >
      <p>
        在「<bdi>{root.name}</bdi>」中核对到 {entries.length}{" "}
        个项目。只加入你勾选的项目。
      </p>
      {fresh && entries.length > 1 && (
        <p className={base.hint}>
          想忽略单个项目？
          <button
            className={s.link}
            type="button"
            disabled={action.disabled}
            onClick={() => go({ kind: "manage" })}
          >
            逐项核对 ›
          </button>
        </p>
      )}
      {!!merged && (
        <p className={s.callout}>
          {merged} 个项目由多个应用指向同一文件夹，每个只加入一次。
        </p>
      )}
      {!!unmatched && (
        <p className={base.hint}>
          {unmatched} 条线索未匹配位置，不会按名字加入。
          <button
            type="button"
            className={s.link}
            disabled={action.disabled}
            onClick={restart}
          >
            换一个工作区 ›
          </button>
        </p>
      )}
      {!!linked && (
        <p className={base.hint}>{linked} 个项目已经关联，保留原跟进状态。</p>
      )}
      {entries.length > 6 && (
        <SearchRows value={q} change={search} what="搜索项目或所在目录" />
      )}
      <CheckAll
        ids={ids}
        visible={visible}
        busy={action.disabled}
        toggle={() => toggle(visible)}
      />
      <div className={s.rows} key={q} role="group" aria-label="待确认项目">
        {shown.map((row) => {
          const allow = eligible(root, row),
            checked = ids.includes(row.id);
          return (
            <label className={s.row} key={row.id}>
              <input
                type="checkbox"
                disabled={
                  !allow || action.disabled || (!checked && ids.length >= limit)
                }
                checked={checked}
                onChange={() => toggle([row.id])}
              />
              <i aria-hidden className={s.folder} />
              <span className={s.name}>
                <bdi>{row.name}</bdi>
                {(root.name !== row.parent_name || !allow) && (
                  <small>
                    <bdi>{row.parent_name}</bdi>
                    {!allow && " · " + note(row.batch_block)}
                  </small>
                )}
              </span>
              <small>{row.source_count} 个源文件</small>
            </label>
          );
        })}
        {!shown.length && <p>没有符合条件的项目。</p>}
      </div>
      <div className={s.count} aria-live="polite">
        已选 <b>{ids.length}</b> 个项目
        {hidden > 0 && "（含筛选外 " + hidden + " 项）"}
        {entries.length > limit && " · 每批最多 128 项"}
        {!!ids.length && (
          <button
            disabled={action.disabled}
            type="button"
            onClick={() => set([])}
          >
            清空选择
          </button>
        )}
      </div>
      {blocked && (
        <button
          type="button"
          disabled={action.disabled}
          className={base.text}
          onClick={() => go({ kind: "manage" })}
        >
          单独核对不能批选的项目 ›
        </button>
      )}
      {root.automatic ? (
        <p className={base.hint}>
          保留已有检查计划。可在工作区名称旁点「调整」。
        </p>
      ) : (
        <CheckTime
          on={daily}
          at={at}
          enable={enable}
          setTime={setTime}
          busy={action.disabled}
        />
      )}
      {selection && (
        <p className={base.hint}>
          进度文件可另行指定，阶段、下一步和期限由你确认。
        </p>
      )}
    </Card>
  );
}

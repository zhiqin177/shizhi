"use client";
import { useState } from "react";
import { getChoices, eligible } from "@/lib/project-choices";
import { followProjects } from "@/lib/project-daily";
import { reviewCandidate } from "@/lib/project-index";
import { ProjectDiscoveryDialog } from "../project-discovery";
import { useAction, useRead } from "../use-work";
import { ReadState } from "../work";
import {
  Card,
  Option,
  Side,
  Primary,
  when,
  type ProjectStart,
  type Controls,
  type Step,
} from "./common";
import { Recognize, HintList } from "./hints";
import { FolderChoices, Workspace } from "./workspace";
import { Manual, Schedule, ProgressFile, CheckChange } from "./details";
import s from "./start.module.css";
export type { ProjectStart };

function Add({ go, cancel }: Controls) {
  return (
    <Card
      title="添加项目"
      close={cancel}
      footer={
        <>
          <Side onClick={cancel}>返回</Side>
          <button
            type="button"
            className={s.link}
            onClick={() => go({ kind: "manual" })}
          >
            手动添加
          </button>
        </>
      }
    >
      <p>已授权的应用可以直接识别项目，也可以从工作区查找。</p>
      <Option
        label="从应用识别"
        detail="勾选要跟进的项目，位置明确、核验通过后直接加入。"
        action={() => go({ kind: "apps" })}
      />
      <Option
        label="重新检查工作区"
        history
        detail="查找未加入的项目，不修改原有进度。"
        action={() => go({ kind: "refresh" })}
      />
      <Option
        label="选择其他工作区"
        detail="选一个上层文件夹，批量识别项目。"
        action={() => go({ kind: "folder" })}
      />
      <button
        type="button"
        className={s.link}
        onClick={() => go({ kind: "manage" })}
      >
        管理工作区与已忽略的项目 ›
      </button>
    </Card>
  );
}

function Pending({
  go,
  ids,
  earlier,
  cancel,
  complete,
}: Controls & { ids: string[]; earlier?: boolean }) {
  const current = useRead("project-start:new", getChoices);
  const op = useAction();
  const [now] = useState(() => Date.now());
  const requested = new Set(ids);
  const all =
    current.data?.roots.flatMap((root) =>
      root.entries
        .filter((r) => r.state === "pending" && requested.has(r.id))
        .map((item) => ({ root, item })),
    ) ?? [];
  const manage = () => go({ kind: "manage" });
  if (!current.data || !all.length)
    return (
      <Card
        title="待核对项目"
        close={cancel}
        footer={
          <>
            <Side onClick={cancel}>稍后再说</Side>
            <Primary onClick={manage}>管理工作区</Primary>
          </>
        }
      >
        {!current.data ? (
          <ReadState error={current.error} reload={current.reload} />
        ) : (
          <p>这些项目已处理或当前不可用，请重新核对工作区。</p>
        )}
      </Card>
    );
  if (all.length === 1) {
    const { root, item } = all[0];
    const allowed = eligible(root, item);
    return (
      <Card
        title={!earlier ? "发现 1 个新项目" : "1 个项目待核对"}
        close={cancel}
        op={op}
        recheck={() => complete()}
        footer={
          <>
            <Side onClick={cancel}>稍后再说</Side>
            <button
              type="button"
              className={s.link}
              onClick={() =>
                void op.submit(
                  () => reviewCandidate(root, item.id, { action: "ignore" }),
                  () => complete(),
                )
              }
            >
              不再提醒
            </button>
            {allowed ? (
              <Primary
                onClick={() =>
                  void op.submit(
                    () => followProjects(root, [item.id], null),
                    () => complete(),
                  )
                }
              >
                加入在研
              </Primary>
            ) : (
              <Primary onClick={manage}>单独核对</Primary>
            )}
          </>
        }
      >
        <p>
          「<bdi>{root.name}</bdi>」中
          {!earlier ? "发现了新的" : "还留有未确认的"}
          项目文件夹。是否加入在研，由你决定。
        </p>
        <div className={s.callout}>
          <strong>{item.name}</strong>
          <small>
            {item.source_count} 个非空源文件 · {when(item.latest_at, now)} 更新
          </small>
        </div>
        <p>
          {allowed
            ? "保留原工作区检查计划，读取进度文件需单独指定。"
            : "项目证据较弱、存在相似项目或位置需要核实，请先单独核对。"}
        </p>
      </Card>
    );
  }
  const groups = current.data.roots
    .map((root) => ({
      root,
      items: all.filter((t) => t.root.id === root.id).map((t) => t.item.id),
    }))
    .filter((g) => g.items.length);
  if (groups.length === 1)
    return (
      <FolderChoices
        key={groups[0].root.id}
        root={groups[0].root}
        fresh={groups[0].items}
        {...{ go, cancel, complete, connect: manage }}
      />
    );
  return (
    <Card
      title={!earlier ? "发现 " + all.length + " 个新项目" : "核对待选项目"}
      close={cancel}
      footer={
        <>
          <Side onClick={cancel}>稍后再说</Side>
          <Primary onClick={manage}>逐项核对</Primary>
        </>
      }
    >
      <p>先选择工作区，再勾选要跟进的项目。</p>
      {groups.map((g) => (
        <Option
          key={g.root.id}
          label={g.root.name}
          detail={g.items.length + " 个项目"}
          action={() => go({ kind: "choices", root: g.root, fresh: g.items })}
        />
      ))}
    </Card>
  );
}

export function ProjectSetup({
  start,
  complete,
  cancel,
  connect,
}: { start: ProjectStart } & Omit<Controls, "go">) {
  const [step, go] = useState<Step>(start);
  const controls = { go, complete, cancel, connect };
  switch (step.kind) {
    case "add":
      return <Add {...controls} />;
    case "apps":
      return <Recognize {...controls} />;
    case "hints":
      return <HintList {...controls} selection={step.selection} />;
    case "match":
      return <Workspace {...controls} selection={step.selection} />;
    case "folder":
    case "refresh":
      return <Workspace {...controls} refresh={step.kind === "refresh"} />;
    case "choices":
      return (
        <FolderChoices
          key={step.root.id + (step.selection ? ":match" : ":directory")}
          {...controls}
          root={step.root}
          newWorkspace={step.newWorkspace}
          fresh={step.fresh}
          selection={step.selection}
        />
      );
    case "manual":
      return <Manual {...controls} initialName={step.name} />;
    case "pending":
      return <Pending {...controls} ids={step.ids} earlier={step.earlier} />;
    case "schedule":
      return <Schedule {...controls} root={step.root} />;
    case "progress":
      return <ProgressFile {...controls} project={step.project} />;
    case "changes":
      return <CheckChange {...controls} project={step.project} />;
    case "manage":
      return (
        <ProjectDiscoveryDialog
          pendingOnly={false}
          recognize={() => go({ kind: "apps" })}
          close={(_, id) => complete(id)}
        />
      );
  }
}

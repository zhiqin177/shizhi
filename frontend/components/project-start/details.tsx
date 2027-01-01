import { useState } from "react";
import { stamp } from "@/lib/calendar";
import { route } from "@/lib/reading-navigation";
import {
  decideProject,
  getTimeline,
  type Summary,
} from "@/lib/project-reading";
import {
  chooseManualFolder,
  confirmManualFolder,
  forgetManualFolder,
  saveCandidate,
  type FolderPreview,
  grantProgress,
  pickProgress,
  setDaily,
  timeOfDay,
  type DailyPlan,
} from "@/lib/project-daily";
import { useAction, useRead } from "../use-work";
import { ReadState } from "../work";
import base from "../first-use.module.css";
import s from "./start.module.css";
import {
  Card,
  Option,
  Primary,
  Side,
  CheckTime,
  type Controls,
} from "./common";

export function Manual({
  complete,
  cancel,
  initialName = "",
}: Controls & { initialName?: string }) {
  const [name, edit] = useState(initialName);
  const [preview, show] = useState<FolderPreview>();
  const [candidate, saved] = useState<string>();
  const action = useAction();
  function discard() {
    // A closed window cannot grant anything. The service also expires the
    // receipt independently if this cancellation cannot reach it.
    if (preview) void forgetManualFolder(preview.id).catch(() => undefined);
  }
  function leave() {
    discard();
    cancel();
  }
  function back() {
    discard();
    action.clear();
    show(undefined);
  }
  function candidateOnly() {
    if (!name.trim()) return;
    discard();
    show(undefined);
    void action.submit(
      () => saveCandidate(name),
      (item) => saved(item.id),
    );
  }
  if (candidate)
    return (
      <Card
        title="已存为候选"
        close={() => complete()}
        footer={
          <>
            <Side onClick={() => complete()}>稍后再说</Side>
            <Primary onClick={() => complete(candidate)}>现在核对</Primary>
          </>
        }
      >
        <p>
          「<bdi>{name.trim()}</bdi>
          」还没有关联项目文件夹，暂不计入在研。你可以在项目详情中核验文件夹，再确认跟进。
        </p>
      </Card>
    );
  if (preview) {
    const weak = preview.strength === "weak";
    return (
      <Card
        title="核对项目文件夹"
        close={leave}
        op={action}
        recheck={action.error?.code === "stale" ? () => complete() : back}
        footer={
          <>
            <Side onClick={back}>上一步</Side>
            {weak ? (
              <Primary onClick={candidateOnly}>仅加入候选</Primary>
            ) : action.error ? (
              <Primary onClick={back}>重新选择文件夹</Primary>
            ) : (
              <Primary
                onClick={() =>
                  void action.submit(
                    () => confirmManualFolder(preview),
                    () => complete(),
                  )
                }
              >
                确认加入在研
              </Primary>
            )}
          </>
        }
      >
        <p>
          已选「<bdi>{preview.folder}</bdi>」，找到 {preview.source_count}{" "}
          个非空源文件。
        </p>
        <div className={s.callout}>
          <strong>
            <bdi>{preview.name}</bdi>
          </strong>
          <small>
            {weak
              ? "仅有单个根目录脚本。先存为候选，之后再单独核对。"
              : "只绑定这个项目，不会自动读取同级文件夹。"}
          </small>
        </div>
        <p className={base.hint}>
          {weak
            ? "候选不计入在研，本次文件夹不会被绑定。"
            : "后续可在「添加项目」里选择上层工作区。"}
        </p>
      </Card>
    );
  }
  return (
    <Card
      title="手动添加项目"
      close={cancel}
      op={action}
      recheck={() => complete()}
      footer={
        <>
          <Side onClick={cancel}>取消</Side>
          <Primary disabled={!name.trim()} onClick={candidateOnly}>
            仅加入候选
          </Primary>
        </>
      }
    >
      <p>
        {initialName
          ? "只需为这个项目补充位置，其他项目不会重复导入。"
          : "输入项目名称，再选它的文件夹。"}
      </p>
      <label className={s.field + " " + s.projectName}>
        项目名称
        <input
          data-initial
          value={name}
          autoComplete="off"
          maxLength={100}
          placeholder="填写项目名称"
          disabled={action.disabled}
          onChange={(e) => edit(e.target.value)}
        />
      </label>
      <Option
        label="选择项目文件夹"
        detail="只核对源文件信息，确认后才加入在研"
        action={() => void action.submit(() => chooseManualFolder(name), show)}
        disabled={action.disabled || !name.trim()}
      />
      <p className={base.hint}>
        暂时没有文件夹，也可以先存为候选，之后再核对。
      </p>
    </Card>
  );
}

export function Schedule({
  root,
  complete,
  cancel,
}: Controls & { root: DailyPlan & { name: string } }) {
  const [enabled, toggle] = useState(root.mode === "daily");
  const [time, set] = useState(root.at ?? "09:00");
  const action = useAction();
  const current = enabled ? time : null;
  const changed = root.at !== current || root.mode === "interval";
  return (
    <Card
      title="工作区检查"
      close={cancel}
      op={action}
      recheck={() => complete()}
      footer={
        <>
          <Side onClick={cancel}>取消</Side>
          <Primary
            disabled={
              !changed || (enabled && !timeOfDay.safeParse(time).success)
            }
            onClick={() =>
              void action.submit(
                () => setDaily(root, current),
                () => complete(),
              )
            }
          >
            {enabled ? "保存" : root.mode === "manual" ? "保存" : "暂停检查"}
          </Primary>
        </>
      }
    >
      <p>
        只检查「<bdi>{root.name}</bdi>」中的项目和源码活动。进度文件的计划可在
        <a href={route("sources")}>资料来源</a>中管理。
      </p>
      {root.mode === "interval" && (
        <p className={s.callout}>
          当前每 30 分钟检查。开启每日检查会替换间隔计划。取消则保留原计划。
        </p>
      )}
      <CheckTime
        on={enabled}
        at={time}
        enable={toggle}
        setTime={set}
        busy={action.disabled}
      />
      {!enabled && (
        <p className={base.hint}>暂停后只允许手动检查，保留项目和进度记录。</p>
      )}
    </Card>
  );
}

export function ProgressFile({
  project: p,
  cancel,
  complete,
}: Controls & { project: Summary }) {
  const [location, set] = useState("");
  const [time, update] = useState("09:00");
  const [next, record] = useState<number>();
  const action = useAction();
  const pick = () =>
    void action.submit(pickProgress, (reply) => set(reply.location));
  if (next !== undefined)
    return (
      <Card
        title="已安排每日检查"
        close={() => complete()}
        footer={<Primary onClick={() => complete()}>返回在研项目</Primary>}
      >
        <p>
          每天 {time} 核对「<bdi>{p.name}</bdi>」的进度文件。下次检查为{" "}
          {stamp(next)}（北京时间）。
        </p>
        <div className={s.callout}>
          <strong>变更需要你确认</strong>
          <small>文件时间不能证明项目完成。不会自动改写下一步或截止日。</small>
        </div>
      </Card>
    );
  return location ? (
    <Card
      title="核对进度来源"
      close={cancel}
      op={action}
      recheck={() => complete()}
      footer={
        <>
          <Side
            onClick={() => {
              action.clear();
              set("");
            }}
          >
            上一步
          </Side>
          <Primary
            disabled={!timeOfDay.safeParse(time).success}
            onClick={() =>
              void action.submit(() => grantProgress(p, location, time), record)
            }
          >
            确认并每天检查
          </Primary>
        </>
      }
    >
      <p>仅允许读取这一份进度文件。发现变化后会先请你核对。</p>
      <div className={s.callout}>
        <strong>
          <bdi>{p.name}</bdi> / <bdi>{location.split("/").at(-1)}</bdi>
        </strong>
        <small>
          <bdi>{location}</bdi>
        </small>
      </div>
      <label className={s.field}>
        每天检查时间（北京）
        <input
          className={s.time}
          type="time"
          disabled={action.disabled}
          value={time}
          onChange={(e) => update(e.target.value)}
        />
      </label>
      <p className={base.hint}>
        这是独立的文件授权，可在「设置 · 资料来源」暂停。
      </p>
    </Card>
  ) : (
    <Card
      title="给项目添加进度来源"
      close={cancel}
      op={action}
      recheck={() => complete()}
      footer={
        <>
          <Side onClick={cancel}>取消</Side>
          <Primary onClick={pick}>选择文件</Primary>
        </>
      }
    >
      <p>只读取你指定的进度文件，核对阶段、下一步和截止日期。</p>
      <div className={s.field}>
        项目{" "}
        <strong>
          <bdi>{p.name}</bdi>
        </strong>
      </div>
      <Option
        label="选择进度文件"
        detail="支持 .md、.txt 或 .json 文件。"
        action={pick}
        disabled={action.disabled}
      />
      <p className={base.hint}>代码变化只表示有活动，不会改变已确认的进度。</p>
    </Card>
  );
}

// Offer a quick comparison only when a single, unambiguous stage change is
// awaiting review. The existing detailed editor handles conflicts, dates,
// partial edits and grouped proposals with their own version guards.
export function CheckChange({
  project: p,
  complete,
  cancel,
}: Controls & { project: Summary }) {
  const { data, error, reload } = useRead(
    "project-start:change:" + p.id,
    (signal) => getTimeline(p.id, signal),
  );
  const action = useAction();
  const proposal = data?.changes[0];
  const detail = () => complete(p.id);
  if (
    !data ||
    data.changes.length !== 1 ||
    !proposal ||
    Object.keys(proposal.fields).length !== 1 ||
    proposal.fields.stage === undefined ||
    data.project.state !== "active" ||
    proposal.state !== "pending" ||
    !proposal.evidence.length
  )
    return (
      <Card
        title="核对项目变化"
        close={cancel}
        footer={
          <>
            <Side onClick={cancel}>稍后再说</Side>
            <Primary onClick={detail}>查看项目详情</Primary>
          </>
        }
      >
        {!data ? (
          <ReadState error={error} reload={reload} />
        ) : (
          <p>
            {data.changes.length
              ? "请在详情中逐项核对资料和变更，进度和截止日分开确认。"
              : "已没有待核对的变化。"}
          </p>
        )}
      </Card>
    );
  function decide(kind: "accept" | "ignore") {
    if (!data || !proposal) return;
    void action.submit(
      () =>
        decideProject(data, {
          action: kind,
          scope: "progress",
          change_id: proposal.id,
        }),
      () => complete(),
    );
  }
  return (
    <Card
      title={"核对「" + data.project.name + "」的阶段"}
      close={cancel}
      op={action}
      recheck={detail}
      footer={
        <>
          <Side onClick={cancel}>稍后再说</Side>
          <button
            type="button"
            className={s.link}
            onClick={() => decide("ignore")}
          >
            保留原值
          </button>
          <Primary onClick={() => decide("accept")}>确认新阶段</Primary>
        </>
      }
    >
      {proposal.evidence.map((ev, i) => (
        <p key={i}>
          来自「<bdi>{ev.label}</bdi>」，{stamp(ev.observed_at)} 更新。
        </p>
      ))}
      <div className={s.callout}>
        <div className={s.field}>
          已确认 <bdi>{data.project.stage || "未提供"}</bdi>
        </div>
        <div className={s.field}>
          建议阶段{" "}
          <strong>
            <bdi>{proposal.fields.stage || "清空阶段"}</bdi>
          </strong>
        </div>
      </div>
      <p className={base.hint}>
        只更新项目阶段，不改下一步和截止日。保留原值也会留下核对记录。
      </p>
      <button
        className={base.text}
        type="button"
        disabled={action.disabled}
        onClick={detail}
      >
        查看全部依据 ›
      </button>
    </Card>
  );
}

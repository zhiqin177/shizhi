"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Steps, modelSteps } from "./steps";
import { explain, ReadError } from "@/lib/client";
import {
  type Task,
  type Settings,
  byId,
  canSend,
  isMetered,
  pending,
  read,
  settings,
  task,
  write,
  sameId,
} from "@/lib/operations";
import {
  blockedBeforeSend,
  categoryNames,
  readableError,
  serviceState,
} from "@/lib/model";
import { stamp } from "@/lib/today";
import { Heading, ReadState, ActionError, Workspace, PollNotice } from "./work";
import { useRead, useAction, usePolling, useWorkspace } from "./use-work";
import { ArrowsClockwise, CaretRight, ShieldCheck } from "./icons";

function Materials({ job }: { job: Task }) {
  return (
    <section className="work-panel">
      <h2>
        {job.purpose === "connection"
          ? "固定测试句"
          : job.state === "local"
            ? "本机摘录"
            : job.state === "waiting"
              ? "待核对材料"
              : "本次材料"}{" "}
        · {job.materials.length} 条
      </h2>
      {!job.materials.length && <p>没有可使用的材料。未发起模型调用。</p>}
      {job.materials.map((m) => (
        <div className="task-material" key={m.ref}>
          <div className="work-meta">
            <span className="work-badge">{m.ref}</span>
            {job.purpose === "connection"
              ? "连接测试"
              : categoryNames[m.category]}
          </div>
          <p>{m.text}</p>
        </div>
      ))}
      {!!job.skipped.length && (
        <div className="skips">
          <h3>跳过了 {job.skipped.length} 条</h3>
          {job.skipped.map((s, i) => (
            <p key={i}>{s}</p>
          ))}
        </div>
      )}
    </section>
  );
}
function Summary({ job }: { job: Task }) {
  return (
    <section className="work-panel task-points">
      <h2>{job.purpose === "connection" ? "测试回应" : "模型摘要与出处"}</h2>
      {job.usage.structure === "omissions" && (
        <p className="work-note caution">
          返回的条目数或引用覆盖不完整。请逐条核对下方材料。
        </p>
      )}
      {job.summary?.items.map((point, i) => (
        <div className="point" key={i}>
          <p>{point.text}</p>
          {point.refs.map((ref, j) => (
            <details key={j}>
              <summary>出处 {ref}</summary>
              <p className="original">
                {job.materials.find((m) => m.ref === ref)?.text}
              </p>
            </details>
          ))}
        </div>
      ))}
    </section>
  );
}
function Cost({ job, cfg }: { job: Task; cfg: Settings }) {
  const { usage } = job;
  return (
    <section className="work-panel">
      <h2>处理范围</h2>
      <dl className="model-facts">
        <div>
          <dt>目标</dt>
          <dd>{job.target}</dd>
        </div>
        {job.model && (
          <div>
            <dt>模型</dt>
            <dd>{job.model}</dd>
          </div>
        )}
        <div>
          <dt>用途</dt>
          <dd>
            {job.purpose === "connection"
              ? "连接测试"
              : job.state === "local"
                ? "本机整理"
                : "虚构样例摘要"}
          </dd>
        </div>
        <div>
          <dt>费用</dt>
          <dd>
            {blockedBeforeSend(job)
              ? "未发送 · 额度未核实"
              : job.state === "local"
                ? "无模型费用"
                : isMetered(job.provider)
                  ? job.state === "waiting" && !cfg.metered_allowed
                    ? "按量未授权"
                    : "按量计费"
                  : "已有订阅额度"}
          </dd>
        </div>
        {job.state === "waiting" && (
          <div>
            <dt>预览到期</dt>
            <dd>{stamp(job.created_at + 1800000)}</dd>
          </div>
        )}
        {usage.attempted && (
          <>
            <div>
              <dt>耗时</dt>
              <dd>{(usage.elapsed_ms / 1000).toFixed(2)} 秒</dd>
            </div>
            <div>
              <dt>输入量</dt>
              <dd>
                {usage.input_tokens === null
                  ? "未返回"
                  : usage.input_tokens + " tokens"}
              </dd>
            </div>
            <div>
              <dt>输出量</dt>
              <dd>
                {usage.output_tokens === null
                  ? "未返回"
                  : usage.output_tokens + " tokens"}
              </dd>
            </div>
            <div>
              <dt>重试</dt>
              <dd>{usage.retries} 次</dd>
            </div>
          </>
        )}
      </dl>
      {job.state !== "waiting" && (
        <p className="quiet">
          这里显示本次保存的处理记录。打开和刷新不会再次调用模型。
        </p>
      )}
    </section>
  );
}

export async function confirmTask(
  original: Task,
  cfg: Settings,
  consent: boolean,
) {
  const { id } = original;
  const [current, latest] = await Promise.all([
    byId("jobs", id, task),
    read("settings", settings),
  ]);
  if (current.state !== "waiting") return current;
  if (
    cfg.revision !== latest.revision ||
    current.revision !== original.revision ||
    current.target !== original.target ||
    current.model !== original.model ||
    current.provider !== original.provider ||
    current.purpose !== original.purpose ||
    current.materials.length !== original.materials.length ||
    current.materials.some((item, index) => {
      const seen = original.materials[index];
      return (
        item.ref !== seen.ref ||
        item.category !== seen.category ||
        item.text !== seen.text
      );
    }) ||
    !canSend(current, latest, Date.now(), consent)
  )
    throw new ReadError("stale_preview", 409);
  try {
    const result = await write("jobs/" + id + "/confirm", task, "POST", {
      revision: original.revision,
      confirm: true,
      accept_metered: isMetered(original.provider) && consent,
    });
    return sameId(id, result);
  } catch (error) {
    const e = explain(error);
    if (
      e.status === 0 ||
      e.status >= 500 ||
      e.status === 409 ||
      e.code === "stale"
    ) {
      const record = await byId("jobs", id, task);
      if (record.state !== "waiting" || record.error) return record;
    }
    throw e;
  }
}
function JobView({ id }: { id: string }) {
  const { demo } = useWorkspace();
  const { data, error, reload, install } = useRead(id, async (s) => {
    const [job, cfg] = await Promise.all([
      byId("jobs", id, task, s),
      read("settings", settings, s),
    ]);
    return { job, cfg, now: Date.now() };
  });
  const op = useAction();
  const [consent, accept] = useState(false);
  const [expired, expire] = useState(false);
  const job = data?.job;
  const waiting = job?.state === "waiting";
  const active = !!job && pending(job.state);
  const poll = usePolling(
    active ? id : null,
    (s) => byId("jobs", id, task, s),
    (result) => {
      if (data) install({ ...data, job: result, now: Date.now() });
      return pending(result.state);
    },
  );
  const created = job?.created_at;
  useEffect(() => {
    if (!waiting || !created) return;
    const timer = setTimeout(
      () => expire(true),
      Math.max(0, created + 1800000 - Date.now()),
    );
    function refresh() {
      if (!document.hidden && !op.busy) {
        accept(false);
        reload();
      }
    }
    window.addEventListener("online", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("online", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [waiting, created, reload, op.busy]);
  if (!data || !job)
    return <ReadState error={error} back="models" reload={reload} />;
  const { cfg, now } = data;
  const connection = job.purpose === "connection";
  const unverified = blockedBeforeSend(job);
  const overdue =
    waiting &&
    (expired ||
      now >= job.created_at + 1800000 ||
      job.error?.code === "stale_preview");
  const metered = isMetered(job.provider);
  const permitted = canSend(job, cfg, now, consent) && !overdue && !demo;
  const review = waiting && !overdue && !demo && job.can_confirm;
  const title = connection
    ? "连接测试"
    : waiting
      ? "核对本次发送"
      : job.state === "local"
        ? "本机摘录"
        : active
          ? "正在整理材料"
          : job.state === "done"
            ? "摘要与出处"
            : "任务记录";
  const action = connection ? "确认本次连接测试" : "确认本次发送";
  return (
    <>
      <Heading
        title={title}
        overline={
          <>
            <span
              className={
                "work-badge" +
                (job.error || overdue || job.usage.structure === "omissions"
                  ? " warm"
                  : "")
              }
            >
              {overdue ? "预览已失效" : serviceState(job)}
            </span>
            虚构样例 · {stamp(job.created_at)}
          </>
        }
        subtitle={job.label}
      >
        <Link
          prefetch={false}
          className="outline-action"
          href="/models?tab=history"
        >
          {active ? "离开并查看近期任务" : "查看近期任务"}
        </Link>
      </Heading>
      {!connection && (
        <Steps
          label="本次处理步骤"
          steps={job.state === "local" ? ["选材料", "看本机摘录"] : modelSteps}
          current={job.state === "local" || waiting ? 1 : 2}
        />
      )}
      <div className="work-cols job-cols">
        <div className="work-stack">
          {active && (
            <div className="work-note" role="status">
              <ArrowsClockwise size={20} className="spin" />
              <div>
                {job.state === "queued" ? "已排队" : "正在处理"}
                。离开只停止当前页面的等待，任务仍由本机处理。可以回来查看同一条结果。
              </div>
            </div>
          )}
          <PollNotice poll={poll} />
          {job.error || overdue ? (
            <div
              className="work-note caution"
              role="status"
              data-outcome={job.state}
            >
              <div>
                {readableError(overdue ? "stale_preview" : job.error!.code)}{" "}
                {job.usage.attempted
                  ? "已尝试调用，请核对用量。"
                  : "未发起模型调用。"}
                {unverified && (
                  <div>
                    <p>
                      {connection
                        ? "请核实账号，再重新确认连接测试。"
                        : "已保留本机摘录。核实后请重新选择材料，系统不会自动发送。"}
                    </p>
                    <Link
                      prefetch={false}
                      className="text-link"
                      href="/models?tab=accounts"
                    >
                      核实账号与接口 <CaretRight aria-hidden />
                    </Link>
                  </div>
                )}
              </div>
            </div>
          ) : null}
          {waiting && !job.can_confirm && !job.error && !overdue && (
            <div className="work-note caution" role="status">
              {metered ? "当前未授权按量调用。" : "此预览不能发送。"}
              没有产生调用。
            </div>
          )}
          {overdue && (
            <Link prefetch={false} className="desk-cta" href="/models">
              重新选择材料
            </Link>
          )}
          {job.state === "done" && job.summary && <Summary job={job} />}
          <Materials job={job} />
          <ActionError error={op.error} />
          {review && (
            <section className="consent">
              <h2>只授权这一次</h2>
              <p>
                将向 <strong>{job.target}</strong> 发送上面{" "}
                {job.materials.length} 条
                {connection ? "固定测试材料" : "虚构摘录"}，使用 {job.model}
                。不会自动更换服务。
              </p>
              {metered ? (
                <label className="work-check">
                  <input
                    type="checkbox"
                    checked={consent}
                    onChange={(e) => accept(e.target.checked)}
                    disabled={op.busy || !cfg.metered_allowed}
                  />
                  <span>
                    同意本次按量收费
                    <small>实际费用以服务商账单为准。未勾选不会发送。</small>
                  </span>
                </label>
              ) : (
                <div className="work-line quiet">
                  <ShieldCheck size={17} />
                  仅使用已有订阅额度，不会自动购买。
                </div>
              )}
              <div className="work-actions">
                <button
                  className="work-button"
                  disabled={!permitted || op.disabled}
                  onClick={() =>
                    void op.submit(
                      () => confirmTask(job, cfg, consent),
                      (r) => install({ job: r, cfg, now: Date.now() }),
                    )
                  }
                >
                  {op.busy ? "正在核对并提交…" : action}
                </button>
                {!op.busy && (
                  <Link
                    prefetch={false}
                    className="outline-action"
                    href="/models"
                  >
                    暂不发送
                  </Link>
                )}
              </div>
            </section>
          )}
          {!active && !review && (
            <div className="work-actions">
              <Link
                prefetch={false}
                href={connection ? "/models?tab=accounts" : "/models"}
                className="outline-action"
              >
                {waiting || job.error ? "重新预览" : "重新选择材料"}
              </Link>
              {job.error && !unverified && (
                <Link
                  prefetch={false}
                  className="text-link"
                  href="/models?tab=accounts"
                >
                  核实账号与接口 <CaretRight />
                </Link>
              )}
            </div>
          )}
        </div>
        <aside className="work-stack" aria-label="本次任务设置">
          <Cost job={job} cfg={cfg} />
          <div className="work-aside">
            {connection
              ? "连接测试仅使用固定测试句，无业务材料。"
              : "材料来自预置虚构样例。个人原文、偏好、未确认变化和凭据均不会作为摘要材料发送。"}
          </div>
        </aside>
      </div>
    </>
  );
}
export function JobPage({ id }: { id: string }) {
  return (
    <Workspace section="models" child="任务详情">
      <JobView key={id} id={id} />
    </Workspace>
  );
}

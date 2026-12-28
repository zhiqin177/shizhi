"use client";
import { useEffect, useRef, useState } from "react";
import * as api from "@/lib/skill-delivery";
import { ReadError } from "@/lib/client";
import s from "./reading-settings.module.css";
import { useWorkspace } from "./use-work";
import v from "./delivery.module.css";

const roles = {
  specialist: "Grok Bot 资料研究专员",
  coordinator: "指定统筹",
  orca: "Orca 项目巡查",
};
const labels = { draft: "草稿", queued: "等待签收", received: "已签收" };

export function Handoff({ scope }: { scope: api.Scope }) {
  const { demo } = useWorkspace();
  const [offset, page] = useState(0);
  const [boxes, set] = useState<api.Recipient[]>();
  const [selected, select] = useState("");
  const [rows, list] = useState<api.Task[]>([]);
  const [view, open] = useState<api.Delivery>();
  const [next, show] = useState<{ part: api.Piece; count: number }>();
  const [busy, lock] = useState(false);
  const [notice, notify] = useState("");
  const [attested, attest] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  const project = scope.project;
  const recipient = boxes?.[Number(selected)];
  if (demo || scope.skill === "research-recall") return null;

  function run(work: (signal: AbortSignal) => Promise<void>) {
    if (controller.current) return;
    const ctl = new AbortController();
    controller.current = ctl;
    lock(true);
    notify("");
    void work(ctl.signal)
      .catch((error) => {
        if (ctl.signal.aborted) return;
        open(undefined);
        show(undefined);
        notify(
          error instanceof ReadError && [403, 404, 409].includes(error.status)
            ? "请重新核对版本、项目和本机收件端授权。可刷新任务状态。"
            : "未能核对交接结果，请先刷新记录，勿重复投递。",
        );
      })
      .finally(() => {
        if (!ctl.signal.aborted) {
          controller.current = null;
          lock(false);
        }
      });
  }
  async function refresh(signal: AbortSignal, start = 0) {
    const [all, tasks] = await Promise.all([
      api.receivers(signal),
      api.list(start, signal),
    ]);
    signal.throwIfAborted();
    set(all.filter((r) => api.permitted(scope, r)));
    select("");
    list(tasks);
    page(start);
    attest(false);
    open(undefined);
    show(undefined);
  }
  async function inspect(view: api.Delivery, signal: AbortSignal) {
    signal.throwIfAborted();
    open(view);
    show(undefined);
    if (view.state !== "received") return;
    const ids = await api.pending(view, signal);
    if (!ids.length) {
      notify("暂时没有待核对的回报。");
      return;
    }
    const part = await api.inspect(view, ids[0], signal);
    signal.throwIfAborted();
    show({ part, count: ids.length });
  }
  function approve() {
    if (
      !view ||
      !view.binding ||
      !window.confirm(
        "将这里显示的完整指令交给已指定的本机收件端 " +
          view.target +
          "？对方签收后，撤销无法收回已读内容。",
      )
    )
      return;
    run(async (signal) => {
      const queued = await api.queue(view, signal);
      await refresh(signal);
      await inspect(queued, signal);
    });
  }
  function review(row: api.Piece, keep: boolean) {
    if (
      !view ||
      !window.confirm(
        keep
          ? "将核对过的这一片记入任务回报？不修改项目。"
          : "忽略这一片并丢弃待审文字？原始资料不会被修改。",
      )
    )
      return;
    run(async (signal) => {
      const result = await api.review(row, keep, signal);
      await inspect(view, signal);
      if ("removed" in result) notify("已忽略这一片。");
      else if (result.progress?.conflicts)
        notify("本片与已有回报有冲突，未覆盖旧回报。");
      else if (result.progress?.complete) notify("本项回报已齐。未修改项目。");
      else
        notify(
          result.duplicate ? "已核对过这一片。" : "已保留回报，尚未收齐。",
        );
    });
  }
  const visible = rows.filter(
    (r) =>
      r.skill === scope.skill &&
      r.target &&
      (!project || r.project_id === project.id),
  );
  return (
    <section className={v.panel}>
      <div className={v.header}>
        <strong>本机任务交接</strong>
        <button
          type="button"
          disabled={busy}
          onClick={() => run((signal) => refresh(signal))}
        >
          {boxes ? "刷新任务" : "选择收件端或查看回报"}
        </button>
      </div>
      {boxes && (
        <>
          <p>
            只交给你单独安装的本机收件端。签收表示对方已读取任务，外部研究结果需要另行核对。
          </p>
          {boxes.length ? (
            <>
              <label className="rd-form">
                本次收件端
                <select
                  value={selected}
                  disabled={busy}
                  onChange={(e) => {
                    select(e.target.value);
                    open(undefined);
                    show(undefined);
                    attest(false);
                  }}
                >
                  <option value="">请核对角色和名称</option>
                  {boxes.map((box, i) => (
                    <option key={i} value={i}>
                      {roles[box.role]} · {box.target}
                    </option>
                  ))}
                </select>
              </label>
              {!!selected && (
                <>
                  <label className={s.attest}>
                    <input
                      type="checkbox"
                      disabled={busy}
                      checked={attested}
                      onChange={(e) => attest(e.target.checked)}
                    />
                    {project
                      ? "只允许巡查指定项目「" + project.name + "」"
                      : "我已确认全部内容仅含公开资料，收件端正确"}
                  </label>
                  <button
                    type="button"
                    disabled={!attested || busy}
                    onClick={() =>
                      run(async (signal) => {
                        if (!recipient || !selected || !attested) return;
                        const created = await api.draft(
                          scope,
                          recipient,
                          signal,
                        );
                        await refresh(signal);
                        await inspect(created, signal);
                      })
                    }
                  >
                    保存交接草稿并核对全文
                  </button>
                </>
              )}
            </>
          ) : (
            <p>没有匹配的本机收件端。可使用上方指令手动交接。</p>
          )}

          {view && (
            <article className={v.review}>
              <strong>
                {labels[view.state]} · {roles[view.role]} · {view.target}
              </strong>
              <p className={v.text}>{view.instruction}</p>
              <p>{view.notice}</p>
              {view.binding && view.state === "draft" && (
                <button
                  className={s.primary}
                  disabled={busy}
                  type="button"
                  onClick={approve}
                >
                  确认交给此收件端
                </button>
              )}
              {next && (
                <>
                  <h4>
                    待核对 {next.count}
                    {next.count === 100 ? " 条以上" : " 条"} · 第{" "}
                    {next.part.part} / {next.part.total ?? "总数待定"} 片
                  </h4>
                  <blockquote className={v.text}>{next.part.quote}</blockquote>
                  <p>出处 · {next.part.locator}</p>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => review(next.part, false)}
                  >
                    忽略这一片
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => review(next.part, true)}
                  >
                    确认记入回报
                  </button>
                </>
              )}
            </article>
          )}
          <h4>本类别的交接记录{project ? " · " + project.name : ""}</h4>
          {!visible.length && <p>这一页暂无对应任务。</p>}
          {visible.map((r) => (
            <div className={v.row} key={r.id}>
              <small>
                {roles[r.role]} · {r.target} · {r.id.slice(0, 8)}
              </small>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  run(async (signal) =>
                    inspect(await api.open(r, signal), signal),
                  )
                }
              >
                {r.state === "draft" ? "核对草稿" : "查看签收与回报"}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  if (
                    window.confirm(
                      "撤销此任务并停止接收后续回报？已被签收的内容无法取回。",
                    )
                  )
                    run(async (signal) => {
                      await api.revoke(r, signal);
                      await refresh(signal);
                      notify("任务已撤销。");
                    });
                }}
              >
                撤销
              </button>
            </div>
          ))}
          {(offset > 0 || rows.length === 50) && (
            <div className={v.row}>
              <button
                type="button"
                disabled={busy || offset === 0}
                onClick={() => run((signal) => refresh(signal, offset - 50))}
              >
                上一页
              </button>
              <small>任务总表第 {offset / 50 + 1} 页</small>
              <button
                type="button"
                disabled={busy || rows.length < 50}
                onClick={() => run((signal) => refresh(signal, offset + 50))}
              >
                下一页
              </button>
            </div>
          )}
        </>
      )}
      {(busy || notice) && <p role="status">{busy ? "核对中…" : notice}</p>}
    </section>
  );
}

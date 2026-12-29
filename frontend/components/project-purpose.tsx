import { useEffect, useState } from "react";
import { stamp } from "@/lib/calendar";
import type { Summary } from "@/lib/project-reading";
import {
  cancelPurpose,
  confirmPurpose,
  previewPurpose,
  readPurpose,
  type PurposePlan,
  type PurposeResult,
} from "@/lib/project-purpose";
import { useAction, usePolling, useWorkspace } from "./use-work";
import { PollNotice } from "./work";

const names = { chatgpt: "ChatGPT", deepseek: "DeepSeek", api: "自填 API" };

export function ProjectPurpose({
  project,
  disabled,
  fill,
}: {
  project: Summary;
  disabled: boolean;
  fill: (value: string) => void;
}) {
  const { demo } = useWorkspace();
  const [open, show] = useState(false);
  // This input never inherits the existing intro, project history or folder metadata.
  const [brief, setBrief] = useState("");
  const [plan, setPlan] = useState<PurposePlan>();
  const [approved, approve] = useState(false);
  const [paid, accept] = useState(false);
  const [expired, expire] = useState(false);
  const [sent, mark] = useState(false);
  const [checking, check] = useState(false);
  const [result, setResult] = useState<PurposeResult>();
  const op = useAction();
  const polling = result?.status === "pending" || (checking && !result);
  const poll = usePolling(
    polling && plan && !op.busy ? plan.id : null,
    (signal) => readPurpose(project, plan!, signal),
    (next) => {
      setResult(next);
      return next.status === "pending";
    },
  );
  useEffect(() => {
    if (!plan || sent) return;
    const timer = setTimeout(
      () => expire(true),
      Math.max(0, plan.expires_at - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [plan, sent]);

  function reset() {
    setPlan(undefined);
    setResult(undefined);
    mark(false);
    check(false);
    approve(false);
    accept(false);
    expire(false);
    op.clear();
  }
  function confirm() {
    if (
      !plan ||
      sent ||
      expired ||
      !approved ||
      paid !== plan.metered ||
      op.disabled
    )
      return;
    // Even an ambiguous reply consumes this confirmation. Recovery can only read the same ticket.
    mark(true);
    void op.submit(
      () => confirmPurpose(project, plan, approved, paid),
      setResult,
    );
  }
  const locked = disabled || op.disabled;
  if (demo || project.folder_check?.state !== "verified") return null;
  if (!open)
    return (
      <button
        type="button"
        className="text-link"
        disabled={disabled}
        onClick={() => show(true)}
      >
        用 AI 起草用途说明（可选）
      </button>
    );
  return (
    <section className="work-panel work-stack" aria-label="AI 用途草稿">
      <div>
        <strong>AI 用途草稿</strong>
        <p className="quiet">
          仅在本次确认后发送项目名和下方自填的公开说明。不会自动附带简介、目录、代码、文档或聊天。也可以直接手填上方简介。
        </p>
      </div>
      {!plan ? (
        <>
          <label className="work-field">
            可公开的用途说明
            <input
              value={brief}
              maxLength={300}
              disabled={locked}
              onKeyDown={(e) => {
                if (e.key === "Enter") e.preventDefault();
              }}
              onChange={(e) => setBrief(e.target.value)}
              placeholder="只填可公开的信息，单行最多 300 字"
            />
          </label>
          <div className="work-actions">
            <button
              type="button"
              className="outline-action"
              disabled={locked || !brief.trim()}
              onClick={() =>
                void op.submit(
                  () => previewPurpose(project, brief.trim()),
                  setPlan,
                )
              }
            >
              在本机预览
            </button>
            <button
              type="button"
              className="text-link"
              disabled={op.busy}
              onClick={() => {
                reset();
                show(false);
              }}
            >
              继续手填
            </button>
          </div>
        </>
      ) : (
        <>
          <div className="work-aside">
            <strong>
              {sent || result ? "本次核对的内容" : "将发送以下两项"}
            </strong>
            <p>项目名 · {plan.name}</p>
            <p>公开说明 · {plan.brief}</p>
            <p>
              服务 · {names[plan.provider]} · {plan.target}
            </p>
            <p>模型 · {plan.model}</p>
            <p>
              {plan.metered
                ? "按量计费，实际费用由服务商按用量结算。"
                : "使用本次订阅额度，不自动切换按量接口。"}
            </p>
          </div>
          {!sent && !result && !op.error && (
            <>
              {expired ? (
                <p role="status">本次预览已过期，请重新核对。</p>
              ) : (
                <>
                  <small className="quiet">
                    {stamp(plan.expires_at)} 前有效
                  </small>
                  <label className="work-check">
                    <input
                      type="checkbox"
                      disabled={locked}
                      checked={approved}
                      onChange={(e) => approve(e.target.checked)}
                    />
                    <span>我确认项目名称和说明均可公开，同意本次发送。</span>
                  </label>
                  {plan.metered && (
                    <label className="work-check">
                      <input
                        type="checkbox"
                        disabled={locked}
                        checked={paid}
                        onChange={(e) => accept(e.target.checked)}
                      />
                      <span>我同意本次按量计费。</span>
                    </label>
                  )}
                </>
              )}
            </>
          )}
          {polling && (
            <>
              <p role="status">
                {result ? "正在起草。" : "正在查询本次结果，不会重发。"}
                已发送的内容无法撤回，停止后仍可能计入用量。
              </p>
              <PollNotice poll={poll} />
            </>
          )}
          {result?.status === "done" && result.intro && (
            <div>
              <strong>请先审阅草稿</strong>
              <p>{result.intro}</p>
              <p className="quiet">
                填入会替换上方输入框里的内容。核对后仍需点「保存简介」。
              </p>
              <button
                type="button"
                className="outline-action"
                disabled={locked}
                onClick={() => {
                  if (!result.intro) return;
                  fill(result.intro);
                  reset();
                  show(false);
                }}
              >
                填入简介草稿
              </button>
            </div>
          )}
          {(result?.status === "cancelled" || result?.status === "failed") && (
            <p role="status">
              {result.status === "cancelled"
                ? "本次已取消。"
                : "本次未能生成，没有自动重发。"}
              手填内容保持不变。
            </p>
          )}
          <div className="work-actions">
            {!sent && !result && !expired && !op.error && (
              <button
                type="button"
                className="work-button"
                disabled={locked || !approved || paid !== plan.metered}
                onClick={confirm}
              >
                确认发送一次
              </button>
            )}
            {!op.error && !expired && (polling || (!sent && !result)) && (
              <button
                type="button"
                className="outline-action"
                disabled={locked}
                onClick={() =>
                  void op.submit(() => cancelPurpose(plan), setResult)
                }
              >
                {sent ? "取消本次生成" : "取消预览"}
              </button>
            )}
            {sent && op.error && !result && (
              <button
                type="button"
                className="text-link"
                disabled={op.busy}
                onClick={() => {
                  op.clear();
                  check(true);
                }}
              >
                只查询本次结果
              </button>
            )}
            {(expired || op.error || (result && !polling)) && (
              <button
                type="button"
                className="text-link"
                disabled={op.busy}
                onClick={reset}
              >
                返回修改说明
              </button>
            )}
          </div>
        </>
      )}
      {op.busy && <p role="status">正在处理本次请求…</p>}
      {op.error && (
        <div role="alert" className="work-note caution">
          {op.error.code === "metered_disabled"
            ? "按量调用未授权。"
            : op.error.message}{" "}
          手填内容已保留，不会自动重发。
          {!plan && op.blocked && (
            <button type="button" className="text-link" onClick={reset}>
              返回手填
            </button>
          )}
        </div>
      )}
    </section>
  );
}

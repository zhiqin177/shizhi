import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { explain, ReadError } from "@/lib/client";
import { LocalReadout } from "../desktop-readout";
import type { Cite, Turn } from "./contracts";
import {
  cancelModel,
  confirmModel,
  previewModel,
  readModel,
  selection,
  type Evidence,
  type ModelPlan,
  type ModelReply,
} from "./model-client";
import { Icon, Panel } from "./panels";
import s from "./rail.module.css";

type Props = {
  evidence: Evidence;
  scope: string;
  disabled: boolean;
  locate: (hit: Cite | Turn) => void;
  onAccessLost: (error: ReadError) => void;
};

function describe(error: ReadError, sending: boolean) {
  if (error.code === "model_not_ready")
    return "请在「模型与服务」的文本整理中选用 ChatGPT 订阅或其他已授权服务。仍可在本机查证。";
  if (
    error.code === "check_required" ||
    error.code === "metered_disabled" ||
    error.code === "busy"
  )
    return error.message;
  if (error.status === 422)
    return "只能解读公开的短句。请检查问题与原句，移除联系方式、链接、隐私或操作指令。";
  if (error.status === 409 || error.status === 404)
    return "原文、会话或服务已变化，或预览已过期。请重新查证。";
  return sending
    ? "没有取得有效解读，未自动重发。再次使用前请先核对服务用量。"
    : "暂时无法预览。请继续查看本机原句。";
}

function pause(signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", stop);
      resolve();
    }, 850);
    function stop() {
      clearTimeout(timer);
      reject(new DOMException("Stopped", "AbortError"));
    }
    if (signal.aborted) stop();
    else signal.addEventListener("abort", stop, { once: true });
  });
}

// All model actions start in click handlers. Polling can read a previously
// confirmed result; neither mounting nor changing a question ever sends it.
export function ModelAnswer({
  evidence,
  scope,
  disabled,
  locate,
  onAccessLost,
}: Props) {
  const source = selection(evidence);
  const [stage, setStage] = useState<
    "closed" | "pick" | "checking" | "review" | "pending"
  >("closed");
  const [selected, setSelected] = useState<number[]>([]);
  const [plan, setPlan] = useState<ModelPlan>();
  const [approved, approve] = useState(false);
  const [paid, acceptFee] = useState(false);
  const [notice, inform] = useState("");
  const [answer, setAnswer] = useState<{ value: ModelReply; model: string }>();
  const active = useRef<AbortController | null>(null);
  const current = useRef<ModelPlan | null>(null);
  const output = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (answer) output.current?.scrollIntoView?.({ block: "nearest" });
  }, [answer]);
  useEffect(
    () => () => {
      active.current?.abort();
      if (current.current) void cancelModel(current.current).catch(() => {});
    },
    [],
  );
  if (!source) return null;

  function close(message = "") {
    active.current?.abort();
    active.current = null;
    const old = current.current;
    current.current = null;
    if (old) void cancelModel(old).catch(() => {});
    setStage("closed");
    setPlan(undefined);
    approve(false);
    acceptFee(false);
    setSelected([]);
    inform(message);
  }

  function problem(error: unknown, sending: boolean) {
    const reason = explain(error);
    close(describe(reason, sending));
    if (reason.unauthorized) onAccessLost(reason);
  }

  async function review(indices: number[]) {
    if (active.current || current.current || disabled || !indices.length)
      return;
    const task = new AbortController();
    active.current = task;
    setStage("checking");
    try {
      const preview = await previewModel(task.signal, evidence, indices);
      if (task.signal.aborted) {
        void cancelModel(preview).catch(() => {});
        return;
      }
      current.current = preview;
      setPlan(preview);
      setStage("review");
    } catch (error) {
      if (!task.signal.aborted) problem(error, false);
    } finally {
      if (active.current === task) active.current = null;
    }
  }

  async function send() {
    if (
      disabled ||
      active.current ||
      !plan ||
      current.current !== plan ||
      !approved ||
      paid !== plan.metered ||
      stage !== "review"
    )
      return;
    const task = new AbortController();
    active.current = task;
    const deadline = Date.now() + 110_000;
    setStage("pending");
    try {
      await confirmModel(task.signal, plan, approved, paid);
      while (!task.signal.aborted && Date.now() < deadline) {
        await pause(task.signal);
        const result = await readModel(task.signal, plan);
        if (task.signal.aborted) return;
        if (result.status === "pending") continue;
        current.current = null;
        if (result.interpretation) {
          setAnswer({ value: result.interpretation, model: plan.model });
          close();
        } else {
          close(
            result.status === "unsupported"
              ? "这些原句还不足以回答问题。请补充原文或换个问题。"
              : "解读未完成或未通过引用核对。保留本机原句，未自动重发。",
          );
        }
        return;
      }
      if (!task.signal.aborted) throw new ReadError("timeout");
    } catch (error) {
      if (!task.signal.aborted) problem(error, true);
    } finally {
      if (active.current === task) active.current = null;
    }
  }
  const dismiss = () =>
    close(
      stage === "pending"
        ? "已停止等待。已发出的请求无法撤回，请核对服务用量。"
        : "",
    );
  const readout = {
    desktop: true,
    scope,
    className: s.chip,
    title: "朗读 AI 解读",
    text: answer?.value.answer ?? "",
  };
  if (answer)
    return (
      <div className={s.answer} ref={output}>
        <div className={s.replyLabel}>
          <Icon name="spark1" />
          AI 解读<span>{answer.model}</span>
        </div>
        <p>{answer.value.answer}</p>
        {answer.value.citations.map(({ ref, quote }) => {
          const row = source.quotes[Number(ref.slice(1)) - 1];
          if (!row || row.quote !== quote) return null;
          return (
            <div key={ref}>
              <blockquote>{quote}</blockquote>
              <button
                type="button"
                className={s.link}
                disabled={disabled}
                onClick={() => locate(row.hit)}
              >
                <Icon name="link" />
                回看原句 {ref.slice(1)}
                <Icon name="right" />
              </button>
            </div>
          );
        })}
        <small>解读仅本次显示，含义请对照原文核实。</small>
        {!disabled && <LocalReadout {...readout} />}
      </div>
    );

  return (
    <>
      <button
        className={s.chip}
        type="button"
        disabled={disabled || stage !== "closed"}
        onClick={() => {
          inform("");
          if (source.quotes.length === 1) void review([0]);
          else setStage("pick");
        }}
      >
        <Icon name="spark1" />
        AI 解读 · 先预览
        <Icon name="next" />
      </button>
      {notice && (
        <p className={s.hint} role="status">
          {notice}
        </p>
      )}
      {stage !== "closed" && (
        <Panel
          title={
            stage === "pick"
              ? "选择解读依据"
              : stage === "pending"
                ? "正在解读"
                : "核对本次发送"
          }
          icon="spark-3729"
          size="answer"
          onClose={dismiss}
          footer={
            <>
              <button type="button" onClick={dismiss}>
                {stage === "pending" ? "停止等待" : "取消"}
              </button>
              {stage === "pick" && (
                <button
                  type="button"
                  className={s.primary}
                  disabled={!selected.length || disabled}
                  onClick={() => void review(selected)}
                >
                  预览发送内容
                </button>
              )}
              {stage === "review" && plan && (
                <button
                  type="button"
                  className={s.primary}
                  disabled={disabled || !approved || paid !== plan.metered}
                  onClick={() => void send()}
                >
                  确认发送一次
                </button>
              )}
            </>
          }
        >
          {stage === "pick" && (
            <>
              <strong>本次问题</strong>
              <blockquote>{source.question}</blockquote>
              <p className={s.hint}>
                勾选愿意交给模型的原句。下一步先在本机核对。
              </p>
              {source.quotes.map(({ quote }, i) => (
                <label className={s.check} key={i}>
                  <input
                    type="checkbox"
                    checked={selected.includes(i)}
                    onChange={(event) =>
                      setSelected(
                        event.currentTarget.checked
                          ? [...selected, i].sort((a, b) => a - b)
                          : selected.filter((n) => n !== i),
                      )
                    }
                  />
                  <span>
                    原句 {i + 1} · {quote}
                  </span>
                </label>
              ))}
            </>
          )}
          {stage === "checking" && (
            <p role="status">正在本机复核原句与服务设置，尚未外发…</p>
          )}
          {stage === "review" && plan && (
            <>
              <div className={s.voiceScope}>
                {plan.target} · {plan.model}
                <p className={s.hint}>
                  {plan.metered
                    ? "按量计费，仅请求一次，输出上限 " +
                      plan.max_output_tokens +
                      " 个 token。费用按服务商单价和实际用量结算。"
                    : "仅使用一次 ChatGPT 订阅额度，不切换按量接口。"}
                </p>
              </div>
              <p>只发送以下问题和原句。录音、历史、资料名和路径都留在本机。</p>
              {plan.materials.map(({ ref, text }) => (
                <div key={ref}>
                  <small>
                    {ref === "Q" ? "本次问题" : "原句 " + ref.slice(1)}
                  </small>
                  <blockquote>{text}</blockquote>
                </div>
              ))}
              <details>
                <summary>查看固定解读指令</summary>
                <p className={s.hint}>{plan.instruction}</p>
              </details>
              <label className={s.check}>
                <input
                  type="checkbox"
                  checked={approved}
                  onChange={(event) => approve(event.currentTarget.checked)}
                />
                已核对以上内容，均可公开并发给此服务
              </label>
              {plan.metered && (
                <label className={s.check}>
                  <input
                    type="checkbox"
                    checked={paid}
                    onChange={(event) => acceptFee(event.currentTarget.checked)}
                  />
                  我同意本次按量计费
                </label>
              )}
            </>
          )}
          {stage === "pending" && (
            <p role="status">
              已确认本次请求，正在等待并核对原句。已发出的内容无法撤回，停止后不会自动重发。
            </p>
          )}
        </Panel>
      )}
    </>
  );
}

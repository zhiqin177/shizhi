import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import type { Topic, Topics } from "./contracts";
import s from "./rail.module.css";

type SymbolName =
  | "spark"
  | "history"
  | "plus"
  | "spark1"
  | "link"
  | "right"
  | "alert"
  | "right1"
  | "next"
  | "link1"
  | "voice"
  | "send"
  | "voice-3655"
  | "x"
  | "voice1"
  | "alert-3655"
  | "quote"
  | "right-3655"
  | "history-3700"
  | "spark-3729"
  | "link-3729"
  | "right-3729"
  | "history-5359"
  | "book";

export function Icon({ name }: { name: SymbolName }) {
  return <span aria-hidden="true" className={s.icon} data-symbol={name} />;
}

export function Panel({
  title,
  icon,
  onClose,
  children,
  footer,
  size = "standard",
}: {
  title: string;
  icon: SymbolName;
  onClose: () => void;
  children: ReactNode;
  footer: ReactNode;
  size?: "standard" | "confirm" | "answer" | "history";
}) {
  const id = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current!;
    const opener = document.activeElement;
    node.showModal();
    const initial =
      node.querySelector<HTMLElement>("[data-initial]") ??
      node.querySelector("button");
    initial?.focus({ preventScroll: true });
    return () => {
      node.close();
      if (opener instanceof HTMLElement && opener.isConnected)
        opener.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={dialog}
      aria-labelledby={id}
      className={s.panel}
      data-size={size}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className={s.surface}>
        <header className={s.panelHeader}>
          <Icon name={icon} />
          <h2 id={id}>{title}</h2>
          <button
            type="button"
            className={s.round}
            aria-label="关闭窗口"
            onClick={onClose}
          >
            <Icon name="x" />
          </button>
        </header>
        <div className={s.panelBody}>{children}</div>
        <footer className={s.panelFooter}>{footer}</footer>
      </div>
    </dialog>
  );
}

// Fixed fictional excerpts for the local rehearsal.
// No transport, microphone, current selection or user draft is passed to this exercise.
const examples = [
  {
    question: "扫描件也能回查表格脚注吗？",
    source: "折页实验室 · 第 4 段",
    excerpt:
      "发布方称，这套定位目前只覆盖有文字层的文档。遇到扫描件时，界面会保留页码，提示需要核对原图。",
  },
  {
    question: "两张图都写着 68%，指同一群人吗？",
    source: "视界笔记 · 第 1 段",
    excerpt:
      "两张图上都写着 68%。第一张的脚注是“所有注册用户”，第二张是“最近一周打开过应用的用户”。如果只问最高的柱子是多少，两张图都会答对。",
  },
];

export function VoiceExercise({ onClose }: { onClose: () => void }) {
  const [step, setStep] = useState<"start" | "check" | "excerpt" | "source">(
    "start",
  );
  const [index, choose] = useState(0);
  const example = examples[index];
  const other = 1 - index;
  function select(i: number) {
    choose(i);
    setStep("check");
  }
  if (step === "start")
    return (
      <Panel
        key="start"
        title="语音伴读"
        icon="voice-3655"
        onClose={onClose}
        footer={
          <>
            <button type="button" onClick={onClose}>
              关闭
            </button>
            <button
              type="button"
              className={s.primary}
              onClick={() => select(index)}
            >
              试用语音示例
            </button>
          </>
        }
      >
        <button
          type="button"
          className={s.exercise}
          onClick={() => select(index)}
          data-initial=""
          aria-label="点话筒，试一句提问，不录音"
        >
          <span>
            <Icon name="voice1" />
          </span>
          点话筒，试一句提问
        </button>
        <div className={s.notice}>
          <Icon name="alert-3655" />
          <div>
            <strong>本次为示例演练</strong>
            <p>不调用麦克风，不录音。先检查示例问题，再决定是否提问。</p>
          </div>
        </div>
        <button
          type="button"
          className={s.option}
          onClick={() => select(other)}
        >
          <Icon name="quote" />
          <span>
            <strong>换个问题</strong>
            <small>{examples[other].question}</small>
          </span>
          <Icon name="right-3655" />
        </button>
      </Panel>
    );
  if (step === "check")
    return (
      <Panel
        key="check"
        title="确认提问"
        size="confirm"
        icon="voice-3655"
        onClose={onClose}
        footer={
          <>
            <button type="button" onClick={() => setStep("start")}>
              重新说
            </button>
            <button
              type="button"
              className={s.primary}
              onClick={() => setStep("excerpt")}
            >
              向伴读提问
            </button>
          </>
        }
      >
        <p className={s.hint}>模拟转写 · 仅在示例中展示</p>
        <p className={s.exampleQuestion} aria-live="polite">
          {example.question}
        </p>
        <button
          type="button"
          className={s.alternative}
          onClick={() => choose(other)}
          data-initial=""
        >
          <Icon name="history-3700" />
          换一句示例
        </button>
        <p className={s.hint}>只核对虚构原文，不发送资料，不保存到会话。</p>
      </Panel>
    );
  return (
    <Panel
      key="excerpt"
      title="拾知伴读"
      size="answer"
      icon="spark-3729"
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose}>
            回到阅读
          </button>
          <button
            type="button"
            className={s.primary}
            onClick={() => setStep("start")}
          >
            继续追问
          </button>
        </>
      }
    >
      <p className={s.sampleQuestion}>{example.question}</p>
      <p className={s.hint}>示例原文 · 未调用模型</p>
      <p>{example.excerpt}</p>
      <button
        type="button"
        className={s.sourceRow}
        aria-expanded={step === "source"}
        data-initial=""
        onClick={() => setStep(step === "source" ? "excerpt" : "source")}
      >
        <Icon name="link-3729" />
        <span>{example.source}</span>
        <Icon name="right-3729" />
      </button>
      {step === "source" && (
        <p className={s.hint} role="status">
          {index === 0
            ? "《折页称研究助手可回查表格脚注，扫描件只标页码》"
            : "《读图评测只问数字，可能漏掉模型对样本范围的误读》"}{" "}
          · 虚构样刊
        </p>
      )}
    </Panel>
  );
}

export function HistoryPanel({
  topics,
  busy,
  onClose,
  onSelect,
  onNew,
  onMore,
}: {
  topics: Topics;
  busy: boolean;
  onClose: () => void;
  onSelect: (topic: Topic) => void;
  onNew: () => void;
  onMore: () => void;
}) {
  return (
    <Panel
      title="伴读会话"
      size="history"
      icon="history-5359"
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose} disabled={busy}>
            取消
          </button>
          <button
            type="button"
            onClick={onNew}
            disabled={busy}
            className={s.primary}
          >
            新建会话
          </button>
        </>
      }
    >
      {!topics.items.length && (
        <p>还没有保存的会话。选中原文提问后，就能在这里找到。</p>
      )}
      {topics.items.map((item) => (
        <button
          key={item.id}
          type="button"
          className={s.option}
          aria-current={item.current ? "true" : undefined}
          disabled={busy || !item.available}
          onClick={() => onSelect(item)}
        >
          <Icon name={item.current ? "book" : "quote"} />
          <span>
            <strong>
              {item.available
                ? item.first_question || item.title
                : "原文已变化，请重新选择"}
            </strong>
            {item.available && (
              <small>
                {item.title}
                {item.has_draft ? " · 有草稿" : ""}
                {item.latest_question &&
                item.latest_question !== item.first_question
                  ? " · " + item.latest_question
                  : ""}
              </small>
            )}
          </span>
          {item.current && <small>当前</small>}
          <Icon name="right-3655" />
        </button>
      ))}
      {topics.more && (
        <button
          type="button"
          disabled={busy}
          className={s.alternative}
          onClick={onMore}
        >
          更多会话
        </button>
      )}
    </Panel>
  );
}

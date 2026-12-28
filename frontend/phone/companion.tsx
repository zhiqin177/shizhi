import { useLayoutEffect, useRef, useState } from "react";
import { z } from "zod";
import { Modal } from "@/components/dialog";
import { ClockCounterClockwise } from "@/components/icons";
import {
  paragraphOf,
  QuoteButton,
  type Citation,
  type Paragraph,
} from "./original";

// A host must explicitly supply both functions. Neither the reader's network
// transport nor its device store has a companion operation. A transcriber has
// no article context. Only an explicit question or summary gets this one text.
type Sample = 0 | 1;
type Intent = "ask" | "summary";
export type Companion = {
  transcribe: (
    input: Readonly<{ sample: Sample }>,
    signal: AbortSignal,
  ) => Promise<unknown>;
  answer: (
    input: Readonly<{ intent: Intent; question: string; text: string }>,
    signal: AbortSignal,
  ) => Promise<unknown>;
};
const plain = (max: number) =>
  z
    .string()
    .max(max)
    .refine((s) => !!s.trim() && !/\p{Surrogate}/u.test(s));
const questionSchema = plain(300);
const transcriptSchema = z.strictObject({ text: questionSchema });
const citationSchema = z.strictObject({
  start: z.int().nonnegative(),
  end: z.int().positive(),
  quote: plain(16384),
});
const answerSchema = z.union([
  z.strictObject({
    answer: plain(2400),
    citations: z.array(citationSchema).min(1).max(6),
  }),
  z.strictObject({ state: z.literal("unsupported") }),
]);
type Reply = z.infer<typeof answerSchema>;
type Inputs = {
  companion: Companion;
  text: string;
  parts: Paragraph[];
  jump: (citation: Citation) => void;
};

export function VoiceCompanion(props: Inputs) {
  const [opened, open] = useState<Companion | null>(null);
  if (opened && opened !== props.companion) open(null);
  return (
    <>
      <button
        type="button"
        aria-label="语音伴读"
        className="room-voice"
        onClick={() => open(props.companion)}
      >
        <i className="ri ri-voice" aria-hidden />
      </button>
      {opened === props.companion && (
        <Conversation {...props} close={() => open(null)} />
      )}
    </>
  );
}

function Conversation({
  companion,
  text,
  parts,
  jump,
  close,
}: Inputs & { close: () => void }) {
  const [editing, edit] = useState<Sample | "typed" | null>(null);
  const [draft, change] = useState("");
  const [result, show] = useState<{ question: string; reply: Reply }>();
  const [busy, wait] = useState(false);
  const [issue, report] = useState("");
  const active = useRef<AbortController | null>(null);
  // Articles unmount on selection, refresh, visibility loss and revocation.
  // A late reply is dropped even when the injected adapter ignores its signal.
  useLayoutEffect(() => () => active.current?.abort(), []);
  function reset(next: Sample | "typed" | null, message = "") {
    show(undefined);
    edit(next);
    change(message);
    report("");
  }
  async function run(kind: Sample | Intent) {
    if (active.current) return;
    const question = kind === "ask" ? draft.trim() : "";
    if (kind === "ask" && !questionSchema.safeParse(question).success) return;
    const task = new AbortController();
    const { signal } = task;
    active.current = task;
    const timeout = window.setTimeout(() => {
      task.abort();
      active.current = null;
      wait(false);
      report("示例响应超时，请重试。");
    }, 10000);
    signal.addEventListener("abort", () => window.clearTimeout(timeout), {
      once: true,
    });
    wait(true);
    report("");
    try {
      if (typeof kind === "number") {
        const data = await companion.transcribe({ sample: kind }, signal);
        if (!signal.aborted) reset(kind, transcriptSchema.parse(data).text);
      } else {
        const data = await companion.answer(
          { intent: kind, question, text },
          signal,
        );
        if (signal.aborted) return;
        const reply = answerSchema.parse(data);
        if (
          "citations" in reply &&
          reply.citations.some((c) => paragraphOf(parts, c) < 0)
        )
          throw Error("invalid quote");
        show({ question: kind === "summary" ? "总结本文" : question, reply });
      }
    } catch {
      if (!signal.aborted)
        report(
          typeof kind === "number"
            ? "未取得有效的示例转写，请重试或输入文字。"
            : "未能核对这次回答和原文，请重试。",
        );
    } finally {
      window.clearTimeout(timeout);
      if (!signal.aborted) {
        active.current = null;
        wait(false);
      }
    }
  }
  const title = result
    ? "拾知伴读"
    : editing !== null
      ? "确认提问"
      : "语音伴读";
  return (
    <Modal
      key={title}
      title={title}
      onClose={close}
      variant="room-sheet room-companion"
    >
      {busy && (
        <p role="status" className="room-hint">
          正在核对示例…
        </p>
      )}
      {issue && (
        <p role="alert" className="room-hint">
          {issue}
        </p>
      )}
      {result ? (
        <>
          <p className="room-hint">虚构样刊 · 模拟回答，仅核对当前原文。</p>
          <h3>{result.question}</h3>
          {"answer" in result.reply ? (
            <>
              <p className="room-reply">{result.reply.answer}</p>
              {result.reply.citations.map((citation, i) => (
                <QuoteButton
                  key={i}
                  citation={citation}
                  index={paragraphOf(parts, citation)}
                  jump={(c) => {
                    close();
                    jump(c);
                  }}
                />
              ))}
            </>
          ) : (
            <p className="room-reply">
              这篇样刊没有足够的原文回答这个问题。可以换个问题再试。
            </p>
          )}
          <footer className="room-actions">
            <button type="button" onClick={close}>
              回到阅读
            </button>
            <button type="button" onClick={() => reset("typed")}>
              继续追问
            </button>
          </footer>
        </>
      ) : editing !== null ? (
        <>
          <p className="room-hint">
            {editing === "typed"
              ? "虚构样刊 · 仅核对当前原文。"
              : "模拟转写 · 你可以在提问前修改文字。"}
          </p>
          <label className="room-prompt">
            提问内容
            <textarea
              rows={3}
              maxLength={300}
              placeholder="输入想问的问题"
              autoComplete="off"
              spellCheck={false}
              value={draft}
              disabled={busy}
              onChange={(e) => change(e.currentTarget.value)}
            />
          </label>
          <button
            className="room-alternate"
            type="button"
            disabled={busy}
            onClick={() => void run(editing === 0 ? 1 : 0)}
          >
            <ClockCounterClockwise size={17} aria-hidden />
            {editing === "typed" ? "语音示例" : "换一句示例"}
          </button>
          <p className="room-hint">
            只核对样刊中的原文。取消不会把问题放入会话。
          </p>
          <footer className="room-actions">
            <button type="button" disabled={busy} onClick={() => reset(null)}>
              重新说
            </button>
            <button
              type="button"
              disabled={busy || !questionSchema.safeParse(draft.trim()).success}
              onClick={() => void run("ask")}
            >
              向伴读提问
            </button>
          </footer>
        </>
      ) : (
        <>
          <button
            className="room-voice-action"
            type="button"
            disabled={busy}
            onClick={() => void run(0)}
          >
            <span>
              <i className="ri ri-voice" aria-hidden />
            </span>
            <strong>点话筒，试一句提问</strong>
          </button>
          <p className="room-hint">
            本次为虚构样刊演练，不调用麦克风，不录音。你可以修改模拟转写，确认后再提问。
          </p>
          <div className="room-shortcuts">
            <button
              type="button"
              className="text-link"
              disabled={busy}
              onClick={() => reset("typed")}
            >
              输入问题
            </button>
            <button
              type="button"
              className="text-link"
              disabled={busy}
              onClick={() => void run("summary")}
            >
              总结本文
            </button>
          </div>
          <footer className="room-actions">
            <button type="button" onClick={close}>
              取消
            </button>
            <button type="button" disabled={busy} onClick={() => void run(0)}>
              试用语音示例
            </button>
          </footer>
        </>
      )}
    </Modal>
  );
}

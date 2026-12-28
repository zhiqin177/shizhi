import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  offlineSpeechMessage,
  offlineSpeechUnavailable,
} from "@/lib/offline-speech";
import { localSupport, voiceDraft, type LocalSupport } from "./local-voice";
import { Modal } from "@/components/dialog";
import { LocalReadout } from "@/components/local-readout";
import { stopReadout } from "@/lib/local-readout";
import type { ArticleInputs } from "./article-companion";
import { clipAccept, clipKind, offlineDecode } from "./local-clip";
import {
  ask,
  browserModel,
  LocalFailure,
  questionSchema,
  transcribe,
  type Reply,
} from "./local-model";
import { paragraphOf, QuoteButton } from "./original";
import { LookupSheet } from "./room-settings";

export function LocalCompanion({ watch, startOpen, ...inputs }: ArticleInputs) {
  const [scope, open] = useState<AbortController | undefined>(() =>
    startOpen ? new AbortController() : undefined,
  );
  const close = useCallback(() => {
    scope?.abort();
    open(undefined);
  }, [scope]);
  useLayoutEffect(() => {
    if (!scope) return;
    const unsubscribe = watch(close);
    const hide = () => {
      if (document.hidden) close();
    };
    window.addEventListener("pagehide", close);
    window.addEventListener("offline", close);
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("popstate", close);
    window.addEventListener("hashchange", close);
    return () => {
      unsubscribe();
      scope.abort();
      window.removeEventListener("pagehide", close);
      window.removeEventListener("offline", close);
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("popstate", close);
      window.removeEventListener("hashchange", close);
    };
  }, [scope, close, watch]);
  return (
    <>
      <button
        type="button"
        aria-label="语音伴读"
        className="room-voice"
        onClick={() => open(new AbortController())}
      >
        <i className="ri ri-voice" aria-hidden />
      </button>
      {scope && (
        <Conversation {...inputs} signal={scope.signal} close={close} />
      )}
    </>
  );
}

type Step = "start" | "typed" | "voice" | "lookup";
const invalidClip = "请选 20 秒以内、大小不超过 4 MB 的 WAV 或 M4A 语音。";
const failures = {
  unavailable: "本机模型未就绪。不会下载模型，请用文字查找。",
  timedOut: "本次处理超时，已停止。可以重试或用文字查找。",
  clip: "无法读取这段语音。" + invalidClip,
  length: "内容超出本机模型可处理的长度。请用文字查找。",
  invalid: "未能核对本机结果，请重试或用文字查找。",
};

function Conversation({
  text,
  parts,
  jump,
  lookup,
  signal,
  close,
}: Omit<ArticleInputs, "watch"> & { signal: AbortSignal; close: () => void }) {
  const [support, capabilities] = useState<LocalSupport>();
  const [finish, setFinish] = useState<() => void>();
  const [step, edit] = useState<Step>("start");
  const [file, select] = useState<File>();
  const [draft, change] = useState("");
  const [issue, report] = useState("");
  const [busy, wait] = useState("");
  const [result, show] = useState<{ question: string; reply: Reply }>();
  const picker = useRef<HTMLInputElement>(null);
  const active = useRef(false);

  // Opening the sheet checks availability only. Reading a file, creating a
  // session and submitting text each require a separate user action.
  useEffect(() => {
    let mounted = true;
    void localSupport(signal)
      .then((value) => {
        if (mounted && !signal.aborted) capabilities(value);
      })
      .catch(() => {
        if (mounted && !signal.aborted)
          capabilities({ text: false, audio: false });
      });
    return () => {
      mounted = false;
    };
  }, [signal]);

  function reset(next: Step, value = "") {
    select(undefined);
    report("");
    show(undefined);
    change(value);
    edit(next);
  }

  async function speak() {
    if (!support?.live || signal.aborted || active.current) return;
    stopReadout();
    active.current = true;
    report("");
    wait("正在准备麦克风，请等到提示后再说话。");
    function processing() {
      if (signal.aborted) return;
      setFinish(undefined);
      wait("正在本机转写…");
    }
    try {
      const recognized = await voiceDraft(
        support.live,
        signal,
        (stop) => {
          if (signal.aborted) return;
          wait("请说话，最长 20 秒。");
          setFinish(() => () => {
            processing();
            stop();
          });
        },
        processing,
      );
      if (!signal.aborted) reset("voice", recognized);
    } catch (error) {
      if (signal.aborted) return;
      if (error instanceof LocalFailure && error.reason === "unavailable")
        capabilities({ ...support, audio: false, live: undefined });
      report(
        error instanceof LocalFailure
          ? failures[error.reason]
          : offlineSpeechMessage(error),
      );
    } finally {
      active.current = false;
      if (!signal.aborted) {
        setFinish(undefined);
        wait("");
      }
    }
  }

  async function run(intent: "transcribe" | "ask" | "summary") {
    if (active.current || signal.aborted) return;
    const question = intent === "ask" ? draft.trim() : "总结本文";
    if (
      intent === "transcribe"
        ? !file || !support?.audio
        : !support?.text || !questionSchema.safeParse(question).success
    )
      return;
    active.current = true;
    wait(
      intent === "transcribe" ? "正在本机转写…" : "正在本机阅读本文并核对引文…",
    );
    report("");
    try {
      const model = browserModel();
      if (intent === "transcribe") {
        if (!file) return;
        select(undefined);
        const recognized = await transcribe(model, file, offlineDecode, signal);
        if (!signal.aborted) reset("voice", recognized);
      } else {
        const reply = await ask(
          model,
          text,
          intent === "ask" ? { intent, question } : { intent },
          signal,
        );
        if (signal.aborted) return;
        change("");
        show({ question, reply });
      }
    } catch (error) {
      if (signal.aborted) return;
      if (error instanceof LocalFailure && error.reason === "unavailable") {
        capabilities(
          (previous) =>
            previous && {
              ...previous,
              [intent === "transcribe" ? "audio" : "text"]: false,
              live:
                intent === "transcribe" && previous.live === "audio"
                  ? undefined
                  : previous.live,
            },
        );
      }
      report(
        error instanceof LocalFailure
          ? failures[error.reason]
          : intent === "transcribe"
            ? "本机转写失败。请重选语音或改用文字。"
            : "本机伴读未能生成可核对的回答。请重试或用文字查找。",
      );
    } finally {
      active.current = false;
      if (!signal.aborted) wait("");
    }
  }

  if (step === "lookup") return <LookupSheet lookup={lookup} close={close} />;
  const editing = step !== "start";
  const inputTitle = support?.text
    ? "确认提问"
    : step === "voice"
      ? "核对转写"
      : "查找本文";
  const title = result
    ? "拾知伴读"
    : file
      ? "确认本机转写"
      : editing
        ? inputTitle
        : "语音伴读";
  const find = () => {
    const term = draft.trim();
    if (!questionSchema.safeParse(term).success) return;
    const part = parts.find((p) => p.body.includes(term));
    if (!part) return report("本文未找到这段原话，请缩短词句再试。");
    const start = part.start + part.body.indexOf(term);
    close();
    jump({ start, end: start + term.length, quote: term });
  };

  return (
    <Modal
      key={title}
      title={title}
      onClose={close}
      variant="room-sheet room-companion"
    >
      {busy && (
        <p role="status" className="room-hint">
          {busy}
        </p>
      )}
      {issue && (
        <p role="alert" className="room-hint">
          {issue}
        </p>
      )}
      {result ? (
        <>
          <p className="room-hint">
            本机模型生成，仅依据当前文章。请点引文核对。
          </p>
          <h3 data-private="true">{result.question}</h3>
          {"answer" in result.reply ? (
            <>
              <p className="room-reply" data-private="true">
                {result.reply.answer}
              </p>
              <LocalReadout
                signal={signal}
                className="room-alternate"
                text={result.reply.answer}
              />
              {result.reply.citations.map((citation) => (
                <QuoteButton
                  key={citation.start}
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
              当前文章没有足够的依据。可以换个问题再试。
            </p>
          )}
          <footer className="room-actions">
            <button type="button" onClick={close}>
              回到阅读
            </button>
            <button type="button" onClick={() => reset("start")}>
              继续提问
            </button>
          </footer>
        </>
      ) : (
        <>
          {file ? (
            <>
              <h3>
                已选 {clipKind(file)} 语音 · {Math.ceil(file.size / 1024)} KB
              </h3>
              <p className="room-hint">
                只在本机转写这段语音，不保存录音。请先核对转写文字，再决定是否提问。
              </p>
            </>
          ) : editing ? (
            <>
              <p className="room-hint">
                {step === "voice"
                  ? "已在本机转写，请核对并修改。"
                  : "可以直接打字，或使用已确认离线的键盘听写。"}
                {support?.text
                  ? "确认后，本机模型只读取这句话和当前文章。"
                  : "本机中文伴读未就绪，可按原话查找。"}
              </p>
              <label className="room-prompt">
                {support?.text ? "提问内容" : "查找词句"}
                <textarea
                  rows={3}
                  maxLength={300}
                  data-private="true"
                  autoComplete="off"
                  autoCorrect="off"
                  spellCheck={false}
                  value={draft}
                  disabled={!!busy}
                  onChange={(e) => {
                    change(e.currentTarget.value);
                    report("");
                  }}
                />
              </label>
              {support?.text && (
                <button
                  type="button"
                  className="room-alternate"
                  disabled={
                    !!busy || !questionSchema.safeParse(draft.trim()).success
                  }
                  onClick={find}
                >
                  在本文查找原话
                </button>
              )}
            </>
          ) : !busy ? (
            <>
              {support?.live && (
                <>
                  <button
                    className="room-voice-action"
                    type="button"
                    onClick={() => void speak()}
                  >
                    <span>
                      <i className="ri ri-voice" aria-hidden />
                    </span>
                    <strong>开始说话</strong>
                  </button>
                  <p className="room-hint">
                    点「开始说话」才会申请使用麦克风。只在本机转写前 20
                    秒，先核对文字再提问。
                  </p>
                </>
              )}
              <LocalReadout
                signal={signal}
                className="room-alternate"
                title="朗读本文"
                text={text}
              />
              {support?.audio && (
                <>
                  <input
                    ref={picker}
                    type="file"
                    hidden
                    accept={clipAccept}
                    autoComplete="off"
                    onChange={(e) => {
                      const selected = e.currentTarget.files?.[0];
                      e.currentTarget.value = "";
                      if (!selected || signal.aborted) return;
                      if (!clipKind(selected)) return report(invalidClip);
                      report("");
                      select(selected);
                    }}
                  />
                  <button
                    className="room-alternate"
                    type="button"
                    onClick={() => picker.current?.click()}
                  >
                    <i className="ri ri-voice" aria-hidden />
                    选择一段语音
                  </button>
                </>
              )}
              <p role="status" className="room-hint">
                {!support ? (
                  "正在检查本机能力…"
                ) : (
                  <>
                    {!support.live &&
                      (support.audio
                        ? "当前页面无法直接录音，可选择已有语音。"
                        : offlineSpeechUnavailable)}
                    {support.audio &&
                      "支持 WAV 或 M4A 文件，20 秒、4 MB 以内。"}
                    {support.text
                      ? "提问或总结时，本机模型只读取当前文章和你确认的问题。"
                      : support.live || support.audio
                        ? "本机问答未就绪，可核对转写并查找原话。"
                        : "可用文字查找。"}
                  </>
                )}
              </p>
              <p className="room-hint">
                录音和问题不上传，关闭或离开页面即清空。
              </p>
              {support && (
                <div className="room-shortcuts">
                  <button
                    type="button"
                    className="text-link"
                    onClick={() => reset("typed")}
                  >
                    {support.text ? "输入问题" : "查找本文"}
                  </button>
                  {support.text && (
                    <button
                      type="button"
                      className="text-link"
                      onClick={() => void run("summary")}
                    >
                      总结本文
                    </button>
                  )}
                </div>
              )}
            </>
          ) : null}
          <footer className="room-actions">
            <button
              type="button"
              onClick={
                busy || (!file && !editing) ? close : () => reset("start")
              }
            >
              {busy ? "停止并关闭" : file || editing ? "返回" : "取消"}
            </button>
            {finish && (
              <button type="button" onClick={finish}>
                说完了
              </button>
            )}
            {!busy &&
              (file ? (
                <button type="button" onClick={() => void run("transcribe")}>
                  在本机转写
                </button>
              ) : editing ? (
                <button
                  type="button"
                  disabled={!questionSchema.safeParse(draft.trim()).success}
                  onClick={support?.text ? () => void run("ask") : find}
                >
                  {support?.text ? "向伴读提问" : "在本文查找原话"}
                </button>
              ) : (
                <button type="button" onClick={() => reset("lookup")}>
                  查找已加载内容
                </button>
              ))}
          </footer>
        </>
      )}
    </Modal>
  );
}

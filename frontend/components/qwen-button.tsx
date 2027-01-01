"use client";

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { captureWave, captureWaveAvailable } from "@/lib/offline-speech";
import { stopReadout } from "@/lib/local-readout";
import { readVoice, type VoiceGrant } from "@/lib/voice";
import {
  readQwen,
  readOutput,
  sameOutput,
  outputLabel,
  type VoiceOutput,
  confirmQwen,
  previewQwen,
  cancelQwen,
  playPcm,
  qwenMessage,
  qwenSetupHint,
  passages,
  type Qwen,
  type Offer,
} from "@/lib/qwen-voice";
import { Modal } from "./dialog";
import s from "./reading-access.module.css";
import v from "./qwen.module.css";

type Props = {
  className: string;
  disabled?: boolean;
  scope?: string;
  signal?: AbortSignal;
} & (
  | {
      text: string;
      accept?: never;
      hasText?: never;
      output?: VoiceOutput;
      title?: string;
    }
  | {
      text?: never;
      accept: (value: string) => void;
      hasText: boolean;
      output?: never;
      title?: never;
    }
);
export function QwenButton(props: Props) {
  const [open, set] = useState(false);
  return (
    <>
      <button
        className={props.className}
        type="button"
        aria-haspopup="dialog"
        disabled={props.disabled}
        title={
          props.output
            ? outputLabel(props.output) + " · " + props.output.model
            : undefined
        }
        onClick={() => {
          if (!props.signal?.aborted) {
            stopReadout();
            set(true);
          }
        }}
      >
        {props.accept ? "千问输入" : (props.title ?? "千问朗读")}
      </button>
      {open && !props.disabled && (
        <VoiceDialog
          key={props.text ?? props.scope}
          {...props}
          close={() => set(false)}
        />
      )}
    </>
  );
}

type Phase =
  | "loading"
  | "ready"
  | "opening"
  | "recording"
  | "review"
  | "sending"
  | "playing"
  | "replay"
  | "error";
function VoiceDialog({
  text,
  accept,
  hasText,
  output,
  signal: outer,
  close,
}: Props & { close: () => void }) {
  const parts = passages(text ?? "");
  const [index, select] = useState(0);
  const [stage, show] = useState<Phase>("loading");
  const [message, notify] = useState("");
  const [offer, setOffer] = useState<Offer>();
  const [answer, receive] = useState("");
  const [seconds, tick] = useState(0);
  const ctl = useRef<AbortController | null>(null);
  const stop = useRef<(() => void) | undefined>(undefined);
  const config = useRef<Qwen | VoiceOutput | null>(null);
  const provider = output ? outputLabel(output) : "千问";
  const microphone = useRef<VoiceGrant | null>(null);
  const pending = useRef<Offer | undefined>(undefined);
  const audio = useRef<Uint8Array | undefined>(undefined);
  const segment = parts[index];
  const input = !!accept;
  const dispose = useCallback(() => {
    ctl.current?.abort();
    ctl.current = null;
    if (pending.current) cancelQwen(pending.current);
    pending.current = undefined;
    audio.current?.fill(0);
    audio.current = undefined;
  }, []);
  const fail = useCallback(
    (e: unknown) => {
      dispose();
      notify(typeof e === "string" ? e : qwenMessage(e, output));
      show("error");
    },
    [dispose, output],
  );
  const closeRef = useRef(close);
  useLayoutEffect(() => {
    closeRef.current = close;
  });
  useLayoutEffect(() => {
    const request = new AbortController();
    const { signal } = request;
    ctl.current = request;
    const exit = () => {
      dispose();
      closeRef.current();
    };
    const hide = () => {
      if (document.hidden) exit();
    };
    outer?.addEventListener("abort", exit);
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", exit);
    let checking = false;
    async function sync() {
      if (signal.aborted || checking) return;
      checking = true;
      try {
        const [q, mic] = await Promise.all([
          output ? readOutput(signal) : readQwen(signal),
          input ? readVoice(signal) : null,
        ]);
        if (signal.aborted) return;
        const hint =
          q.schema_version === "voice.output.v1"
            ? !output || !sameOutput(output, q) || q.service === "local"
              ? "朗读设置已改变，请重新打开。"
              : ""
            : qwenSetupHint(q, mic?.enabled === false);
        if (hint) fail(hint);
        else if (input && !captureWaveAvailable())
          fail("此浏览器无法录音。请改用文字输入。");
        else if (
          config.current &&
          (config.current.revision !== q.revision ||
            mic?.revision !== microphone.current?.revision)
        )
          fail("设置已改变，请重新打开语音。");
        else if (!config.current) {
          config.current = q;
          microphone.current = mic;
          show("ready");
        }
      } catch (e) {
        if (!signal.aborted) fail(e);
      } finally {
        checking = false;
      }
    }
    void sync();
    const poll = window.setInterval(() => void sync(), 2000);
    return () => {
      window.clearInterval(poll);
      outer?.removeEventListener("abort", exit);
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", exit);
      config.current = null;
      dispose();
    };
  }, [input, output, outer, dispose, fail]);
  useEffect(() => {
    if (stage !== "recording") return;
    const started = performance.now();
    const id = window.setInterval(
      () =>
        tick(Math.min(20, Math.floor((performance.now() - started) / 1000))),
      250,
    );
    return () => window.clearInterval(id);
  }, [stage]);

  async function prepare() {
    const signal = ctl.current?.signal;
    const q = config.current;
    if (!signal || signal.aborted || !q || stage !== "ready") return;
    try {
      show("opening");
      let ticket: Offer;
      if (microphone.current) {
        const mic = microphone.current;
        const current = await readVoice(signal);
        signal.throwIfAborted();
        if (!current.enabled || mic.revision !== current.revision)
          return fail("麦克风授权已变更。");
        const recorder = captureWave(signal, () => {
          if (!signal.aborted) show("recording");
        });
        stop.current = recorder.stop;
        const file = await recorder.result;
        show("loading");
        const wav = new Uint8Array(await file.arrayBuffer());
        if (signal.aborted) {
          wav.fill(0);
          return;
        }
        audio.current = wav;
        ticket = await previewQwen(q, signal, {
          wav,
          microphone: mic.revision,
        });
      } else ticket = await previewQwen(q, signal, { text: segment });
      if (signal.aborted) {
        cancelQwen(ticket);
        return;
      }
      pending.current = ticket;
      setOffer(ticket);
      show("review");
    } catch (e) {
      if (!signal.aborted) fail(e);
    }
  }
  async function send() {
    const signal = ctl.current?.signal;
    if (
      !offer ||
      pending.current !== offer ||
      !signal ||
      signal.aborted ||
      stage !== "review"
    )
      return;
    show("sending");
    try {
      const reply = await confirmQwen(offer, signal);
      if (output && !sameOutput(output, await readOutput(signal)))
        return fail("朗读设置已改变，请重新打开。");
      signal.throwIfAborted();
      pending.current = undefined;
      audio.current?.fill(0);
      audio.current = undefined;
      if (input) receive(reply.transcript);
      else
        audio.current = Uint8Array.from(atob(reply.audio), (c) =>
          c.charCodeAt(0),
        );
      show("replay");
    } catch (e) {
      if (!signal.aborted) fail(e);
    }
  }
  async function listen() {
    const signal = ctl.current?.signal;
    if (!audio.current || !signal || signal.aborted) return;
    try {
      show("playing");
      if (output && !sameOutput(output, await readOutput(signal)))
        return fail("朗读设置已改变，请重新打开。");
      signal.throwIfAborted();
      await playPcm(
        input ? audio.current.subarray(44) : audio.current,
        input ? 16000 : 24000,
        signal,
      );
      if (!signal.aborted) show(input ? "review" : "replay");
    } catch {
      if (!signal.aborted) fail("无法在此播放，请核对浏览器音频权限。");
    }
  }
  function move(i: number) {
    audio.current?.fill(0);
    audio.current = undefined;
    select(i);
    setOffer(undefined);
    show("ready");
  }
  return (
    <Modal
      title={input ? "千问语音输入" : output ? "语音朗读" : "千问朗读"}
      variant={s.dialog}
      onClose={close}
    >
      <p>
        {output
          ? provider + " · " + output.model
          : "千问 Audio 3.1 Realtime Plus · 北京"}{" "}
        · 按量计费
      </p>
      {stage === "error" ? (
        <p className={s.warning} role="alert">
          {message}
        </p>
      ) : (
        <>
          {stage === "loading" && <p role="status">正在本机核对…</p>}
          {!input && (
            <>
              <p>
                第 {index + 1} / {parts.length} 段 · 逐段确认
              </p>
              <blockquote className={v.quote}>
                {offer?.text ?? segment}
              </blockquote>
            </>
          )}
          {stage === "ready" && (
            <p>
              {input
                ? "录音最长 20 秒。可先试听，确认前不上传给千问。"
                : "请先核对朗读内容。每次仅发送这一段，不附带历史记录。"}
            </p>
          )}
          {stage === "opening" && (
            <p role="status">
              {input ? "正在准备麦克风…" : "正在本机准备预览…"}
            </p>
          )}
          {stage === "recording" && (
            <p role="status">正在录音 · {seconds} / 20 秒</p>
          )}
          {stage === "review" && offer && (
            <p>
              {input
                ? "将发送这段 " +
                  (offer.milliseconds / 1000).toFixed(1) +
                  " 秒录音给千问转写。"
                : "将发送上面这段文字给" + provider + "朗读。"}
              可能包含个人信息，请确认可以发送。费用按服务商实际用量计算，取消无法撤回已发送的内容。
            </p>
          )}
          {stage === "sending" && (
            <p role="status">
              已提交本次请求，等待{provider}返回。取消后不会继续使用结果。
            </p>
          )}
          {stage === "playing" && <p role="status">正在播放，关闭即停止。</p>}
          {stage === "replay" &&
            (input ? (
              <>
                <blockquote className={v.quote}>{answer}</blockquote>
                <p>
                  {hasText ? "转写会追加到已有草稿。" : ""}
                  填入后仍可编辑，核对后再提问。
                </p>
              </>
            ) : (
              <p>已收到朗读音频，重复播放不会再调用服务。</p>
            ))}
        </>
      )}
      <div className={v.actions}>
        <button type="button" className={s.action} onClick={close}>
          {stage === "playing" ? "停止并关闭" : "关闭"}
        </button>
        {!input &&
          parts.length > 1 &&
          (stage === "ready" || stage === "replay") && (
            <>
              <button
                type="button"
                disabled={!index}
                className={s.action}
                onClick={() => move(index - 1)}
              >
                上一段
              </button>
              <button
                type="button"
                disabled={index + 1 === parts.length}
                className={s.action}
                onClick={() => move(index + 1)}
              >
                下一段
              </button>
            </>
          )}
        {stage === "ready" && (
          <button
            type="button"
            className={s.primary}
            onClick={() => void prepare()}
          >
            {input ? "开始录音" : "核对这一段"}
          </button>
        )}
        {stage === "recording" && (
          <button
            className={s.primary}
            type="button"
            onClick={() => {
              show("loading");
              stop.current?.();
            }}
          >
            停止录音
          </button>
        )}
        {stage === "review" && (
          <>
            {input && (
              <button
                className={s.action}
                type="button"
                onClick={() => void listen()}
              >
                本机试听
              </button>
            )}
            <button
              className={s.primary}
              type="button"
              onClick={() => void send()}
            >
              确认发送并按量调用
            </button>
          </>
        )}
        {stage === "replay" &&
          (accept ? (
            <button
              type="button"
              className={s.primary}
              onClick={() => {
                accept(answer);
                close();
              }}
            >
              填入提问草稿
            </button>
          ) : (
            <button
              type="button"
              className={s.primary}
              onClick={() => void listen()}
            >
              播放朗读
            </button>
          ))}
      </div>
    </Modal>
  );
}

"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  changeVoice,
  dictate,
  prepareVoice,
  readVoice,
  voiceMessage,
  type Engine,
  type VoiceGrant,
} from "@/lib/voice";
import { QwenButton } from "../qwen-button";
import { Icon, Panel } from "./panels";
import { ReadError } from "@/lib/client";
import { stopReadout } from "@/lib/local-readout";
import s from "./rail.module.css";

type Step =
  | "loading"
  | "permission"
  | "saving"
  | "testing"
  | "ready"
  | "opening"
  | "recording"
  | "processing"
  | "problem";
type Props = {
  scope: string;
  hasText: boolean;
  disabled: boolean;
  accept: (text: string) => void;
};

export function VoiceButton({ disabled, ...props }: Props) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        className={s.voice}
        aria-label="语音输入"
        aria-haspopup="dialog"
        title="本机转写，核对后再提问"
        disabled={disabled}
        onClick={() => {
          stopReadout();
          setOpen(true);
        }}
      >
        <span>
          <Icon name="voice" />
        </span>
        本机语音
      </button>
      <QwenButton className={s.chip} disabled={disabled || !props.scope}
        accept={props.accept} hasText={props.hasText} scope={props.scope} />
      {open &&
        !disabled &&
        (props.scope ? (
          <VoiceCapture {...props} close={() => setOpen(false)} />
        ) : (
          <Panel
            title="先选要问的原文"
            icon="voice-3655"
            onClose={() => setOpen(false)}
            footer={
              <button
                className={s.primary}
                type="button"
                onClick={() => setOpen(false)}
              >
                回到原文
              </button>
            }
          >
            <p>
              如果文章有「摘记原句」，请先点它打开原文，然后点段落或选中一句话，选择「用原句问伴读」。没有可核对的原文时，暂不能围绕这篇文章提问。
            </p>
            <p className={s.hint}>
              也可以从「今日阅读」直接用语音查本机资料库。当前没有录音。
            </p>
          </Panel>
        ))}
    </>
  );
}

function Clock() {
  const [elapsed, set] = useState(0);
  useEffect(() => {
    const start = performance.now();
    const timer = setInterval(
      () => set(Math.min(20, Math.floor((performance.now() - start) / 1000))),
      250,
    );
    return () => clearInterval(timer);
  }, []);
  return (
    <span className={s.elapsed}>
      {String(elapsed).padStart(2, "0")} / 20 秒
    </span>
  );
}

function VoiceCapture({
  scope,
  hasText,
  accept,
  close,
}: Omit<Props, "disabled"> & { close: () => void }) {
  const [grant, assign] = useState<VoiceGrant>();
  const [step, set] = useState<Step>("loading");
  const [message, notice] = useState("");
  const [reopen, freshPage] = useState(false);
  const [engine, choose] = useState<Engine>();
  const current = useRef<AbortController | null>(null);
  const done = useRef<(() => void) | null>(null);
  const dismiss = useRef(close);
  useLayoutEffect(() => {
    dismiss.current = close;
  }, [close]);
  function cancel() {
    current.current?.abort();
    done.current = null;
    close();
  }

  // The host keys this component by the exact active reading target. Closing,
  // losing a session, changing the selection or leaving never installs a draft.
  useLayoutEffect(() => {
    const leave = () => {
      current.current?.abort();
      dismiss.current();
    };
    const hide = () => {
      if (document.hidden) leave();
    };
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", leave);
    window.addEventListener("offline", leave);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", leave);
      window.removeEventListener("offline", leave);
      current.current?.abort();
      current.current = null;
      done.current = null;
    };
  }, []);

  function work(task: (signal: AbortSignal) => Promise<void>) {
    if (current.current) return;
    const active = new AbortController();
    current.current = active;
    void task(active.signal)
      .catch((error: unknown) => {
        if (active.signal.aborted) return;
        freshPage(
          error instanceof ReadError &&
            ["voice_page", "voice_device"].includes(error.code),
        );
        notice(voiceMessage(error));
        set("problem");
      })
      .finally(() => {
        if (current.current === active) {
          current.current = null;
          done.current = null;
        }
      });
  }
  async function prepare(value: VoiceGrant, signal: AbortSignal) {
    signal.throwIfAborted();
    assign(value);
    if (!value.enabled) {
      set("permission");
      return;
    }
    set("testing");
    const mode = await prepareVoice(value, signal);
    signal.throwIfAborted();
    choose(mode);
    set("ready");
  }
  function check() {
    set("loading");
    work(async (signal) => prepare(await readVoice(signal), signal));
  }
  useEffect(() => {
    work(async (signal) => prepare(await readVoice(signal), signal));
  }, []);
  function enable() {
    if (!grant || step !== "permission") return;
    set("saving");
    work(async (signal) =>
      prepare(await changeVoice(grant, true, signal), signal),
    );
  }
  function start() {
    if (!grant || !engine || step !== "ready") return;
    set("opening");
    work(async (signal) => {
      const text = await dictate(
        grant,
        engine,
        signal,
        (finish) => {
          done.current = finish;
          set("recording");
        },
        () => set("processing"),
      );
      signal.throwIfAborted();
      accept(text);
      close();
    });
  }

  const waiting =
    step === "opening" ||
    step === "processing" ||
    step === "testing" ||
    step === "saving" ||
    step === "loading";
  const title = {
    loading: "核对语音设置",
    permission: "允许本机语音输入？",
    saving: "正在保存",
    testing: "检查本机中文识别",
    ready: "语音输入",
    opening: "等待麦克风",
    recording: "正在听",
    processing: "正在本机转写",
    problem: "本次没有填入文字",
  }[step];
  return (
    <Panel
      title={title}
      icon="voice-3655"
      size="confirm"
      onClose={cancel}
      footer={
        <>
          <button type="button" onClick={cancel}>
            {step === "recording" ? "放弃录音" : "取消"}
          </button>
          {step === "permission" && (
            <button type="button" className={s.primary} onClick={enable}>
              允许本机语音输入
            </button>
          )}
          {step === "ready" && (
            <button type="button" className={s.primary} onClick={start}>
              开始说话
            </button>
          )}
          {step === "recording" && (
            <button
              type="button"
              className={s.primary}
              onClick={() => {
                set("processing");
                done.current?.();
              }}
            >
              停止并转写
            </button>
          )}
          {step === "problem" && (
            <button type="button" className={s.primary} onClick={check}>
              重新检查
            </button>
          )}
        </>
      }
    >
      <div className={s.voiceScope}>提问范围 · {scope}</div>
      {step === "permission" && (
        <>
          <p>
            仅在你点击「开始说话」后请求麦克风。每次最多 20
            秒，声音只在这台电脑上转写，不保存录音。
          </p>
          <p className={s.hint}>
            此选择会保存在拾知，可在「设置 →
            权限管理」关闭。系统和浏览器权限需要另行允许。
          </p>
        </>
      )}
      {step === "ready" && (
        <>
          <strong>
            {engine === "mac"
              ? "这台 Mac 已具备本机中文转写能力"
              : "浏览器已具备本机中文识别能力"}
          </strong>
          <p>
            只转写前 20 秒。
            {engine === "mac"
              ? "声音会交给这台 Mac 的拾知本机服务转写。"
              : "声音只在浏览器中处理。"}
            不会保存录音，也不会发给外部服务。
          </p>
          <p className={s.hint}>
            {hasText ? "文字会追加到现有问题后。" : ""}
            停止后可以编辑文字，核对前不会提问。
          </p>
        </>
      )}
      {step === "recording" && (
        <div className={s.recorder}>
          <span aria-hidden />
          请说出你的问题
          <Clock />
        </div>
      )}
      {waiting && (
        <p role="status">
          {step === "opening"
            ? "请在浏览器里允许使用麦克风。看到「正在听」后再说话。"
            : step === "testing"
              ? "仅检查已安装的识别能力。首次准备可能需要几十秒，不会下载模型或开始录音。"
              : step === "processing"
                ? "正在把刚才的语音转成文字。取消将放弃本次输入。"
                : step === "saving"
                  ? "正在保存本机语音设置…"
                  : "正在读取本机设置…"}
        </p>
      )}
      {step === "problem" && (
        <p className={s.warn} role="alert">
          {message}
        </p>
      )}
      {step === "problem" && reopen && (
        <a
          href="/today"
          target="_blank"
          rel="noopener noreferrer"
          className={s.link}
        >
          在新标签中打开今日阅读
        </a>
      )}
    </Panel>
  );
}

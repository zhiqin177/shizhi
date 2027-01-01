"use client";

import { useEffect, useRef, useState } from "react";
import {
  changeVoice,
  prepareVoice,
  readVoice,
  voiceMessage,
  type VoiceGrant,
} from "@/lib/voice";
import { QwenSettings } from "./qwen-settings";
import { Modal } from "./dialog";
import { ReadError } from "@/lib/client";
import s from "./reading-access.module.css";

export function VoiceSettings({
  changed,
  close,
  inline = false,
  saving,
}: {
  inline?: boolean;
  saving?: (pending: boolean) => void;
  changed: (message: string) => void;
  close: () => void;
}) {
  const [grant, setGrant] = useState<VoiceGrant>();
  const [status, setStatus] = useState("");
  const [reopen, freshPage] = useState(false);
  const [failure, setFailure] = useState("");
  const [operation, setOperation] = useState<"saving" | "checking">();
  const request = useRef<AbortController | null>(null);
  useEffect(() => {
    const ctl = new AbortController();
    request.current = ctl;
    void readVoice(ctl.signal)
      .then((result) => {
        if (!ctl.signal.aborted) setGrant(result);
      })
      .catch((error) => {
        if (!ctl.signal.aborted) setFailure(voiceMessage(error));
      })
      .finally(() => {
        if (request.current === ctl) request.current = null;
      });
    return () => {
      request.current?.abort();
    };
  }, []);
  function begin(check: boolean) {
    if (!grant || request.current) return;
    const ctl = new AbortController();
    request.current = ctl;
    if (!check) saving?.(true);
    setOperation(check ? "checking" : "saving");
    setStatus("");
    freshPage(false);
    setFailure("");
    void (async () => {
      if (check) {
        const engine = await prepareVoice(grant, ctl.signal);
        if (!ctl.signal.aborted)
          setStatus(
            engine === "mac"
              ? "Mac 已有本机中文转写能力。没有录音。"
              : "浏览器已有本机中文识别能力。没有录音。",
          );
      } else {
        const result = await changeVoice(grant, !grant.enabled, ctl.signal);
        if (!ctl.signal.aborted) {
          close();
          changed(
            result.enabled
              ? "已允许语音输入。点击伴读栏的麦克风即可开始。"
              : "已关闭语音输入。浏览器的麦克风权限可在站点设置中管理。",
          );
        }
      }
    })()
      .catch((error) => {
        if (!ctl.signal.aborted) {
          freshPage(
            error instanceof ReadError &&
              ["voice_page", "voice_device"].includes(error.code),
          );
          setFailure(voiceMessage(error));
          if (!check) setGrant(undefined);
        }
      })
      .finally(() => {
        if (request.current === ctl) {
          request.current = null;
          if (!ctl.signal.aborted) {
            setOperation(undefined);
            if (!check) saving?.(false);
          }
        }
      });
  }
  const busy = !!operation;
  const content = (
    <>
      <p>
        只在点击伴读栏的麦克风后录音，每次最多 20
        秒。默认在本机转写。若已在「模型与服务」验证并启用语音模型，点停止或按回车会把这段录音发给该模型，可能计费。
      </p>
      <p>转写后可以修改或补充。点击发送或按回车才会提问。</p>
      {grant ? (
        <div className={s.row}>
          <div className={s.copy}>
            <strong>
              {grant.enabled ? "拾知已允许语音输入" : "拾知已关闭语音输入"}
            </strong>
            <p>浏览器和系统的麦克风权限单独管理。这里不会开始录音。</p>
          </div>
          {grant.enabled && (
            <button
              className={s.link}
              disabled={busy}
              onClick={() => begin(true)}
              type="button"
            >
              {operation === "checking" ? "正在检查…" : "检查本机转写"}
            </button>
          )}
        </div>
      ) : (
        !failure && <p role="status">正在读取语音设置…</p>
      )}
      {status && (
        <p role="status" className={s.help}>
          {status}
        </p>
      )}
      {failure && (
        <p role="alert" className={s.warning}>
          {failure}
          {!grant && " 请关闭后重新核对。"}
        </p>
      )}
      {reopen && (
        <a
          href="/today"
          target="_blank"
          rel="noopener noreferrer"
          className={s.link}
        >
          在新标签中打开今日阅读
        </a>
      )}
      {!inline && <QwenSettings changed={changed} />}
      <footer className={s.footer}>
        <button
          className={s.action}
          type="button"
          disabled={operation === "saving"}
          onClick={close}
        >
          关闭窗口
        </button>
        {grant && (
          <button
            type="button"
            className={s.primary}
            disabled={busy}
            onClick={() => begin(false)}
          >
            {operation === "saving"
              ? "正在保存…"
              : grant.enabled
                ? "关闭语音输入"
                : "允许语音输入"}
          </button>
        )}
      </footer>
    </>
  );
  if (inline) return content;
  return (
    <Modal
      title="电脑语音输入与朗读"
      onClose={() => {
        if (operation !== "saving") close();
      }}
      variant={s.dialog}
    >
      {content}
    </Modal>
  );
}

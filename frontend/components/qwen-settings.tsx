"use client";
import { useState, useRef, useEffect } from "react";
import { readQwen, saveQwen, qwenMessage, type Qwen } from "@/lib/qwen-voice";
import s from "./reading-access.module.css";
import v from "./qwen.module.css";

export function QwenSettings({
  changed,
  pending,
}: {
  pending?: (saving: boolean) => void;
  changed: (message: string) => void;
}) {
  const [config, set] = useState<Qwen>();
  const [failure, fail] = useState("");
  const [saving, busy] = useState(false);
  const [message, show] = useState("");
  const key = useRef<HTMLInputElement>(null);
  const ctl = useRef<AbortController | null>(null);
  useEffect(() => {
    const request = new AbortController();
    ctl.current = request;
    void readQwen(request.signal)
      .then((data) => {
        if (!request.signal.aborted) set(data);
      })
      .catch((e) => {
        if (!request.signal.aborted) fail(qwenMessage(e));
      });
    return () => request.abort();
  }, []);
  function save(enabled: boolean, clear = false) {
    const signal = ctl.current?.signal;
    if (!config || !key.current || !signal || signal.aborted || saving) return;
    if (clear && !window.confirm("清除这台电脑保存的千问语音密钥并停用千问？"))
      return;
    const value = enabled ? key.current.value.trim() : "";
    if (enabled && !value && !config.has_key) {
      fail("请先填写千问北京地域密钥。");
      return;
    }
    busy(true);
    pending?.(true);
    fail("");
    show("");
    key.current.value = "";
    void saveQwen(config, enabled, value, clear, signal)
      .then((data) => {
        if (signal.aborted) return;
        set(data);
        const text = clear
          ? "千问密钥已清除。"
          : data.enabled
            ? "千问配置已保存，尚未调用或验证密钥。"
            : "千问已停用，密钥保留在本机。";
        show(text);
        changed(text);
      })
      .catch((e) => {
        if (!signal.aborted) fail(qwenMessage(e));
      })
      .finally(() => {
        if (!signal.aborted) {
          busy(false);
          pending?.(false);
        }
      });
  }
  return (
    <section className={v.settings}>
      <h3>千问语音 · 输入与朗读</h3>
      <p>
        Audio 3.1 Realtime Plus ·
        北京地域。每次确认后只发送本次录音或选定的朗读文字。按量计费，关闭后仍可用本机语音。
      </p>
      {config && (
        <>
          <p>
            {config.enabled ? "千问已启用" : "千问已停用"} ·{" "}
            {config.metered
              ? "可逐次确认费用"
              : "需在权限管理中单独允许按量调用"}
          </p>
          <label>
            千问专用 API 密钥
            <input
              type="password"
              ref={key}
              disabled={saving}
              autoComplete="new-password"
              spellCheck={false}
              maxLength={512}
              placeholder={
                config.has_key
                  ? "已保存，留空可沿用"
                  : "仅保存在这台电脑的服务端"
              }
            />
          </label>
          <div className={v.actions}>
            <button
              className={s.primary}
              type="button"
              disabled={saving}
              onClick={() => save(true)}
            >
              {config.enabled ? "保存千问配置" : "保存并启用千问"}
            </button>
            {config.enabled && (
              <button
                className={s.action}
                type="button"
                disabled={saving}
                onClick={() => save(false)}
              >
                停用千问
              </button>
            )}
            {config.has_key && (
              <button
                className={s.link}
                type="button"
                disabled={saving}
                onClick={() => save(false, true)}
              >
                清除密钥
              </button>
            )}
          </div>
        </>
      )}
      {message && <p role="status">{message}</p>}
      {failure && (
        <p role="alert" className={s.warning}>
          {failure}
        </p>
      )}
    </section>
  );
}

"use client";

import { useState } from "react";
import { ReadError } from "@/lib/client";
import { readHub, type ModelHub } from "@/lib/model-hub";
import {
  probe,
  readSetup,
  storeVoice,
  type Setup,
} from "@/lib/settings-connection";
import { Modal } from "../dialog";
import { useAction, useDirty, useRead } from "../use-work";
import { Icon, Pending, Toggle } from "./controls";
import s from "./settings.module.css";
import v from "./services.module.css";

type Props = {
  hub: ModelHub;
  close: () => void;
  reload: () => void;
  done: (next: ModelHub, message: string) => void;
};

// Separate legacy credential, never used to populate a general Bailian directory.
export function LegacyQwen(props: Props) {
  const setup = useRead("settings:legacy-qwen", async (signal) => {
    const result = await readSetup(signal);
    if (result.cfg.revision !== props.hub.config_revision)
      throw new ReadError("stale", 409);
    return result;
  });
  return setup.data ? (
    <QwenForm {...props} setup={setup.data} />
  ) : (
    <Modal
      title="原千问语音"
      variant={v.modal + " " + v.api}
      onClose={props.close}
    >
      <Pending error={setup.error} retry={props.reload} />
    </Modal>
  );
}

function QwenForm({ setup, done, close, reload }: Props & { setup: Setup }) {
  const op = useAction();
  const { qwen, cfg } = setup;
  const [key, change] = useState("");
  const [on, set] = useState(qwen.enabled);
  const [clear, remove] = useState(false);
  const [tested, result] = useState(false);
  const dirty = key !== "" || on !== qwen.enabled;
  const canLeave = useDirty(dirty || op.busy);
  const dismiss = () => {
    if (!op.busy) {
      if (clear) remove(false);
      else close();
    }
  };
  const reset = () => {
    if (!op.blocked) op.clear();
    result(false);
  };
  const ready = !!key || qwen.has_key;
  function save() {
    void op.submit(
      async () => {
        const signal = new AbortController().signal;
        const revision = await storeVoice(
          qwen,
          { key, enabled: on },
          clear,
          signal,
        );
        const next = await readHub(signal);
        if (next.config_revision !== revision)
          throw new ReadError("stale", 409);
        return next;
      },
      (next) =>
        done(next, clear ? "原千问语音密钥已移除。" : "原千问语音配置已保存。"),
    );
  }
  return (
    <Modal title="原千问语音" variant={v.modal + " " + v.api} onClose={dismiss}>
      <p>原专用密钥仅用于千问语音，不会用于读取百炼目录或其他任务。</p>
      <div className={v.field}>
        <label htmlFor="legacy-voice-key">百炼北京地域 · 千问语音密钥</label>
        <div className={v.fieldBox}>
          <input
            type="password"
            id="legacy-voice-key"
            spellCheck={false}
            autoComplete="new-password"
            maxLength={512}
            disabled={op.disabled || clear}
            value={key}
            onChange={(e) => {
              reset();
              change(e.target.value.trim());
            }}
            placeholder={
              qwen.has_key ? "已保存，留空保持不变" : "输入语音专用密钥"
            }
          />
        </div>
      </div>
      <div className={v.enable}>
        <div>
          <strong>启用原千问语音</strong>
          <small>{qwen.model}</small>
        </div>
        <Toggle
          label="启用原千问语音"
          on={on}
          disabled={op.disabled || clear}
          change={() => {
            reset();
            set(!on);
          }}
        />
      </div>
      <div
        className={v.notice}
        data-error={!!op.error || clear}
        role={op.error ? "alert" : "status"}
      >
        <Icon name="shield" />
        <span>
          {op.error?.message ||
            (clear
              ? "将清除原专用密钥并停用旧语音接口。"
              : tested
                ? "测试短句已正确转写。"
                : cfg.metered_allowed
                  ? "测试发送一段合成短句，可能计费，不使用麦克风。"
                  : "测试前需在「权限管理」允许按量调用。")}
        </span>
        {op.blocked ? (
          <button
            className={s.link}
            type="button"
            onClick={() => {
              if (canLeave()) reload();
            }}
          >
            重新载入
          </button>
        ) : (
          !clear && (
            <button
              type="button"
              className={s.btn}
              disabled={
                op.disabled || !cfg.metered_allowed || (!key && !qwen.enabled)
              }
              onClick={() =>
                void op.submit(
                  () =>
                    probe(
                      setup,
                      { kind: "qwen", draft: { key, enabled: on } },
                      new AbortController().signal,
                    ),
                  () => result(true),
                )
              }
            >
              验证一次
            </button>
          )
        )}
      </div>
      <div className={s.footer + " " + v.footer}>
        {!clear && qwen.has_key && (
          <button
            type="button"
            className={v.remove}
            disabled={op.disabled}
            onClick={() => {
              reset();
              remove(true);
            }}
          >
            移除专用密钥
          </button>
        )}
        <button
          type="button"
          className={s.btn}
          onClick={dismiss}
          disabled={op.busy}
        >
          {clear ? "保留密钥" : "返回"}
        </button>
        <button
          type="button"
          className={s.primary}
          data-danger={clear}
          onClick={save}
          disabled={op.disabled || (!clear && (!dirty || !ready))}
        >
          {clear ? "确认移除" : "保存配置"}
        </button>
      </div>
    </Modal>
  );
}

"use client";

import { useState } from "react";
import {
  afterSetup,
  loadBundle,
  saveBundle,
  taskDirty,
  voiceDirty,
  type Bundle,
  type VoicePatch,
} from "@/lib/settings-bundle";
import { type ModelPatch, type Task, type Picked } from "@/lib/settings-models";
import { shortModel, validModel, type Tab } from "@/lib/settings-connection";
import { type VoiceInput, type VoiceEngine } from "@/lib/voice-input";
import { type ModelPreference, modelGroups } from "@/lib/model-task-targets";
import { Modal } from "../dialog";
import { useRead, useDirty, useAction } from "../use-work";
import { ActionNotice } from "../read-ui";
import { ApiDialog } from "./api-dialog";
import { Row, Pending, Pop, Choices } from "./controls";
import s from "./settings.module.css";
import v from "./services.module.css";

const description: Record<Task, string> = {
  text: "整理资料时优先使用的模型或本机方式。",
  vision: "遇到图片时优先使用的方式。",
  retrieval: "只查找授权范围内的现行原文。",
  rerank: "多问查证时分别比对出处。",
};

function TaskRow({
  row,
  draft,
  choose,
  disabled,
  connect,
}: {
  row: ModelPreference;
  draft?: Picked;
  choose: (choice: Picked) => void;
  disabled: boolean;
  connect: () => void;
}) {
  const current = draft ?? row.selected;
  const waiting = row.needs_confirmation && draft === undefined;
  const options = modelGroups(row);
  const choices = [...options.visible, ...options.unavailable].map((o) => {
    const setup = row.task === "text" && o.key === "api" && !o.selectable;
    return {
      key: o.key,
      label:
        o.key === "api"
          ? o.selectable
            ? shortModel(o.model)
            : "自选 API"
          : o.label,
      detail: setup
        ? "去接入 ›"
        : !o.selectable
          ? o.reason
          : o.key === "api"
            ? "自选 API · " + o.model
            : o.model && o.model !== o.label
              ? o.model
              : undefined,
      disabled: !o.selectable && !setup,
      setup,
    };
  });
  const selected = choices.find((o) => o.key === current);
  const label = row.title + "偏好";
  return (
    <Row
      title={row.title}
      detail={waiting ? "原选择已变更，请重新核对。" : description[row.task]}
    >
      <Pop
        label={label}
        value={
          <span title={selected?.detail}>{selected?.label ?? "待核对"}</span>
        }
        disabled={disabled}
      >
        {(close) => (
          <div className={v.menu}>
            <Choices
              label={label}
              selected={current}
              options={choices}
              onSelect={(id) => {
                close();
                if (choices.find((c) => c.key === id)?.setup) connect();
                else choose(id);
              }}
            />
            {row.task === "text" && (
              <div className={s.explain}>
                只设置偏好，使用前核对账号及调用权限。
              </div>
            )}
          </div>
        )}
      </Pop>
    </Row>
  );
}

function VoiceChoice({
  input,
  change,
  value,
  disabled,
  connect,
}: {
  input: VoiceInput;
  change: (choice: VoicePatch) => void;
  value?: VoicePatch;
  disabled: boolean;
  connect: (tab: Tab) => void;
}) {
  const current = value?.engine ?? input.effective;
  const target = value?.model ?? input.api_model;
  const options = [
    { key: "local", label: "本机转写", ready: true },
    { key: "qwen", label: "千问语音", ready: input.qwen_ready },
    {
      key: "api",
      label: input.api_ready
        ? shortModel(target || input.api_model)
        : "自选 API",
      ready: input.api_ready,
    },
  ] as const;
  const pending = input.preferred !== "local" && !input.verified && !value;
  return (
    <Row
      title="语音输入"
      detail={
        pending
          ? "原语音配置需重查，当前使用本机。"
          : "将录音转成文字。模型不可用时在本机转写。"
      }
    >
      <Pop
        preferAbove
        label="转写模型"
        value={
          <span title={current === "api" ? target : undefined}>
            {options.find((o) => o.key === current)?.label}
          </span>
        }
        disabled={disabled}
      >
        {(close) => (
          <div className={v.menu}>
            <div role="menu" aria-label="语音输入方式">
              {options.map((o) => (
                <button
                  key={o.key}
                  type="button"
                  className={s.option}
                  role="menuitemradio"
                  aria-checked={current === o.key}
                  onClick={() => {
                    close();
                    if (!o.ready) connect(o.key);
                    else change({ engine: o.key, model: target });
                  }}
                >
                  <span>{o.label}</span>
                  {!o.ready ? (
                    <small>去接入</small>
                  ) : current === o.key ? (
                    <span aria-hidden="true" className={s.check}>
                      ✓
                    </span>
                  ) : null}
                </button>
              ))}
            </div>
            {input.api_ready && (
              <AudioModel
                target={target}
                current={current}
                confirm={(model) => {
                  change({ engine: "api", model });
                  close();
                }}
              />
            )}
            <div className={s.explain}>仅用于转写，不改变提问模型。</div>
          </div>
        )}
      </Pop>
    </Row>
  );
}

function AudioModel({
  target,
  current,
  confirm,
}: {
  target: string;
  current: VoiceEngine;
  confirm: (model: string) => void;
}) {
  const [model, edit] = useState(target);
  return (
    <details className={v.custom}>
      <summary>指定其他音频模型</summary>
      <div className={s.stack}>
        <input
          value={model}
          onChange={(e) => edit(e.target.value)}
          aria-label="音频模型标识"
          autoComplete="off"
          spellCheck={false}
          maxLength={128}
          placeholder="支持音频输入的模型标识"
        />
        <button
          type="button"
          className={s.btn}
          disabled={
            !validModel.test(model.trim()) ||
            (current === "api" && model.trim() === target)
          }
          onClick={() => confirm(model.trim())}
        >
          选用此模型
        </button>
      </div>
    </details>
  );
}

type Props = {
  close: () => void;
  saved: (message: string) => void;
  refresh: () => void;
};
function ModelForm({
  initial,
  close,
  saved,
  refresh,
  retry,
}: Props & { initial: Bundle; retry: () => void }) {
  const [bundle, update] = useState(initial);
  const { catalog, input } = bundle;
  const [draft, choose] = useState<ModelPatch>({});
  const [voice, setVoice] = useState<VoicePatch>();
  const [connect, go] = useState<Tab>();
  const [hint, notify] = useState("");
  const action = useAction();
  const voiceChanged = voiceDirty(input, voice);
  const willCheck = voiceChanged && voice?.engine !== "local";
  const needsBilling = willCheck && !input?.metered_allowed;
  const dirty = voiceChanged || taskDirty(catalog, draft);
  const canLeave = useDirty(dirty || action.busy);
  const exit = () => {
    if (!action.busy) close();
  };
  const pending = catalog.items.some(
    (r) => r.needs_confirmation && draft[r.task] === undefined,
  );
  function reset() {
    notify("");
    action.clear();
  }
  if (connect)
    return (
      <ApiDialog
        initial={connect}
        close={() => go(undefined)}
        done={(receipt) => {
          refresh();
          go(undefined);
          void action.submit(
            async () =>
              afterSetup(
                bundle,
                await loadBundle(new AbortController().signal),
                receipt.revision,
              ),
            (next) => {
              update(next);
              // A new destination always needs an explicit choice, even with the same display name.
              if (receipt.tabs.includes("api") && draft.text === "api")
                choose({ ...draft, text: undefined });
              if (receipt.tabs.some((tab) => tab === voice?.engine))
                setVoice(undefined);
              notify(receipt.message + " 请在相应任务中选择。");
            },
          );
        }}
      />
    );
  const message = needsBilling
    ? "请先在「权限管理」允许按量调用。"
    : willCheck
      ? "将发送一段合成短句验证转写，可能计费。不使用麦克风。"
      : hint ||
        (pending
          ? "待核对的任务不会自动改用其他服务。"
          : "模型偏好与调用权限分开管理。");
  return (
    <Modal title="模型配置" variant={v.modal + " " + v.models} onClose={exit}>
      <p>按任务选择模型。只会使用你已启用的接口。</p>
      <div className={s.card + " " + v.tasks}>
        {catalog.items.map((row) => (
          <TaskRow
            key={row.task}
            row={row}
            draft={draft[row.task]}
            disabled={action.disabled}
            choose={(selected) => {
              reset();
              choose({ ...draft, [row.task]: selected });
            }}
            connect={() => go("api")}
          />
        ))}
        {input ? (
          <VoiceChoice
            input={input}
            value={voice}
            change={(value) => {
              reset();
              setVoice(value);
            }}
            disabled={action.disabled}
            connect={go}
          />
        ) : (
          <Row title="语音输入" detail="请在本机正式版中设置。">
            <span className={s.secondary}>不可用</span>
          </Row>
        )}
      </div>
      <div className={v.reset}>
        <span role="status">{message}</span>
        <button
          type="button"
          className={s.link}
          disabled={
            action.disabled ||
            !catalog.items.every((row) =>
              row.options.some((o) => o.key === "local" && o.selectable),
            )
          }
          onClick={() => {
            reset();
            choose({
              text: "local",
              vision: "local",
              retrieval: "local",
              rerank: "local",
            });
            setVoice({ engine: "local", model: input?.api_model ?? "" });
          }}
        >
          全部使用本机
        </button>
      </div>
      <ActionNotice
        error={action.error}
        retry={
          action.blocked
            ? () => {
                if (canLeave()) retry();
              }
            : undefined
        }
      />
      <div className={s.footer + " " + v.footer}>
        <button
          type="button"
          className={s.btn}
          onClick={exit}
          disabled={action.busy}
        >
          取消
        </button>
        <button
          type="button"
          className={s.primary}
          disabled={action.disabled || !dirty || needsBilling}
          onClick={() =>
            void action.submit(
              () =>
                saveBundle(bundle, draft, voice, new AbortController().signal),
              saved,
            )
          }
        >
          {action.busy ? "正在核对…" : willCheck ? "验证并保存" : "保存偏好"}
        </button>
      </div>
    </Modal>
  );
}

export function ConfigureModels(props: Props) {
  const result = useRead("settings:models:bundle", loadBundle);
  return result.data ? (
    <ModelForm {...props} initial={result.data} retry={result.reload} />
  ) : (
    <Modal
      title="模型配置"
      onClose={props.close}
      variant={v.modal + " " + v.models}
    >
      <p>正在核对本机可用的处理方式。</p>
      <Pending error={result.error} retry={result.reload} />
    </Modal>
  );
}

"use client";

import { useState } from "react";
import {
  endpoint,
  probe,
  readSetup,
  storeApi,
  storeVoice,
  validModel,
  type ApiDraft,
  type Setup,
  type Tab,
  type VoiceDraft,
} from "@/lib/settings-connection";
import { ReadError } from "@/lib/client";
import { Modal } from "../dialog";
import { useAction, useDirty, useRead } from "../use-work";
import { Choices, Icon, Pending, Pop, Toggle } from "./controls";
import s from "./settings.module.css";
import v from "./services.module.css";

type Props = {
  initial: Tab;
  close: () => void;
  done: (receipt: { message: string; revision: string; tabs: Tab[] }) => void;
};

export function ApiDialog({ initial, close, done }: Props) {
  const current = useRead("settings:api-setup", readSetup);
  return current.data ? (
    <Form
      initial={initial}
      setup={current.data}
      retry={current.reload}
      close={close}
      done={done}
    />
  ) : (
    <Modal title="API 配置" variant={v.modal + " " + v.api} onClose={close}>
      <Pending error={current.error} retry={current.reload} />
    </Modal>
  );
}

function Directory({
  models,
  selected,
  select,
}: {
  models: string[];
  selected: string;
  select: (name: string) => void;
}) {
  const [query, find] = useState("");
  const filtered = models.filter((m) =>
    m.toLowerCase().includes(query.trim().toLowerCase()),
  );
  return (
    <Pop
      label="选择默认模型"
      wide
      value={null}
      onExpanded={(on) => {
        if (!on) find("");
      }}
    >
      {(close) => (
        <div className={s.stack}>
          <input
            aria-label="查找模型"
            data-first=""
            autoComplete="off"
            type="search"
            placeholder="查找模型"
            value={query}
            onChange={(e) => find(e.target.value)}
          />
          <Choices
            label="接口返回的模型"
            selected={selected}
            options={filtered.slice(0, 80).map((m) => ({ key: m, label: m }))}
            onSelect={(name) => {
              select(name);
              close();
            }}
          />
          {(!filtered.length || filtered.length > 80) && (
            <small>
              {filtered.length
                ? "仅显示前 80 个，可继续搜索。"
                : "没有匹配项，也可以手动填写。"}
            </small>
          )}
        </div>
      )}
    </Pop>
  );
}

function Form({
  initial,
  setup: initialSetup,
  close,
  done,
  retry,
}: Props & { setup: Setup; retry: () => void }) {
  const [setup, apply] = useState(initialSetup);
  const [saved, setSaved] = useState<Parameters<Props["done"]>[0]>();
  const { cfg, qwen } = setup;
  const [tab, show] = useState(initial);
  const [api, setApi] = useState<ApiDraft>({
    base_url: cfg.base_url,
    model: cfg.model,
    key: "",
    enabled: cfg.enabled,
  });
  const [speech, setSpeech] = useState<VoiceDraft>({
    key: "",
    enabled: qwen.enabled,
  });
  const [list, populate] = useState<string[]>([]);
  const [hint, tell] = useState("");
  const [operation, select] = useState<"models" | "check" | "save" | "clear">();
  const [clear, review] = useState(false);
  const task = useAction();
  const compatibility = tab === "api";
  const base = endpoint(api.base_url);
  const stored = compatibility ? cfg.has_key : qwen.has_key;
  const same = compatibility ? base === cfg.base_url : true;
  const draft = compatibility ? api : speech;
  const ready = !!draft.key || (stored && same);
  const active = compatibility ? cfg.enabled : qwen.enabled;
  const canProbe = !!draft.key || (same && active);
  const dirtyApi =
    base !== cfg.base_url ||
    api.model.trim() !== cfg.model ||
    api.enabled !== cfg.enabled ||
    !!api.key;
  const dirtyVoice = speech.enabled !== qwen.enabled || !!speech.key;
  const valid =
    ready &&
    (!compatibility || (base.length > 0 && validModel.test(api.model.trim())));
  const dirty = compatibility ? dirtyApi : dirtyVoice;
  const canLeave = useDirty(dirtyApi || dirtyVoice || task.busy);
  const exit = () => {
    if (!task.busy) {
      if (saved) done(saved);
      else close();
    }
  };
  function reset() {
    tell("");
    review(false);
    if (!task.blocked) task.clear();
  }
  function updateApi(patch: Partial<ApiDraft>) {
    reset();
    if (patch.base_url !== undefined && patch.base_url !== api.base_url) {
      // Editing the destination always detaches an entered key.
      patch.key = "";
    }
    if (patch.key !== undefined) populate([]);
    setApi({ ...api, ...patch });
  }
  function update(patch: Partial<VoiceDraft>) {
    if (compatibility) updateApi(patch);
    else {
      reset();
      setSpeech({ ...speech, ...patch });
    }
  }
  function check(listing = false) {
    reset();
    if (!listing && !cfg.metered_allowed) {
      tell("测试需调用一次模型。请先在「权限管理」允许按量调用。");
      return;
    }
    if (compatibility && !base) {
      tell("请先填写接口地址。");
      return;
    }
    if (!canProbe) {
      tell(
        stored && same
          ? "请先启用已保存的接口，或重新填写密钥。"
          : "请先填写对应接口的密钥。",
      );
      return;
    }
    if (!listing && !valid) {
      tell("请先选择或填写模型标识。");
      return;
    }
    select(listing ? "models" : "check");
    void task.submit(
      () =>
        probe(
          setup,
          compatibility
            ? { kind: listing ? "models" : "text", draft: api }
            : { kind: "qwen", draft: speech },
          new AbortController().signal,
        ),
      (result) => {
        if (result.kind === "models") {
          populate(result.models);
          tell(
            "已读取 " +
              result.models.length +
              " 个模型。请选择或填写默认模型。",
          );
        } else {
          const seconds = (result.elapsed_ms / 1000).toFixed(1);
          tell(
            (compatibility ? "已收到正确的测试回答" : "已正确转写测试短句") +
              " · " +
              seconds +
              " 秒" +
              (dirty ? "，尚未保存。" : "。"),
          );
        }
      },
    );
  }
  function save(remove = false) {
    if (!remove && !valid) {
      reset();
      if (compatibility && !base)
        tell("请填写接口地址，再选择模型并填写密钥。");
      else if (compatibility && !validModel.test(api.model.trim()))
        tell("请选择或填写正确的模型标识。");
      else
        tell(
          compatibility
            ? "请填写此接口的密钥。"
            : "请填写百炼北京地域的语音密钥。",
        );
      return;
    }
    select(remove ? "clear" : "save");
    const pendingOther = compatibility ? dirtyVoice : dirtyApi;
    void task.submit(
      async () => {
        const revision = await (compatibility
          ? storeApi(cfg, api, remove)
          : storeVoice(qwen, speech, remove, new AbortController().signal));
        const latest = pendingOther
          ? await readSetup(new AbortController().signal)
          : undefined;
        if (latest && latest.cfg.revision !== revision)
          throw new ReadError("stale", 409);
        return { revision, latest };
      },
      ({ revision, latest }) => {
        const receipt = {
          revision,
          tabs: Array.from(new Set([...(saved?.tabs ?? []), tab])),
          message:
            (compatibility ? "兼容 API" : "千问语音") +
            (remove
              ? "的配置与密钥已移除。"
              : draft.enabled
                ? "配置已保存并启用。"
                : "配置已保存，接口已停用。"),
        };
        if (!latest) {
          done(
            saved
              ? { ...receipt, message: saved.message + receipt.message }
              : receipt,
          );
          return;
        }
        // Saving one interface never submits or discards the other tab's draft.
        apply(latest);
        setSaved(receipt);
        if (compatibility) {
          setApi({
            base_url: latest.cfg.base_url,
            model: latest.cfg.model,
            key: "",
            enabled: latest.cfg.enabled,
          });
          populate([]);
        } else setSpeech({ key: "", enabled: latest.qwen.enabled });
        review(false);
        show(compatibility ? "qwen" : "api");
        tell(receipt.message + " 此页仍有未保存的更改。");
      },
    );
  }
  const locked = task.disabled || clear;
  const testing = task.busy && operation === "check";
  const listing = task.busy && operation === "models";
  const message =
    task.error?.message ||
    (clear
      ? "将移除此接口的密钥和配置，相关模型会停用。"
      : hint ||
        (testing
          ? "正在核对返回结果，请稍候…"
          : listing
            ? "正在读取可用的模型标识…"
            : cfg.metered_allowed
              ? compatibility
                ? "测试发送一次随机校验码，可能计费。保存不调用模型。"
                : "测试发送一段合成短句，可能计费。不使用麦克风。"
              : "保存不会发出模型请求。按量调用需另行允许。"));
  return (
    <Modal title="API 配置" variant={v.modal + " " + v.api} onClose={exit}>
      <div className={v.switcher}>
        <div className={v.tabs} role="group" aria-label="接口类型">
          {(["api", "qwen"] as const).map((id) => (
            <button
              type="button"
              key={id}
              disabled={task.disabled}
              aria-pressed={tab === id}
              onClick={() => {
                if (id !== tab) {
                  reset();
                  show(id);
                }
              }}
            >
              {id === "api" ? "兼容 API" : "千问语音"}
              {id !== tab && (id === "api" ? dirtyApi : dirtyVoice) && (
                <span aria-label="有草稿"> ·</span>
              )}
            </button>
          ))}
        </div>
        <button
          className={v.test}
          type="button"
          disabled={locked}
          onClick={() => check()}
        >
          {testing ? "测试中…" : "测试连接"}
        </button>
      </div>
      <div className={v.field}>
        <label htmlFor="connection-address">
          {compatibility ? "接口地址" : "语音服务"}
        </label>
        <div className={v.fieldBox}>
          {compatibility ? (
            <>
              <input
                id="connection-address"
                disabled={locked}
                maxLength={384}
                type="url"
                spellCheck={false}
                autoComplete="off"
                placeholder="https://…/v1"
                value={api.base_url}
                onChange={(e) => updateApi({ base_url: e.target.value })}
              />
              <button
                type="button"
                className={s.link}
                disabled={locked}
                onClick={() => check(true)}
              >
                {listing ? "读取中…" : "读取模型"}
              </button>
            </>
          ) : (
            <input
              id="connection-address"
              readOnly
              value="阿里云百炼 · 北京地域"
            />
          )}
        </div>
      </div>
      <div className={v.field}>
        <label htmlFor="connection-model">
          {compatibility ? "默认模型" : "语音模型"}
        </label>
        <div className={v.fieldBox}>
          {compatibility ? (
            <>
              <input
                id="connection-model"
                disabled={locked}
                maxLength={128}
                autoComplete="off"
                spellCheck={false}
                value={api.model}
                placeholder="服务商提供的模型标识"
                onChange={(e) => updateApi({ model: e.target.value })}
              />
              {list.length && !locked ? (
                <Directory
                  models={list}
                  selected={api.model}
                  select={(model) => updateApi({ model })}
                />
              ) : (
                <button
                  type="button"
                  className={v.arrow}
                  aria-label="读取可选模型"
                  disabled={locked}
                  onClick={() => check(true)}
                >
                  <Icon name="down" />
                </button>
              )}
            </>
          ) : (
            <input id="connection-model" readOnly value={qwen.model} />
          )}
        </div>
      </div>
      <div className={v.field}>
        <label htmlFor="connection-secret">
          {compatibility ? "API 密钥" : "千问语音密钥"}
        </label>
        <div className={v.fieldBox}>
          <input
            key={tab}
            id="connection-secret"
            type="password"
            maxLength={compatibility ? 1024 : 512}
            autoComplete="new-password"
            spellCheck={false}
            disabled={locked}
            placeholder={
              stored && same
                ? "已保存，留空保持不变"
                : compatibility
                  ? "输入此地址对应的密钥"
                  : "输入百炼北京地域专用密钥"
            }
            value={draft.key}
            onChange={(e) => update({ key: e.target.value.trim() })}
          />
        </div>
      </div>
      <div className={v.enable}>
        <div>
          <strong>启用此接口</strong>
          <small>
            {compatibility
              ? "启用后可在「模型配置」中选择。"
              : "仅用于千问转写与朗读，麦克风权限单独管理。"}
          </small>
        </div>
        <Toggle
          label="启用此接口"
          on={draft.enabled}
          disabled={locked}
          change={() => update({ enabled: !draft.enabled })}
        />
      </div>
      <div
        className={v.notice}
        data-error={!!task.error || clear}
        role={task.error ? "alert" : "status"}
      >
        <Icon name="alert" />
        <span>{message}</span>
        {task.blocked && (
          <button
            type="button"
            className={s.link}
            onClick={() => {
              if (canLeave()) retry();
            }}
          >
            重新载入
          </button>
        )}
      </div>
      <div className={s.footer + " " + v.footer}>
        {!clear &&
          (stored ? (
            <button
              className={v.remove}
              type="button"
              disabled={task.disabled}
              onClick={() => {
                reset();
                review(true);
              }}
            >
              移除此接口
            </button>
          ) : (
            <small>仅保存在本机</small>
          ))}
        <button
          type="button"
          className={s.btn}
          onClick={() => (clear ? review(false) : exit())}
          disabled={task.busy}
        >
          {clear ? "保留配置" : "取消"}
        </button>
        <button
          type="button"
          className={s.primary}
          disabled={task.disabled || (!clear && !dirty && stored)}
          data-danger={clear}
          onClick={() => save(clear)}
        >
          {task.busy && (operation === "save" || operation === "clear")
            ? "正在保存…"
            : clear
              ? "确认移除"
              : "保存配置"}
        </button>
      </div>
    </Modal>
  );
}

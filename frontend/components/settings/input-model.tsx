"use client";

import { useState } from "react";
import {
  changes,
  keepValid,
  localDraft,
  saveChoices,
  selectable,
  serviceFor,
  serviceName,
  newServiceId,
  verifyChoice,
  type ModelDraft,
  type ModelHub,
  type Purpose,
  type Remote,
  type Selection,
  type ServiceId,
} from "@/lib/model-hub";
import { Modal } from "../dialog";
import { useAction, useDirty } from "../use-work";
import { Icon } from "./controls";
import { ApiDialog } from "./api-dialog";
import { TaskRows } from "./model-picker";
import { taskCopy } from "./model-labels";
import type { ConfigDialog } from "./services";
import s from "./settings.module.css";
import v from "./services.module.css";

type Props = {
  hub: ModelHub;
  initialTask?: Purpose;
  legacyVoice?: boolean;
  mode: ConfigDialog;
  navigate: (next: ConfigDialog) => void;
  install: (data: ModelHub, changed: boolean) => void;
  close: (message?: string) => void;
  reload: () => void;
};

function Verify({
  hub,
  target,
  install,
  reload,
  back,
  select,
}: Pick<Props, "hub" | "install" | "reload"> & {
  target: Remote;
  back: () => void;
  select: () => void;
}) {
  const operation = useAction();
  useDirty(operation.busy);
  const provider = serviceFor(hub, target.service);
  const model = provider.models.find((m) => m.id === target.model);
  const approved = selectable(hub, target);
  const denied = model?.denied.includes(target.task);
  const task = taskCopy[target.task];
  const blocked = !hub.metered_allowed;
  const dismiss = () => {
    if (!operation.busy) back();
  };
  const message =
    operation.error?.message ??
    (approved
      ? "验证通过 · 可用于此任务"
      : operation.busy
        ? "正在核对模型返回…"
        : denied
          ? "此接口未开通该用途，已保留原选择。"
          : "验证会发起一次请求，可能按量计费。");
  return (
    <Modal
      title={"验证" + task.label}
      variant={v.modal + " " + v.api + " " + v.verify}
      onClose={dismiss}
    >
      <p>
        {approved
          ? "验证仅对当前服务、模型和用途生效。"
          : model?.manual
            ? "已手动添加此模型，仍需核对它是否支持当前任务。"
            : "目录中有此模型，仍需验证能否用于当前任务。"}
      </p>
      <dl className={v.receipt}>
        <div>
          <dt>用途</dt>
          <dd>{task.label}</dd>
        </div>
        <div>
          <dt>模型</dt>
          <dd>{target.model}</dd>
        </div>
        <div>
          <dt>服务</dt>
          <dd>
            {serviceName(hub, target.service)}
            <small>{provider.base_url}</small>
          </dd>
        </div>
      </dl>
      <div
        className={v.notice}
        data-error={!!operation.error || !!denied}
        role={operation.error ? "alert" : "status"}
      >
        <Icon name={approved ? "shield" : "alert"} />
        <span>
          <strong>{message}</strong>
          <small>
            {blocked ? "请先到「权限管理」允许按量调用。" : task.sample}
          </small>
        </span>
      </div>
      <div className={s.footer + " " + v.footer}>
        <small>
          {approved
            ? "选用后，保存偏好才会生效。"
            : operation.blocked
              ? "未自动重试，请先核对结果。"
              : "不使用私人资料，不开启麦克风。"}
        </small>
        <button
          type="button"
          className={s.btn}
          disabled={operation.busy}
          onClick={dismiss}
        >
          返回
        </button>
        {approved ? (
          <button type="button" className={s.primary} onClick={select}>
            选用模型
          </button>
        ) : operation.blocked ? (
          <button type="button" className={s.primary} onClick={reload}>
            重新载入
          </button>
        ) : (
          <button
            type="button"
            className={s.primary}
            disabled={operation.disabled || blocked}
            onClick={() =>
              void operation.submit(
                () => verifyChoice(hub, target),
                (next) => {
                  install(next, false);
                  // Only adopt a positive receipt for the exact task requested.
                  if (selectable(next, target)) select();
                },
              )
            }
          >
            {operation.busy
              ? "验证中…"
              : denied || operation.error
                ? "再次验证 · 可能计费"
                : "验证并选用"}
          </button>
        )}
      </div>
    </Modal>
  );
}

export function ConfigureModels({
  hub,
  mode,
  initialTask,
  legacyVoice,
  navigate,
  install,
  close,
  reload,
}: Props) {
  const [draft, update] = useState<ModelDraft>({});
  const [start, restore] = useState(initialTask);
  const [pending, check] = useState<Remote>();
  const [denied, setDenied] = useState<Remote>();
  const [status, say] = useState("");
  const [receipt, saved] = useState("");
  const [returnTo, setReturn] = useState<Purpose | "model">();
  const [initial, edit] = useState<ServiceId | "qwen" | undefined>(
    mode === "qwen" ? "qwen" : undefined,
  );
  const operation = useAction();
  const dirty = changes(hub, keepValid(hub, draft)).length > 0;
  const canLeave = useDirty(dirty || operation.busy);
  const refresh = () => {
    if (canLeave()) reload();
  };
  const exit = () => {
    if (!operation.busy) close(receipt);
  };
  function choose(item: Selection) {
    operation.clear();
    say("");
    setDenied(undefined);
    check(undefined);
    restore(undefined);
    update((latest) => ({ ...latest, [item.task]: item }));
  }
  function connect(task?: Purpose) {
    setReturn(task ?? "model");
    edit(!hub.services.length ? newServiceId() : undefined);
    setDenied(undefined);
    navigate("api");
  }
  function showModels() {
    restore(returnTo && returnTo !== "model" ? returnTo : undefined);
    setReturn(undefined);
    edit(undefined);
    navigate("model");
  }
  if (mode !== "model")
    return (
      <ApiDialog
        hub={hub}
        initial={initial}
        legacyVoice={legacyVoice}
        close={returnTo ? showModels : exit}
        models={showModels}
        install={(next, message) => {
          // Saving a service does not submit a task draft or erase other services' choices.
          const kept = keepValid(next, draft);
          update(kept);
          const dropped =
            Object.keys(kept).length !== Object.keys(draft).length;
          say(message + (dropped ? " 受影响的草稿需重新选择。" : ""));
          saved(message);
          install(next, true);
        }}
        reload={refresh}
      />
    );
  if (pending)
    return (
      <Verify
        hub={hub}
        target={pending}
        install={(next, changed) => {
          update(keepValid(next, draft));
          install(next, changed);
        }}
        reload={refresh}
        back={() => {
          check(undefined);
          restore(undefined);
        }}
        select={() => choose(pending)}
      />
    );
  const fallback = hub.tasks.some((t) => t.fallback && !draft[t.task]);
  return (
    <Modal title="模型配置" variant={v.modal + " " + v.models} onClose={exit}>
      <div className={v.lead}>
        <span>按用途选择模型。同名型号按你填写的接口名称区分。</span>
        <button
          type="button"
          className={v.test}
          disabled={operation.disabled}
          onClick={() => connect()}
        >
          管理 API
        </button>
      </div>
      <TaskRows
        hub={hub}
        draft={draft}
        initial={start}
        disabled={operation.disabled}
        choose={choose}
        connect={connect}
        check={(item, unavailable) => {
          operation.clear();
          restore(undefined);
          if (unavailable) {
            setDenied(item);
            say(
              serviceName(hub, item.service) +
                " 尚未开通 " +
                item.model +
                "，已保留原选择。",
            );
          } else {
            setDenied(undefined);
            check(item);
          }
        }}
      />
      <div className={v.reset}>
        <span>读取到的型号须按用途验证，验证通过才能选用。</span>
        <button
          type="button"
          className={s.link}
          disabled={
            operation.disabled ||
            hub.tasks.some((t) => !t.local_options[0].selectable)
          }
          onClick={() => {
            operation.clear();
            update(localDraft(hub));
            setDenied(undefined);
            say("保存后，七项用途都将使用本机方式。");
          }}
        >
          全部使用本机
        </button>
      </div>
      <div className={s.footer + " " + v.footer}>
        <small role={operation.error ? "alert" : "status"}>
          {operation.error?.message ||
            status ||
            (fallback
              ? "原服务不可用，受影响的用途已切回本机。"
              : "更换模型不会改变授权范围。")}
          {denied && (
            <button
              className={s.link}
              type="button"
              disabled={operation.disabled}
              onClick={() => {
                check(denied);
                setDenied(undefined);
                say("");
              }}
            >
              重新验证
            </button>
          )}
        </small>
        <button
          type="button"
          className={s.btn}
          disabled={operation.busy}
          onClick={exit}
        >
          取消
        </button>
        {operation.blocked ? (
          <button className={s.primary} type="button" onClick={refresh}>
            重新载入
          </button>
        ) : (
          <button
            type="button"
            className={s.primary}
            disabled={operation.disabled || !dirty}
            onClick={() =>
              void operation.submit(
                () => saveChoices(hub, draft),
                (next) => {
                  install(next, true);
                  close("模型偏好已保存。");
                },
              )
            }
          >
            {operation.busy ? "正在保存…" : "保存偏好"}
          </button>
        )}
      </div>
    </Modal>
  );
}

"use client";
import {
  modelGroups,
  modelUsage,
  manageModels,
  authorSkill,
  type ModelPreference as Model,
} from "@/lib/model-task-targets";
import { useState } from "react";
import { ReadError } from "@/lib/client";
import { get, send } from "@/lib/reader-data";
import { choice, models } from "@/lib/read-preferences";
import { useAction, useDirty, useRead } from "./use-work";
import { DeskLink } from "./desk-navigation";
import { Modal } from "./dialog";
import { ReadState } from "./work";
import { ActionNotice } from "./read-ui";
import s from "./reading-settings.module.css";

const path = "settings/models";

function ModelPicker({
  model,
  close,
  refresh,
  save,
}: {
  model: Model;
  close: () => void;
  refresh: () => void;
  save: (value: Model) => void;
}) {
  const [pick, choose] = useState(model.selected);
  const changed = pick !== model.selected;
  const canLeave = useDirty(changed);
  const action = useAction();
  const option = model.options.find((o) => o.key === pick);
  const { visible, unavailable } = modelGroups(model);
  const renderOption = (item: Model["options"][number]) => (
    <label
      key={item.key}
      data-selected={pick === item.key}
      data-disabled={!item.selectable}
    >
      <input
        type="radio"
        name="model"
        checked={pick === item.key}
        value={item.key}
        disabled={!item.selectable}
        onChange={() => choose(item.key)}
      />
      <span>
        <strong>{item.label}</strong>
        {item.model && item.model !== item.label && " · " + item.model}
        {item.selectable && item.key === model.recommended && (
          <small className={s.tag}>推荐</small>
        )}
        {!item.selectable && <small className={s.muted}>暂不可选</small>}
        <span className="rd-help">{item.reason}</span>
      </span>
    </label>
  );
  function exit(next: () => void) {
    if (!action.busy && canLeave()) next();
  }
  function submit() {
    if (!option?.selectable || (!changed && !model.needs_confirmation)) return;
    void action.submit(async () => {
      const accepted = await send(
        path + "/" + model.task,
        choice,
        { choice: pick, version: model.version, confirm: true },
        "PUT",
      );
      if (
        accepted.task !== model.task ||
        accepted.selected !== pick ||
        accepted.version < model.version ||
        accepted.needs_confirmation ||
        !accepted.options.some((o) => o.key === pick && o.selectable)
      )
        throw new ReadError("stale", 409);
      return accepted;
    }, save);
  }
  return (
    <Modal variant={s.dialog} title={model.title} onClose={() => exit(close)}>
      <p className="rd-help">{modelUsage[model.task]}</p>
      <fieldset className={s.options} disabled={action.disabled}>
        <legend>选择{model.title}偏好</legend>
        {visible.map(renderOption)}
        {unavailable.length > 0 && (
          <details className={s.unavailable}>
            <summary>本机暂不可用的选项（{unavailable.length}）</summary>
            {unavailable.map(renderOption)}
          </details>
        )}
      </fieldset>
      {model.needs_confirmation && (
        <p className="rd-warn">
          当前服务或能力已变化，重新确认后方可使用这项偏好。
        </p>
      )}
      <p className="rd-help">
        只保存本项偏好。不会调用模型、检测账号、产生费用或新增授权。
      </p>
      {model.task === "text" && !action.busy && (
        <div className={s.modelLinks}>
          <DeskLink href={manageModels}>检查账号或配置自选 API ›</DeskLink>
        </div>
      )}
      <ActionNotice error={action.error} retry={() => exit(refresh)} />
      <div className={s.footer}>
        <button
          type="button"
          onClick={() => exit(close)}
          disabled={action.busy}
        >
          取消
        </button>
        <button
          type="button"
          className={s.primary}
          onClick={submit}
          disabled={
            action.disabled ||
            !option?.selectable ||
            (!changed && !model.needs_confirmation)
          }
        >
          {action.busy ? "正在保存…" : "保存偏好"}
        </button>
      </div>
    </Modal>
  );
}

export function ModelSettings() {
  const list = useRead("models", (signal) => get(path, models, signal));
  const [active, open] = useState<Model["task"]>();
  const [message, notify] = useState("");
  if (!list.data) return <ReadState error={list.error} reload={list.reload} />;
  const tasks = list.data.items;
  const current = tasks.find((m) => m.task === active);
  const api = tasks
    .find((m) => m.task === "text")
    ?.options.find((o) => o.key === "api");
  return (
    <section className={s.catalog} aria-label="模型偏好">
      <header className={s.heading}>
        <h1>模型与服务</h1>
        <DeskLink href="/models?tab=materials">用虚构样例预览 ›</DeskLink>
      </header>
      <p className="rd-help">
        先选任务，再选处理方式。推荐不代表服务已经连接。保存偏好不会调用模型，外发和按量使用仍需逐次确认。
      </p>
      <h2>服务连接</h2>
      <DeskLink href={manageModels}>
        <span className={s.row}>
          <span>
            <strong>本机订阅</strong>
            <span>使用前另行核实登录和额度。此页不检查账号。</span>
          </span>
          <span className={s.choice}>管理账号 ›</span>
        </span>
      </DeskLink>
      <DeskLink href={manageModels}>
        <span className={s.row}>
          <span>
            <strong>自选 API</strong>
            <span>{api?.reason || "暂未取得此入口的配置状态。"}</span>
            <span>
              {!api
                ? "未核对"
                : api.selectable
                  ? "可选 · 发送前确认"
                  : "未启用"}
            </span>
          </span>
          <span className={s.choice}>管理接口 ›</span>
        </span>
      </DeskLink>
      <h2>按任务选择</h2>
      {tasks.map((m) => {
        const selected = m.options.find((o) => o.key === m.selected);
        const recommended = m.options.find(
          (o) => o.key === m.recommended && o.selectable,
        );
        return (
          <button
            key={m.task}
            type="button"
            className={s.row}
            aria-haspopup="dialog"
            aria-label={m.title + "偏好"}
            onClick={() => {
              notify("");
              open(m.task);
            }}
          >
            <span>
              <strong>{m.title}</strong>
              <span>{modelUsage[m.task]}</span>
              <span>
                {recommended
                  ? "推荐" + recommended.label + "。" + recommended.reason
                  : "暂未提供推荐选项。"}
              </span>
            </span>
            <span className={s.choice}>
              {selected?.label ?? "未核对"}
              {m.needs_confirmation && (
                <small className={s.muted}>需重新确认</small>
              )}
              <i aria-hidden> ›</i>
            </span>
          </button>
        );
      })}
      {tasks.some((item) => item.task === "text") && (
        <div className={s.modelLinks}>
          <DeskLink href={authorSkill}>辅助编写 Skill ›</DeskLink>
          <DeskLink href={manageModels}>管理订阅和自选 API ›</DeskLink>
        </div>
      )}
      {!tasks.length && <p className="rd-help">暂无可配置的任务。</p>}
      {message && (
        <p role="status" className="rd-help">
          {message}
        </p>
      )}
      <aside className={s.note}>
        <strong>服务不可用时</strong>
        <p>保留原始资料。不会自动切换服务、外发材料或增加费用。</p>
      </aside>
      {current && (
        <ModelPicker
          key={current.task}
          model={current}
          close={() => open(undefined)}
          refresh={() => {
            open(undefined);
            list.reload();
          }}
          save={(accepted) => {
            list.update((prior) => ({
              ...prior,
              items: prior.items.map((m) =>
                m.task === accepted.task ? accepted : m,
              ),
            }));
            open(undefined);
            notify(accepted.title + "偏好已保存，尚未发起模型调用。");
          }}
        />
      )}
    </section>
  );
}

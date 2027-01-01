"use client";

import { useState } from "react";
import {
  matches,
  purposes,
  statusFor,
  type HubModel,
  type Manual,
  type Purpose,
} from "@/lib/model-hub";
import { validModel } from "@/lib/settings-connection";
import { Modal } from "../dialog";
import { Icon } from "./controls";
import { stateLabel, taskCopy } from "./model-labels";
import s from "./settings.module.css";
import v from "./services.module.css";

export function ManualEditor({
  manual,
  update,
  disabled,
  validate,
}: {
  manual: Manual[];
  update: (next: Manual[]) => void;
  disabled: boolean;
  validate: (item: Manual) => string;
}) {
  const [id, edit] = useState("");
  const [task, select] = useState<Purpose>("chat");
  const [hint, tell] = useState("");
  function add() {
    const value = id.trim();
    if (!validModel.test(value))
      return tell("请输入服务商提供的完整模型标识。");
    const problem = validate({ id: value, task });
    if (problem) return tell(problem);
    if (manual.some((m) => m.task === task && m.id === value))
      return tell("这项用途已添加。");
    if (manual.length >= 64) return tell("最多可手动添加 64 项。");
    update([...manual, { id: value, task }]);
    tell("已添加，验证通过后可选用。");
    edit("");
  }
  return (
    <fieldset disabled={disabled} className={v.manual}>
      <legend>手动添加模型</legend>
      <div className={v.addModel}>
        <input
          type="text"
          aria-label="模型 ID"
          autoComplete="off"
          maxLength={128}
          spellCheck={false}
          placeholder="模型 ID，填写完整型号"
          value={id}
          onChange={(e) => {
            edit(e.target.value);
            tell("");
          }}
        />
        <select
          aria-label="用途"
          value={task}
          onChange={(e) => {
            select(e.target.value as Purpose);
            tell("");
          }}
        >
          {purposes.map((t) => (
            <option key={t} value={t}>
              {taskCopy[t].label}
            </option>
          ))}
        </select>
        <button type="button" className={s.btn} onClick={add}>
          添加
        </button>
      </div>
      {hint && <small role="status">{hint}</small>}
      {!!manual.length && (
        <ul>
          {manual.map((m, index) => (
            <li key={m.id + "/" + m.task}>
              <span>
                {m.id} · {taskCopy[m.task].label}
              </span>
              <button
                type="button"
                aria-label={"移除 " + m.id + " " + taskCopy[m.task].label}
                className={s.link}
                onClick={() => {
                  update(manual.filter((_, i) => i !== index));
                  tell("");
                }}
              >
                <Icon name="x" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </fieldset>
  );
}

export function ModelDirectory({
  name,
  models,
  back,
}: {
  name: string;
  models: HubModel[];
  back: () => void;
}) {
  const [query, find] = useState("");
  const [voice, filter] = useState(false);
  const [limit, more] = useState(40);
  const filtered = models.filter(
    (model) =>
      (!voice ||
        model.tasks.some((t) => t === "voice_input" || t === "voice_output")) &&
      matches(query, model.id, ...model.tasks.map((t) => taskCopy[t].label)),
  );
  return (
    <Modal title={name} variant={v.modal + " " + v.api} onClose={back}>
      <div className={v.switcher}>
        <button type="button" className={s.link} onClick={back}>
          ‹ 返回配置
        </button>
        <button
          type="button"
          className={v.test}
          aria-pressed={voice}
          onClick={() => {
            filter(!voice);
            more(40);
          }}
        >
          {voice ? "查看全部" : "只看语音"}
        </button>
      </div>
      <div className={v.switcher}>
        <h3>模型目录</h3>
        <small role="status">
          {voice || query ? "匹配 " + filtered.length + " 个 · " : ""}共{" "}
          {models.length} 个模型版本
        </small>
      </div>
      <div className={v.directory}>
        <label className={v.search}>
          <Icon name="search" />
          <input
            type="search"
            data-initial=""
            placeholder="搜索模型或用途"
            aria-label="搜索目录"
            maxLength={160}
            spellCheck={false}
            autoComplete="off"
            value={query}
            onChange={(e) => {
              find(e.target.value);
              more(40);
            }}
          />
        </label>
        <div className={v.catalogScroll}>
          <table>
            <thead>
              <tr>
                <th>模型名称</th>
                <th>适用任务</th>
                <th>调用状态</th>
              </tr>
            </thead>
            <tbody>
              {filtered.slice(0, limit).map((model) => (
                <tr key={model.id}>
                  <th scope="row">
                    {model.id}
                    {model.manual && <small>手动添加</small>}
                  </th>
                  <td colSpan={2}>
                    {model.tasks.length ? (
                      model.tasks.map((task) => {
                        const status = statusFor(model, task);
                        return (
                          <div className={v.capability} key={task}>
                            <span>
                              {taskCopy[task].label}
                              {model.extra.includes(task) && " · 手填"}
                            </span>
                            <span data-state={status}>
                              {stateLabel[status]}
                            </span>
                          </div>
                        );
                      })
                    ) : (
                      <span>暂无适用任务</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!filtered.length && (
            <p className={s.muted}>
              {voice ? "没有匹配的语音模型。" : "没有匹配的模型。"}
            </p>
          )}
          {filtered.length > limit && (
            <button
              type="button"
              className={s.link}
              onClick={() => more(limit + 40)}
            >
              显示更多
            </button>
          )}
        </div>
      </div>
      <div className={v.notice}>
        <Icon name="shield" />
        <span>
          同一模型的不同用途需分别验证。保存并启用服务后，可到「模型配置」选择。
        </span>
      </div>
    </Modal>
  );
}

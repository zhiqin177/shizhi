"use client";

import { useEffect, useRef, useState } from "react";
import {
  forPurpose,
  matches,
  purposes,
  sameSelection,
  serviceName,
  taskFor,
  type HubTask,
  type ModelDraft,
  type ModelHub,
  type Purpose,
  type Remote,
  type Selection,
} from "@/lib/model-hub";
import { shortModel } from "@/lib/settings-connection";
import { Icon, Pop, Row } from "./controls";
import { stateLabel, taskCopy, titleFor } from "./model-labels";
import s from "./settings.module.css";
import v from "./services.module.css";

type Handlers = {
  hub: ModelHub;
  choose: (item: Selection) => void;
  check: (item: Remote, denied: boolean) => void;
  connect: (task: Purpose) => void;
};

function Options({
  hub,
  row,
  current,
  choose,
  check,
  connect,
  close,
}: Handlers & {
  row: HubTask;
  current: Selection;
  close: () => void;
}) {
  const [query, search] = useState("");
  const [limit, more] = useState(35);
  const { task } = row;
  const local = row.local_options.filter((o) => matches(query, o.label, o.id));
  const options = forPurpose(hub, task, query);
  const first = useRef<HTMLDivElement>(null);
  const hasProviders = hub.services.length > 0;
  return (
    <div className={v.menu}>
      <label className={v.search}>
        <Icon name="search" />
        <input
          type="search"
          aria-label="搜索模型或服务"
          data-first=""
          placeholder="按模型名或接口名称搜索"
          autoComplete="off"
          spellCheck={false}
          value={query}
          maxLength={160}
          onKeyDown={(event) => {
            if (!event.nativeEvent.isComposing && event.key === "ArrowDown") {
              event.preventDefault();
              first.current
                ?.querySelector<HTMLButtonElement>("button:enabled")
                ?.focus();
            }
          }}
          onChange={(e) => {
            search(e.target.value);
            more(35);
          }}
        />
      </label>
      <div
        ref={first}
        role="menu"
        aria-label={taskCopy[task].label + "可选模型"}
        className={v.options}
      >
        {local.map((o) => {
          const selected =
            current.service === "local" && current.model === o.id;
          return (
            <button
              type="button"
              key={o.id}
              className={s.option}
              role="menuitemradio"
              disabled={!o.selectable}
              aria-checked={selected}
              onClick={() => {
                close();
                choose({ task, service: "local", model: o.id });
              }}
            >
              <span>{o.label}</span>
              {o.id === "local" && <small>本机</small>}
              {!o.selectable && <small>不可用</small>}
              {selected && (
                <span className={s.check} aria-hidden>
                  ✓
                </span>
              )}
            </button>
          );
        })}
        {options.slice(0, limit).map((option) => {
          const { model, service, name, status } = option;
          const selected = sameSelection(option, current);
          const blocked = status === "verified" && !hub.metered_allowed;
          return (
            <button
              key={service + ":" + model}
              type="button"
              className={s.option}
              role="menuitemradio"
              aria-checked={selected}
              disabled={blocked}
              title={
                blocked ? "请先在权限管理中允许按量调用" : model + " / " + name
              }
              onClick={() => {
                close();
                const pick = { task, model, service };
                if (status === "verified") choose(pick);
                else check(pick, status === "denied");
              }}
            >
              <span>
                {shortModel(model)}
                <small className={v.origin}>
                  {name}&#x3000;·&#x3000;
                  {hub.services
                    .find((p) => p.id === service)
                    ?.base_url.replace(/^https:\/\//i, "")}
                </small>
              </span>
              <span
                className={v.state}
                data-state={blocked ? "denied" : status}
              >
                {blocked
                  ? "未允许按量"
                  : status === "pending"
                    ? "验证…"
                    : status === "verified"
                      ? selected
                        ? "可用"
                        : "选用"
                      : stateLabel[status]}
              </span>
              {selected && (
                <span className={s.check} aria-hidden>
                  ✓
                </span>
              )}
            </button>
          );
        })}
        {options.length > limit && (
          <button
            data-option
            type="button"
            className={s.link}
            onClick={() => more(limit + 35)}
          >
            显示更多 · 还有 {options.length - limit} 项
          </button>
        )}
        {!options.length && !local.length && (
          <p className={s.muted}>没有匹配的模型或服务。</p>
        )}
      </div>
      <button
        type="button"
        className={v.addService}
        data-option
        onClick={() => {
          close();
          connect(task);
        }}
      >
        <Icon name="plus" />
        <span>
          {hasProviders ? "管理接口与补录型号" : "添加 OpenAI 兼容接口"}
        </span>
        <Icon name="right" />
      </button>
    </div>
  );
}

export function TaskRows({
  hub,
  draft,
  disabled,
  initial,
  choose,
  check,
  connect,
}: Handlers & {
  draft: ModelDraft;
  initial?: Purpose;
  disabled: boolean;
}) {
  const [opened, open] = useState<Purpose>();
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!initial) return;
    // A native modal must be on the top layer before its anchored menu opens.
    const id = window.requestAnimationFrame(() => {
      const owner = root.current?.querySelector<HTMLElement>(
        '[data-task="' + initial + '"]',
      );
      owner?.scrollIntoView?.({ block: "nearest" });
      open(initial);
    });
    return () => window.cancelAnimationFrame(id);
  }, [initial]);
  return (
    <div className={s.card + " " + v.tasks} ref={root}>
      {purposes.map((task) => {
        const row = taskFor(hub, task),
          current = draft[task] ?? row;
        const label = titleFor(hub, row, current);
        const copy = taskCopy[task];
        return (
          <Row
            key={task}
            title={<span data-task={task}>{copy.label}</span>}
            detail={
              row.fallback && !draft[task]
                ? "原选择不可用，已切回本机。"
                : copy.detail
            }
            onClick={disabled ? undefined : () => open(task)}
          >
            <Pop
              label={copy.label + "模型"}
              expanded={opened === task}
              onExpanded={(yes) => open(yes ? task : undefined)}
              disabled={disabled}
              wide
              preferAbove={task === "voice_input" || task === "voice_output"}
              value={
                <span className={v.selection} title={label}>
                  {current.service === "local" ? (
                    <>
                      <span>{label}</span>
                      {current.model === "local" && (
                        <span className={v.by}>本机</span>
                      )}
                    </>
                  ) : (
                    <>
                      <span>{shortModel(current.model)}</span>
                      <span className={v.by}>
                        {serviceName(hub, current.service)}
                      </span>
                    </>
                  )}
                </span>
              }
            >
              {(close) => (
                <Options
                  {...{ hub, row, current, choose, check, connect, close }}
                />
              )}
            </Pop>
          </Row>
        );
      })}
    </div>
  );
}

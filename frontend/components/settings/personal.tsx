"use client";

import { useState } from "react";
import { setReadingOption, useReadingOption } from "@/lib/history-visibility";
import { journal, type Choices, type PrefInput } from "@/lib/journal";
import {
  subjects,
  ranks,
  rank,
  setRank,
  saveTopics,
  verifyTopics,
  samePreference,
  readSkills,
  saveSkill,
  type BuiltinSetting,
} from "@/lib/settings-preferences";
import { useAction, useRead } from "../use-work";
import { ActionNotice } from "../read-ui";
import { Group, Pending, Pop, Row, Toggle, Icon } from "./controls";
import s from "./settings.module.css";

type Report = (text: string) => void;
type Actions = { report: Report; manage: () => void };
function LocalOption({
  name,
  title,
  detail,
  report,
}: {
  name: "history" | "reminders";
  title: string;
  detail: string;
  report: Report;
}) {
  const value = useReadingOption(name);
  const on = value === "on";
  return (
    <Row
      icon={name === "history" ? "book" : "alert"}
      title={title}
      detail={
        value === "unavailable"
          ? "浏览器未能读取偏好，已暂停此项。可重新尝试。"
          : detail
      }
    >
      <Toggle
        label={title}
        icon={name === "history" ? "history-on" : "reminders-on"}
        on={on}
        change={() => {
          const saved = setReadingOption(name, !on);
          report(
            saved
              ? title + (on ? "已关闭" : "已开启") + "，仅在当前浏览器生效。"
              : "浏览器无法保存设置，请检查本地存储。",
          );
        }}
      />
    </Row>
  );
}
function TopicMenu({
  value,
  save,
  manage,
  close,
  action,
  retry,
}: {
  value: Choices;
  save: (d: PrefInput) => void;
  manage: () => void;
  close: () => void;
  action: ReturnType<typeof useAction>;
  retry: () => void;
}) {
  const [draft, set] = useState<PrefInput>(value);
  const error = verifyTopics(value, draft);
  const reset =
    !draft.prefer.length && !draft.reduce.length && draft.days === null;
  return (
    <div className={s.stack}>
      <div className={s.actions}>
        <h3>推荐顺序</h3>
        <button
          type="button"
          className={s.link}
          disabled={
            action.disabled || (!draft.prefer.length && !draft.reduce.length)
          }
          onClick={() => set({ prefer: [], reduce: [], days: value.days })}
        >
          全部默认
        </button>
      </div>
      <p className={s.muted}>
        优先和减少各可选 6 个主题。今日资讯仍按日期排列。
      </p>
      {subjects(value).map((topic) => (
        <div className={s.rank} key={topic}>
          <span>{topic}</span>
          <div role="group" aria-label={topic}>
            {ranks.map((level) => (
              <button
                type="button"
                key={level}
                aria-label={topic + " · " + level}
                disabled={action.disabled}
                aria-pressed={rank(draft, topic) === level}
                onClick={() => set(setRank(draft, topic, level, value))}
              >
                {level}
              </button>
            ))}
          </div>
        </div>
      ))}
      {value.state === "paused" && !reset && (
        <p className={s.note}>偏好已暂停。保存后将恢复使用。</p>
      )}
      {error && <p role="alert">{error}</p>}
      <ActionNotice error={action.error} retry={retry} />
      <div className={s.footer}>
        <button
          type="button"
          className={s.link}
          disabled={action.busy}
          onClick={() => {
            close();
            manage();
          }}
        >
          管理偏好
        </button>
        <button
          type="button"
          className={s.btn}
          disabled={action.busy}
          onClick={close}
        >
          取消
        </button>
        <button
          type="button"
          className={s.primary}
          disabled={!!error || action.disabled || samePreference(value, draft)}
          onClick={() => save(draft)}
        >
          {action.busy
            ? "正在保存…"
            : reset
              ? "恢复默认"
              : value.state === "paused"
                ? "保存并恢复"
                : "保存"}
        </button>
      </div>
    </div>
  );
}

export function PersonalGroup({ report, manage }: Actions) {
  const settings = useRead("settings:personal", journal.preferences);
  const action = useAction();
  const c = settings.data;
  const [opened, set] = useState(false);
  function open(next: boolean) {
    if (!action.busy) {
      set(next);
      if (!action.blocked) action.clear();
    }
  }
  function refresh() {
    set(false);
    action.clear();
    settings.reload();
  }
  function save(patch: PrefInput) {
    if (c)
      void action.submit(
        () => saveTopics(c, patch),
        (saved) => {
          set(false);
          settings.install(saved);
          report(
            saved.state === "empty"
              ? "已恢复默认阅读偏好。"
              : "阅读偏好已保存。",
          );
        },
      );
  }
  const count = c ? c.prefer.length + c.reduce.length : 0;
  return (
    <Group
      id="preferences"
      title="个人偏好"
      tools={
        <button type="button" className={s.link} onClick={manage}>
          管理偏好
        </button>
      }
    >
      <LocalOption
        name="history"
        title="显示阅读历史"
        detail="关闭后停止新增记录，已有历史仍会保留。"
        report={report}
      />
      <LocalOption
        name="reminders"
        title="资料缺失提醒"
        detail="在资料来源中显示缺答和日报缺段提醒。"
        report={report}
      />
      {!c ? (
        <Pending error={settings.error} retry={settings.reload} />
      ) : (
        <Row
          icon="user"
          title="阅读偏好"
          detail="按主题调整推荐顺序，保留全部原文。"
          onClick={() => open(true)}
        >
          <Pop
            label="设置阅读偏好"
            value={
              c.state === "paused"
                ? "已暂停"
                : count
                  ? count + " 个主题"
                  : "默认顺序"
            }
            expanded={opened}
            onExpanded={open}
            wide
          >
            {(close) => (
              <TopicMenu
                value={c}
                save={save}
                manage={manage}
                close={close}
                action={action}
                retry={refresh}
              />
            )}
          </Pop>
        </Row>
      )}
    </Group>
  );
}

function SkillRow({
  item,
  save,
  retry,
  report,
}: {
  item: BuiltinSetting;
  save: (next: Awaited<ReturnType<typeof saveSkill>>) => void;
  retry: () => void;
  report: Report;
}) {
  const action = useAction();
  const [opened, set] = useState(false);
  const [confirm, ask] = useState(false);
  const toggle = item.enabled ? "停用" : "启用";
  function open(next: boolean) {
    if (!action.busy) {
      set(next);
      ask(false);
      if (!action.blocked) action.clear();
    }
  }
  function apply() {
    void action.submit(
      () => saveSkill(item),
      (next) => {
        set(false);
        report(next.title + "已" + (next.enabled ? "启用" : "停用") + "。");
        save(next);
      },
    );
  }
  const icon =
    item.skill === "project-progress"
      ? "folder"
      : item.skill === "research-recall"
        ? "book"
        : item.skill === "ai-products"
          ? "spark"
          : "layers";
  return (
    <Row
      title={item.title}
      icon={icon}
      detail={item.description}
      onClick={() => open(true)}
    >
      <Pop
        label={"查看" + item.title}
        wide
        expanded={opened}
        onExpanded={open}
        value={confirm ? "待确认" : "范围"}
        tone="quiet"
      >
        {(close) => (
          <div className={s.stack}>
            <h3>
              {confirm ? toggle + "「" + item.title + "」？" : item.title}
            </h3>
            <p>
              {item.recipient} · 已使用 {item.uses} 次
            </p>
            <p>{item.scope}</p>
            <p>{item.limits}</p>
            {confirm && (
              <p className={s.note}>
                {item.enabled
                  ? "停用后，这个 Skill 及依赖它的指令将不可运行。已保存的内容会保留。"
                  : "启用后仍需核对任务，不会自动派发或新增读取权限。"}
              </p>
            )}
            <ActionNotice error={action.error} retry={retry} />
            <div className={s.footer}>
              <button
                type="button"
                className={s.btn}
                disabled={action.busy}
                onClick={close}
              >
                {confirm ? "取消" : "关闭"}
              </button>
              <button
                type="button"
                className={s.primary}
                disabled={action.disabled}
                onClick={() => (confirm ? apply() : ask(true))}
              >
                {action.busy ? "正在保存…" : (confirm ? "确认" : "") + toggle}
              </button>
            </div>
          </div>
        )}
      </Pop>
      <Toggle
        label={item.title}
        icon={item.skill === "ai-products" ? "ai-on" : "research-on"}
        on={item.enabled}
        disabled={action.disabled}
        change={() => {
          open(true);
          ask(true);
        }}
      />
    </Row>
  );
}
const first = ["research-recall", "ai-products", "project-progress"];
export function SkillGroup({ report, manage }: Actions) {
  const { data, error, reload, update } = useRead(
    "settings:skills",
    readSkills,
  );
  const rows = data?.builtin
    .slice()
    .sort(
      (a, b) =>
        (first.indexOf(a.skill) + 1 || 10) - (first.indexOf(b.skill) + 1 || 10),
    );
  return (
    <Group
      id="skills"
      title="Skill 库"
      tools={
        <button type="button" className={s.link} onClick={manage}>
          管理与添加 <Icon name="right" />
        </button>
      }
    >
      {!rows ? (
        <Pending error={error} retry={reload} />
      ) : (
        <>
          {rows.map((row) => (
            <SkillRow
              key={row.skill}
              item={row}
              save={(next) =>
                update((current) => ({
                  ...current,
                  builtin: current.builtin.map((b) =>
                    b.skill === next.skill && b.version < next.version
                      ? { ...b, ...next }
                      : b,
                  ),
                }))
              }
              retry={reload}
              report={report}
            />
          ))}
          {(!rows.length || !!data?.total) && (
            <Row
              icon="layers"
              title="自定义 Skill"
              detail={
                data?.total
                  ? "已保存 " + data.total + " 条指令"
                  : "尚未创建指令"
              }
            >
              <button type="button" className={s.btn} onClick={manage}>
                管理
              </button>
            </Row>
          )}
        </>
      )}
    </Group>
  );
}

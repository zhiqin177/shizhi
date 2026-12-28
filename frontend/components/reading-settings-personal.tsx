"use client";
import { useState } from "react";
import { setReadingOption, useReadingOption } from "@/lib/history-visibility";
import {
  checkedPreferences,
  preferencesDraft,
  splitTopics,
  type Draft,
} from "@/lib/preferences";
import type { Choices } from "@/lib/journal";
import { Modal } from "./dialog";
import { useDirty } from "./use-work";
import s from "./reading-settings.module.css";

function LocalOption({
  option,
  title,
  description,
}: {
  option: "history" | "reminders";
  title: string;
  description: string;
}) {
  const state = useReadingOption(option);
  const [failed, fail] = useState(false);
  const enabled = state === "on";
  return (
    <div className={s.row}>
      <div>
        <strong>{title}</strong>
        <p>{description}</p>
        {(state === "unavailable" || failed) && (
          <p role="alert">
            {state === "unavailable"
              ? "当前浏览器无法确认保存状态，已暂停此项。刷新后请重新核对。"
              : "浏览器未能保存选择，请稍后重试。"}
          </p>
        )}
      </div>
      <button
        type="button"
        aria-label={title}
        role="switch"
        aria-checked={enabled}
        className="reading-switch"
        onClick={() => fail(!setReadingOption(option, !enabled))}
      >
        {enabled ? "关闭" : "开启"}
      </button>
    </div>
  );
}

export function PersonalOptions() {
  return (
    <section className={s.local} aria-label="阅读与提醒">
      <h2>阅读与提醒</h2>
      <LocalOption
        option="history"
        title="显示阅读历史"
        description="仅在当前浏览器生效。关闭后停止新增阅读足迹，已有记录保留，重新开启后可以查看。"
      />
      <LocalOption
        option="reminders"
        title="资料缺失提醒"
        description="在本浏览器的资料来源汇总中提示缺答或日报缺口。关闭后仍可查看收件统计和各来源的具体状态。"
      />
    </section>
  );
}

export function TopicEditor({
  data,
  close,
  apply,
}: {
  data: Choices;
  close: () => void;
  apply: (next: Draft) => void;
}) {
  const [category, choose] = useState<"prefer" | "reduce">("prefer");
  const [topic, write] = useState("");
  const original = preferencesDraft(data);
  const draft = {
    ...original,
    [category]: [...data[category], topic.trim()].join("，"),
  };
  const parsed = checkedPreferences(draft);
  const valid =
    splitTopics(topic).length === 1 &&
    !topic.includes(",") &&
    !topic.includes("，");
  const canLeave = useDirty(!!topic);
  function cancel() {
    if (canLeave()) close();
  }
  return (
    <Modal title="添加偏好" variant={s.dialog} onClose={cancel}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (valid && "value" in parsed) apply(draft);
        }}
      >
        <fieldset className="rd-form">
          <label>
            主题偏好
            <select
              value={category}
              onChange={(e) =>
                choose(e.target.value === "reduce" ? "reduce" : "prefer")
              }
            >
              <option value="prefer">优先阅读</option>
              <option value="reduce">减少推荐</option>
            </select>
          </label>
          <label>
            添加一个主题
            <input
              required
              data-initial
              autoComplete="off"
              value={topic}
              onChange={(e) => write(e.target.value)}
              placeholder="例如语音交互"
            />
          </label>
        </fieldset>
        <p className="rd-help">
          只保存经本人确认的主题。下一步会列出本次调整后的全部偏好和临期范围。
        </p>
        {topic && (!valid || "error" in parsed) && (
          <p className="rd-warn" role="alert">
            {!valid
              ? "请每次填写一个主题。"
              : "error" in parsed
                ? parsed.error
                : ""}
          </p>
        )}
        <div className={s.footer}>
          <button type="button" onClick={cancel}>
            取消
          </button>
          <button className={s.primary} disabled={!valid || "error" in parsed}>
            核对偏好
          </button>
        </div>
      </form>
    </Modal>
  );
}

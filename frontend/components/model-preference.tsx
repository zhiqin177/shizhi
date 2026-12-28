"use client";

import Link from "next/link";
import { providers } from "@/lib/model";
import { isMetered, read, type Settings, type Task } from "@/lib/operations";
import { models } from "@/lib/read-preferences";
import { useRead } from "./use-work";

type Provider = Task["provider"];

export function TextModelPreference({
  cfg,
  provider,
  applied,
  choose,
  locked,
}: {
  cfg: Settings;
  provider: Provider;
  applied?: number;
  choose: (value: Provider, preferenceVersion: number) => void;
  locked: boolean;
}) {
  // Keep the advisory read independent of the task and its authorization.
  const list = useRead("summary-preference:" + cfg.revision, (signal) =>
    read("settings/models", models, signal),
  );
  if (list.loading) return <p>正在读取文本整理偏好…</p>;

  const tasks = list.data?.items.filter((item) => item.task === "text");
  const text = tasks?.length === 1 ? tasks[0] : undefined;
  const matches = text?.options.filter((o) => o.key === text.selected);
  const option = matches?.length === 1 ? matches[0] : undefined;
  const target = option?.key;
  const settings = (
    <Link
      prefetch={false}
      className="text-link"
      href="/today?view=settings&panel=models"
    >
      查看模型偏好
    </Link>
  );

  if (text?.selected === "off" && !text.needs_confirmation)
    return <p>未设置文本整理偏好，可直接选择本次处理方式。{settings}</p>;
  if (!option || !text)
    return <p>未能核对文本整理偏好，可手动选择本次处理方式。{settings}</p>;

  const label =
    "文本整理偏好 · " +
    option.label +
    (option.model && option.model !== option.label ? " · " + option.model : "");
  if (
    text.needs_confirmation ||
    (target === "api" && (!cfg.enabled || option.model !== cfg.model)) ||
    (target === "deepseek" && option.model !== cfg.deepseek_model) ||
    (target === "chatgpt" &&
      cfg.chatgpt_model &&
      option.model !== cfg.chatgpt_model)
  )
    return (
      <p>
        {label}。服务已变化，请在设置中重新确认。{settings}
      </p>
    );
  if (
    !option.selectable ||
    (target !== "local" &&
      target !== "chatgpt" &&
      target !== "deepseek" &&
      target !== "api")
  )
    return (
      <p>
        {label}。这项偏好在材料摘要中暂不可用。{settings}
      </p>
    );
  if (isMetered(target) && !cfg.metered_allowed)
    return <p>{label}。按量未授权，手动选择后只能预览。</p>;

  return (
    <>
      <p>
        {label}。
        {provider === target && applied === text.version
          ? "本次已选此偏好。"
          : "可选用此偏好并在发送前复核版本。"}
        {target !== "local" && "发送前仍需核对材料并单独确认。"}
      </p>
      {(provider !== target || applied !== text.version) && (
        <button
          type="button"
          className="text-link"
          disabled={locked}
          onClick={() => choose(target, text.version)}
        >
          {target === "local"
            ? "本次选用本机摘录"
            : "本次选用 " + providers[target]}
        </button>
      )}
    </>
  );
}

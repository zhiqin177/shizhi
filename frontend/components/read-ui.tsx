"use client";
import type { ReadError } from "@/lib/client";
import type { Story } from "@/lib/reader-data";

import { originNames } from "@/lib/calendar";

export function sourceLabel(raw: string) {
  return (
    raw
      .split("、")
      .map((name) =>
        Object.hasOwn(originNames, name)
          ? originNames[name as keyof typeof originNames]
          : name,
      )
      .join("、") || "本机资料"
  );
}

export function ActionNotice({
  error,
  retry,
}: {
  error: ReadError | null;
  retry?: () => void;
}) {
  if (!error) return null;
  return (
    <div role="alert" className="rd-notice rd-warn">
      {error.status === 409
        ? "这份资料或设置已更新。请重新载入，核对后再操作。"
        : error.message}
      {retry && (
        <button type="button" onClick={retry}>
          重新载入
        </button>
      )}
    </div>
  );
}
// The date can be known even when the article text was never supplied.
export function publicationLabel(t: Story["time_info"]) {
  if (t.basis !== "original") return t.label;
  const basis = t.precision === "day" ? "发布日期" : "发布时间";
  return t.label.replace(/^原文\s*·\s*/, basis + " · ");
}

export function Published({ item }: { item: Story }) {
  const t = item.time_info;
  return (
    <div className="rd-meta">
      <span>{sourceLabel(item.source)}</span>
      <time dateTime={t.datetime ?? undefined}>{publicationLabel(t)}</time>
      {item.corrected && <strong>已更正</strong>}
      {item.favorite && <span>已收藏</span>}
    </div>
  );
}
export function Blank({ title, detail }: { title: string; detail?: string }) {
  return (
    <div className="rd-empty">
      <strong>{title}</strong>
      {detail && <p>{detail}</p>}
    </div>
  );
}

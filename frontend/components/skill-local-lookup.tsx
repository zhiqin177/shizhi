"use client";

import { useState } from "react";
import type { z } from "zod";
import type { saved } from "@/lib/read-preferences";
import { localLookup } from "@/lib/skill-local";
import { contextFor } from "@/lib/skill-builtin";
import type { Cite, Lookup } from "./companion-rail/contracts";
import { useAction, useRead } from "./use-work";
import { ReadState } from "./work";
import { ActionNotice } from "./read-ui";
import s from "./reading-settings.module.css";

export function LocalSkillLookup({ item }: { item: z.infer<typeof saved> }) {
  const [answer, show] = useState<Awaited<ReturnType<typeof localLookup>>>();
  const action = useAction();
  if ([...item.question].length > 140)
    return (
      <p>本机查证支持最多 140 字。请先编辑任务问题，保存并重新开启后再查证。</p>
    );
  return (
    <>
      <p>
        仅按上方任务问题检索本机知识库，列出原句和出处。附加限制与回报格式供你核对，不会执行其中的指令或外发资料。
      </p>
      <button
        type="button"
        className={s.primary}
        disabled={action.disabled}
        onClick={() => {
          show(undefined);
          void action.submit(() => localLookup(item), show);
        }}
      >
        {action.busy ? "正在查证…" : "确认在本机查证"}
      </button>
      <ActionNotice error={action.error} />
      {answer && <SkillEvidence answer={answer} />}
    </>
  );
}

export function SkillEvidence({ answer }: { answer: Lookup }) {
  const [selected, inspect] = useState<number>();
  return (
    <section className={s.note} aria-live="polite">
      <strong>{answer.message}</strong>
      {answer.items.map((item, index) => (
        <div
          className={s.detail}
          key={
            item.id + "." + item.edition_id + "." + item.start + "." + item.end
          }
        >
          <strong>
            {item.title} · 第 {item.version} 版
          </strong>
          <p className={s.body}>{item.quote}</p>
          <button
            type="button"
            aria-expanded={selected === index}
            onClick={() => inspect(selected === index ? undefined : index)}
          >
            {selected === index ? "收起上下文" : "核对原句上下文"}
          </button>
          {selected === index && <CitationContext item={item} />}
        </div>
      ))}
      {answer.truncated && (
        <p>这里只列出部分匹配的原句，可缩小问题范围后再查。</p>
      )}
    </section>
  );
}

function CitationContext({ item }: { item: Cite }) {
  const source = useRead(
    [
      "skill-context",
      item.id,
      item.edition_id,
      item.version,
      item.start,
      item.end,
    ].join("."),
    (signal) => contextFor(item, signal),
  );
  if (!source.data)
    return <ReadState error={source.error} reload={source.reload} />;
  return (
    <p className={s.body}>
      {source.data.before}
      <mark>{item.quote}</mark>
      {source.data.after}
    </p>
  );
}

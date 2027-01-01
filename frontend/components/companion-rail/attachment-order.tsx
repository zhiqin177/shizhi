"use client";

import { useState } from "react";
import {
  readHub,
  selectable,
  serviceName,
  serviceFor,
  taskFor,
  validCustomUrl,
} from "@/lib/model-hub";
import { route } from "@/lib/reading-navigation";
import { DeskLink } from "../desk-navigation";
import { useRead } from "../use-work";
import {
  canOrder,
  currentOrder,
  orderPermit,
  type Draft,
  type InputPreview,
  type OrderPermit,
  type OrderTask,
} from "./composer-client";
import s from "./input.module.css";

export type AttachmentReview = {
  draft?: Draft;
  preview?: InputPreview;
  permit?: OrderPermit;
  error?: string;
  choose: (value?: OrderPermit) => void;
  models: () => void;
};
const orderOptions = [
  ["retrieval", "按语义检索"],
  ["rerank", "按证据相关性重排"],
] as const;

export function AttachmentOrder({
  draft,
  preview,
  permit,
  choose,
  models,
  error,
}: AttachmentReview) {
  const hub = useRead("companion:attachment-order", readHub);
  const [pick, set] = useState<OrderTask | "">(() =>
    permit && currentOrder(permit, draft, preview) ? permit.route.task : "",
  );
  const options =
    hub.data &&
    orderOptions.map(([task, label]) => {
      const state = hub.data!;
      const row = taskFor(state, task);
      const target =
        row.service !== "local" ? serviceFor(state, row.service).base_url : "";
      return {
        task,
        label,
        target,
        model: row.model,
        remote:
          row.service !== "local" &&
          !row.fallback &&
          selectable(state, row) &&
          validCustomUrl(target),
        name:
          row.service === "local"
            ? row.local_options.find((o) => o.id === row.model)?.label
            : serviceName(state, row.service),
      };
    });
  const eligible = canOrder(draft, preview);
  const selected = options?.find((item) => item.task === pick);
  const tip =
    error ||
    (!draft
      ? "先输入本次问题，再查看公开文件节选。"
      : draft.provider !== "api"
        ? "需主动选用已验证的 API 对话模型。也可以直接在本机阅读附件。"
        : draft.pin || draft.project
          ? "本次含原文或项目，不会另外发送给排序模型。"
          : !preview
            ? "正在本机核对附件节选…"
            : !eligible
              ? "只有 2 至 6 条文件节选时才需要排序。"
              : "");
  return (
    <>
      {tip && <p role="status">{tip}</p>}
      {draft && draft.provider !== "api" && (
        <button type="button" onClick={models}>
          选择提问模型
        </button>
      )}
      {eligible && preview && draft && (
        <div className={s.attachment}>
          <strong>本次公开文件 · {preview.quotes.length} 条节选</strong>
          <ol>
            {preview.quotes.map((q) => (
              <li key={q.ref}>{q.text}</li>
            ))}
          </ol>
          <label>
            额外排序方式
            <select
              aria-label="额外排序方式"
              value={pick}
              onChange={(e) => set(e.target.value as OrderTask | "")}
            >
              <option value="">不使用</option>
              {options?.map((item) => (
                <option
                  key={item.task}
                  value={item.task}
                  disabled={!item.remote}
                >
                  {item.label} · {item.remote ? item.model : item.name}
                </option>
              ))}
            </select>
          </label>
          <small>
            对话目标&#x3000;{preview.destination.label} ·{" "}
            {preview.destination.model}
          </small>
          {selected?.remote && (
            <>
              <small>排序模型&#x3000;{selected.model}</small>
              <small>
                排序接口&#x3000;{selected.name} · {selected.target}
              </small>
            </>
          )}
          <small>
            选用后，发送时会把问题和这 {preview.quotes.length}{" "}
            条节选交给指定的排序模型，可能额外计费。
          </small>
        </div>
      )}
      {hub.error && (
        <button type="button" onClick={hub.reload}>
          重新读取模型设置
        </button>
      )}
      {eligible && !hub.data && !hub.error && (
        <p role="status">正在核对本机设置…</p>
      )}
      {eligible && (
        <DeskLink href={route("models")}>配置资料检索与证据重排</DeskLink>
      )}
      {permit && (
        <button type="button" onClick={() => choose()}>
          移除额外排序
        </button>
      )}
      {eligible && (
        <button
          type="button"
          className={s.attachChoice}
          disabled={!!pick && !selected?.remote}
          onClick={() => {
            if (!pick) choose();
            else if (selected?.remote && hub.data && draft && preview)
              choose(orderPermit(hub.data, pick, draft, preview));
          }}
        >
          {pick ? "添加到提问" : "不使用额外排序"}
        </button>
      )}
    </>
  );
}

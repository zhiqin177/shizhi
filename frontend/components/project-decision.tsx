import { useLayoutEffect, useRef, useState } from "react";
import type { ReadError } from "@/lib/client";
import type { Change, Progress } from "@/lib/operations";
import {
  scopedFields,
  statusLabels,
  type Choice,
  type Scope,
  type Status,
  type Summary,
} from "@/lib/project-reading";
import { fieldNames } from "@/lib/today";
import { Modal } from "./dialog";
import { ComparisonFields } from "./project-detail";
import { progressText } from "./project-form";
import { ProjectPurpose } from "./project-purpose";
import { useDirty } from "./use-work";
import { ActionError } from "./work";

export type Editor =
  | { kind: "intro" | "name" }
  | { kind: "follow"; following: boolean }
  | { kind: "status"; status: Status }
  | { kind: "record"; scope: Scope }
  | { kind: "accept" | "ignore" | "edit"; scope: Scope; change: Change };

export type Submission =
  | Choice
  | { action: "intro"; value: string }
  | { action: "name"; value: string };

const limits = { stage: 140, risk: 500, next_step: 800 };
const scopeLabel = { due: "期限", progress: "进度" };

function wording(p: Summary, edit: Editor) {
  switch (edit.kind) {
    case "intro":
      return [
        "编辑简介",
        "保存简介",
        "只修改简介。已分享至手机的项目摘要将撤下，需重新确认分享。",
      ];
    case "name":
      return [
        "修改项目名称",
        "保存名称",
        "只修改项目名称。原来的进度、期限和跟进状态都保留。",
      ];
    case "follow":
      return edit.following
        ? [
            "跟进这个项目？",
            "确认跟进",
            p.recorded_status === "finished"
              ? "保留完成状态，仍不提醒。再次跟进不会重新启用进度来源。"
              : "将项目加入今日。本人状态和进度保持原值，读取资料需另行授权。",
          ]
        : [
            "停止跟进这个项目？",
            "确认停止跟进",
            "从今日移除，停用项目进度来源。资料、历程和本人状态都保留。",
          ];
    case "status":
      return [
        "记录为「" + statusLabels[edit.status] + "」？",
        "确认记录",
        edit.status === "finished"
          ? "停止到期提醒并停用进度来源，原定安排与待核对的建议都保留。此操作不代表验收或上线。"
          : "按已确认的安排提醒，不会自动开启进度来源。此操作不代表验收或上线。",
      ];
    case "record":
      return edit.scope === "due"
        ? ["修改期限", "确认保存期限", "只调整截止日，进度和本人状态保持原值。"]
        : [
            "记录进度",
            "确认保存进度",
            "只保存修改过的字段，截止日和本人状态保持原值。",
          ];
    case "edit":
      return [
        "编辑" + scopeLabel[edit.scope] + "建议",
        "确认修改并采纳",
        "只处理选中的字段，未选部分留待下次核对。",
      ];
    case "accept":
      return [
        "采纳" + scopeLabel[edit.scope] + "？",
        "确认采纳" + scopeLabel[edit.scope],
        edit.scope === "due"
          ? edit.change.fields.due === null
            ? "采纳后将清除原截止日，不再按日期提醒。进度和本人状态保持原值。"
            : "只更新截止日，进度和本人状态保持原值。"
          : "只更新进度，截止日和本人状态保持原值。",
      ];
    case "ignore":
      return [
        "忽略这条" + scopeLabel[edit.scope] + "建议？",
        "确认忽略",
        "关闭下方建议，原安排不变。其他建议仍可单独核对。",
      ];
  }
}

export function ProjectDecision({
  project: p,
  edit,
  busy,
  blocked,
  error,
  close,
  reload,
  submit,
}: {
  project: Summary;
  edit: Editor;
  busy: boolean;
  blocked: boolean;
  error: ReadError | null;
  close: () => void;
  reload: () => void;
  submit: (value: Submission) => void;
}) {
  const [title, action, note] = wording(p, edit);
  const feedback = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    // The submit control becomes disabled on a stale receipt. Keep keyboard
    // focus inside the dialog, on the action that can safely recover it.
    const region = feedback.current;
    if (error && region) (region.querySelector("button") ?? region).focus();
  }, [error]);
  const initialText = edit.kind === "intro" ? p.intro : p.name;
  const [text, setText] = useState(initialText);
  const change = "change" in edit ? edit.change : undefined;
  const keys = "scope" in edit ? scopedFields(edit.scope, change) : [];
  const initial: Progress = {
    stage: p.stage,
    next_step: p.next_step,
    risk: p.risk,
    due: p.due,
    ...change?.fields,
  };
  const [values, set] = useState(initial);
  const multiple = edit.kind === "edit" && keys.length > 1;
  const [selected, select] = useState<(keyof Progress)[]>(multiple ? [] : keys);
  const dirty =
    text !== initialText || keys.some((key) => initial[key] !== values[key]);
  const discard = useDirty(dirty && !busy && !blocked);
  function cancel() {
    if (!busy && discard()) close();
  }
  const value = text.trim();
  const progress = Object.fromEntries(
    selected
      .map((k) => [k, values[k]?.trim() ?? null] as const)
      .filter(([k, v]) => edit.kind === "edit" || v !== p[k]),
  ) as Partial<Progress>;
  function payload(): Submission | null {
    switch (edit.kind) {
      case "intro":
      case "name":
        if (value === initialText || (edit.kind === "name" && !value))
          return null;
        return { action: edit.kind, value };
      case "follow":
        return { action: "follow", following: edit.following };
      case "status":
        return { action: "status", status: edit.status };
      case "accept":
      case "ignore":
        return {
          action: edit.kind,
          scope: edit.scope,
          change_id: edit.change.id,
        };
      case "edit":
        return selected.length
          ? {
              action: "edit",
              scope: edit.scope,
              change_id: edit.change.id,
              progress,
            }
          : null;
      case "record":
        return Object.keys(progress).length
          ? { action: "record", scope: edit.scope, progress }
          : null;
    }
  }
  const body = payload();
  const locked = blocked || busy;
  return (
    <Modal title={title} variant="work-dialog" onClose={cancel}>
      <form
        className="work-stack"
        autoComplete="off"
        onSubmit={(event) => {
          event.preventDefault();
          if (!locked && body) submit(body);
        }}
      >
        <div>
          <strong>{p.name}</strong>
          <p className="quiet">{note}</p>
        </div>
        {(edit.kind === "intro" || edit.kind === "name") && (
          <label className="work-field">
            {edit.kind === "intro" ? "项目简介" : "项目名称"}
            <input
              data-initial
              required={edit.kind === "name"}
              disabled={locked}
              value={text}
              maxLength={edit.kind === "intro" ? 500 : 100}
              placeholder={
                edit.kind === "intro" ? "项目要解决什么问题？" : "项目名称"
              }
              onChange={(event) => setText(event.target.value)}
            />
            <small>
              {edit.kind === "intro"
                ? "单行，最多 500 字。留空保存可清除简介。"
                : "必填，最多 100 字。"}
            </small>
          </label>
        )}
        {edit.kind === "intro" && p.folder_check?.state === "verified" && (
          <ProjectPurpose project={p} disabled={locked} fill={setText} />
        )}
        {(edit.kind === "accept" || edit.kind === "ignore") && (
          <ComparisonFields p={p} c={edit.change} keys={keys} explainDeadline />
        )}
        {(edit.kind === "edit" || edit.kind === "record") &&
          keys.map((key, index) => {
            const checked = selected.includes(key);
            return (
              <div className="project-field" key={key}>
                {multiple && (
                  <label className="work-check">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={locked}
                      data-initial={index === 0 ? "" : undefined}
                      onChange={() =>
                        select(
                          checked
                            ? selected.filter((k) => k !== key)
                            : [...selected, key],
                        )
                      }
                    />
                    采纳{fieldNames[key]}
                  </label>
                )}
                <label className="work-field">
                  {multiple ? (
                    <span className="sr-only">{fieldNames[key]}</span>
                  ) : (
                    fieldNames[key]
                  )}
                  {key === "due" ? (
                    <input
                      type="date"
                      min="0001-01-01"
                      max="9999-12-31"
                      value={values.due ?? ""}
                      disabled={locked}
                      data-initial
                      onChange={(event) =>
                        set({ ...values, due: event.target.value || null })
                      }
                    />
                  ) : (
                    <input
                      value={values[key]}
                      maxLength={limits[key]}
                      disabled={locked || !checked}
                      data-initial={!multiple && index === 0 ? "" : undefined}
                      onChange={(event) =>
                        set({ ...values, [key]: event.target.value })
                      }
                    />
                  )}
                  <small>当前为{progressText(key, p[key])}</small>
                </label>
                {key === "due" &&
                  (values.due ? (
                    <button
                      type="button"
                      className="text-link"
                      disabled={locked}
                      onClick={() => set({ ...values, due: null })}
                    >
                      改为待定
                    </button>
                  ) : (
                    <p className="quiet">截止日待定，保存后不再按日期提醒。</p>
                  ))}
              </div>
            );
          })}
        {error && (
          <div ref={feedback} tabIndex={-1}>
            <ActionError error={error} recheck={reload} />
          </div>
        )}
        <div className="work-actions end">
          <button
            type="button"
            className="outline-action"
            disabled={busy}
            onClick={cancel}
          >
            {edit.kind === "accept" ? "保留原值" : "取消"}
          </button>
          <button
            className="work-button"
            type="submit"
            disabled={locked || !body}
          >
            {busy ? "正在保存…" : action}
          </button>
        </div>
      </form>
    </Modal>
  );
}

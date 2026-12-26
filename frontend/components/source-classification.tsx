import { useState } from "react";
import {
  type ClassificationTarget,
  type Purpose,
  type Review,
  confirmClassification,
  planText,
  previewClassification,
  purposes,
} from "@/lib/profile-contracts";
import { Modal } from "./dialog";
import { useAction } from "./use-work";
import { ActionError } from "./work";

export type ProfileActions = {
  close: () => void;
  refresh: () => void;
  complete: (message: string) => void;
};

export function ClassificationDialog({
  target,
  close,
  refresh,
  complete,
}: ProfileActions & { target: ClassificationTarget }) {
  const editing = target.kind === "edit";
  const [name, rename] = useState(
    editing ? target.row.name : target.kind === "discovery" ? target.title : "",
  );
  const [purpose, choose] = useState<Purpose | "">(
    editing ? target.row.purpose : "",
  );
  const [review, show] = useState<Review>();
  const action = useAction();
  const invalid =
    !purpose ||
    !name.trim() ||
    [...name.trim()].length > 32 ||
    /[/\\@:\p{Cc}\p{Cf}]/u.test(name) ||
    (editing &&
      target.row.name === name.trim() &&
      target.row.purpose === purpose);
  function cancel() {
    if (action.busy) return;
    close();
    if (action.blocked) refresh();
  }
  return (
    <Modal
      key={review ? "preview" : "form"}
      title={review ? "核对归类影响" : editing ? "调整归类" : "应用归类"}
      variant="work-dialog compact"
      onClose={cancel}
    >
      <div className="work-stack">
        {review ? (
          <>
            <div className="work-line">
              <strong>{review.info.name}</strong>
              <span className="work-badge">
                {purposes[review.info.purpose]}
              </span>
            </div>
            <p>{review.info.basis}</p>
            <div className="work-aside">
              <strong>可允许的范围</strong>
              <p>{review.info.scope}</p>
              <strong>收件计划</strong>
              <p>{planText(review.info.schedule)}</p>
            </div>
            <p>{review.info.impact}</p>
          </>
        ) : (
          <>
            <label className="work-field">
              应用名称
              <input
                data-initial
                autoComplete="off"
                spellCheck={false}
                value={name}
                placeholder="例如 云杉笔记"
                disabled={action.disabled}
                onChange={(e) => {
                  rename(e.target.value);
                  action.clear();
                }}
              />
              <small>
                只填写应用名称，最多 32 个字。请勿填写账号、路径或密钥。
              </small>
            </label>
            <label className="work-field">
              应用用途
              <select
                disabled={action.disabled}
                value={purpose}
                onChange={(e) => {
                  choose(e.target.value as Purpose);
                  action.clear();
                }}
              >
                <option value="">请选择用途</option>
                {Object.entries(purposes).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <p className="quiet">
              {editing
                ? "更改名称或用途需重新允许读取。请先核对影响。"
                : "归类只保存应用名称和用途，不会读取文件或开启收件。"}
            </p>
          </>
        )}
        <ActionError error={action.error} recheck={cancel} />
        <div className="work-actions end">
          {review && !action.blocked ? (
            <button
              className="outline-action"
              disabled={action.busy}
              onClick={() => {
                show(undefined);
                action.clear();
              }}
            >
              返回修改
            </button>
          ) : (
            <button
              className="outline-action"
              disabled={action.busy}
              onClick={cancel}
            >
              取消
            </button>
          )}
          {review ? (
            <button
              key="confirm"
              className="work-button"
              disabled={action.disabled}
              onClick={() =>
                void action.submit(
                  () => confirmClassification(review),
                  (saved) =>
                    complete(saved.name + " 已归类。未允许读取，收件已关闭。"),
                )
              }
            >
              {action.busy ? "正在保存…" : "确认归类"}
            </button>
          ) : (
            <button
              key="review"
              className="work-button"
              disabled={action.disabled || invalid}
              onClick={() =>
                purpose &&
                void action.submit(
                  () => previewClassification(target, name, purpose),
                  show,
                )
              }
            >
              {action.busy ? "正在预览…" : "预览影响"}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}

import { useState, type FormEvent } from "react";
import { fieldNames, shortDay, stamp } from "@/lib/today";
import {
  type Change,
  type Progress,
  type ProjectDetail,
  type Proof,
  projectDetail,
  decision,
  write,
  sameId,
} from "@/lib/operations";
import { folderNotice } from "@/lib/project-reading";
import { Modal } from "./dialog";
import { ActionError } from "./work";
import { useAction, useDirty } from "./use-work";

export const fields = ["due", "stage", "next_step", "risk"] as const;
type Field = keyof Progress;
type Values = Progress & { name: string; follow: boolean };
export function progressText(key: Field, value: string | null | undefined) {
  if (!value) return "待补充";
  return key === "due" ? shortDay(value, true) : value;
}
export function Evidence({ items }: { items?: Proof[] }) {
  return (
    <div className="work-proof">
      {items?.length
        ? items.map((item, i) => (
            <div key={i}>
              {item.label} · {stamp(item.observed_at)}
            </div>
          ))
        : "暂无来源记录"}
    </div>
  );
}

export function reviewChange(
  p: ProjectDetail,
  c: Change,
  action: "accept" | "edit" | "ignore",
  progress?: Partial<Progress>,
) {
  return write("changes/" + c.id + "/review", projectDetail, "POST", {
    ...decision(c),
    project_version: p.version,
    action,
    ...(action === "edit" ? { progress } : {}),
  }).then((r) => sameId(p.id, r));
}
export function projectPatch(p: ProjectDetail, patch: object) {
  return write("projects/" + p.id, projectDetail, "PATCH", { ...patch, ...decision(p) }).then((r) =>
    sameId(p.id, r),
  );
}

export function ProjectForm({
  project: p,
  verifyOnFollow = false,
  change,
  close,
  save,
}: {
  project?: ProjectDetail;
  verifyOnFollow?: boolean;
  change?: Change;
  close: () => void;
  save: (r: ProjectDetail) => void;
}) {
  const initial: Values = {
    name: p?.name ?? "",
    follow: p?.state === "active",
    stage: p?.stage ?? "",
    next_step: p?.next_step ?? "",
    risk: p?.risk ?? "",
    due: p?.due ?? null,
    ...change?.fields,
  };
  const [values, set] = useState(initial);
  const op = useAction();
  const changed = Object.keys(initial).some(
    (key) => values[key as keyof Values] !== initial[key as keyof Values],
  );
  const discard = useDirty(changed && !op.busy);
  function cancel() {
    if (!op.busy && discard()) close();
  }
  const included = fields.filter((k) =>
    change ? Object.hasOwn(change.fields, k) : p?.state !== "candidate",
  );
  const { name, follow } = values;
  const progress = Object.fromEntries(
    included
      .filter((k) => !p || !!change || values[k] !== p[k])
      .map((k) => [k, typeof values[k] === "string" ? values[k].trim() : null]),
  ) as Partial<Progress>;
  const valid =
    !!name.trim() && (!p || !!change || name.trim() !== p.name || Object.keys(progress).length > 0);
  function submit(e: FormEvent) {
    e.preventDefault();
    if (!valid) return;
    if (p && change) void op.submit(() => reviewChange(p, change, "edit", progress), save);
    else if (p)
      void op.submit(
        () =>
          projectPatch(p, {
            ...(name.trim() !== p.name ? { name: name.trim() } : {}),
            ...(Object.keys(progress).length ? { progress } : {}),
          }),
        save,
      );
    else
      void op.submit(
        () =>
          write("projects", projectDetail, "POST", {
            ...progress,
            name: name.trim(),
            follow,
            ...(verifyOnFollow && follow ? { verify_folder: true } : {}),
            confirm: true,
          }),
        save,
      );
  }
  const limits = { stage: 140, risk: 500, next_step: 800 };
  return (
    <Modal
      title={change ? "编辑后采纳" : p ? "编辑项目" : "新建项目"}
      variant="work-dialog"
      onClose={cancel}
    >
      <form className="work-stack" autoComplete="off" onSubmit={submit}>
        {change ? (
          <p className="quiet">只更改这条建议涉及的字段。保存后记入项目历史，原文件保持不变。</p>
        ) : (
          <label className="work-field">
            项目名称
            <input
              disabled={op.busy}
              data-initial
              value={name}
              required
              maxLength={100}
              placeholder="必填，最多 100 字"
              onChange={(e) => set({ ...values, name: e.target.value })}
            />
          </label>
        )}
        {included.map((key, i) => (
          <label className="work-field" key={key}>
            {fieldNames[key]}
            {key === "due" ? (
              <input
                disabled={op.busy}
                data-initial={change && i === 0 ? "" : undefined}
                type="date"
                min="0001-01-01"
                max="9999-12-31"
                value={values.due ?? ""}
                onChange={(e) => set({ ...values, due: e.target.value || null })}
              />
            ) : (
              <input
                disabled={op.busy}
                data-initial={change && i === 0 ? "" : undefined}
                value={values[key]}
                maxLength={limits[key]}
                placeholder={
                  (key === "next_step" ? "下一件要做的事" : "选填") +
                  "，最多 " +
                  limits[key] +
                  " 字"
                }
                onChange={(e) => set({ ...values, [key]: e.target.value })}
              />
            )}
            {p && <small>当前为{progressText(key, p[key])}</small>}
          </label>
        ))}
        {!p && (
          <label className="work-check">
            <input
              type="checkbox"
              disabled={op.busy}
              checked={follow}
              onChange={(e) => set({ ...values, follow: e.target.checked })}
            />
            <span>
              加入跟进
              <small>
                {verifyOnFollow && follow ? folderNotice : "不勾选则先放在候选中，不加入今日提醒。"}
              </small>
            </span>
          </label>
        )}
        <ActionError error={op.error} />
        <div className="work-actions end">
          <button className="outline-action" type="button" onClick={cancel} disabled={op.busy}>
            取消
          </button>
          <button className="work-button" type="submit" disabled={op.disabled || !valid}>
            {op.busy
              ? verifyOnFollow && follow
                ? "正在选择并核验…"
                : "正在保存…"
              : change
                ? "确认修改并采纳"
                : p
                  ? "保存修改"
                  : follow
                    ? verifyOnFollow
                      ? "选择文件夹，核验并跟进"
                      : "创建并跟进"
                    : "保存为候选"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

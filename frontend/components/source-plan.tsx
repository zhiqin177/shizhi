import { useState } from "react";
import { stamp } from "@/lib/calendar";
import {
  type Plan,
  type Profile,
  type ScheduleReview,
  changeProfile,
  displayDays,
  fixedPlan,
  planText,
  previewSchedule,
  scheduleSchema,
  weekdays,
} from "@/lib/profile-contracts";
import type { ProfileActions } from "./source-classification";
import { Modal } from "./dialog";
import { useAction } from "./use-work";
import { ActionError } from "./work";

export function PlanDialog({
  row,
  close,
  refresh,
  complete,
}: ProfileActions & { row: Profile }) {
  const current = row.schedule;
  const [mode, select] = useState<Plan["mode"]>(current.mode);
  const [days, choose] = useState(displayDays(current));
  const [times, time] = useState(
    current.mode === "fixed" ? current.times.join("、") : "09:00",
  );
  const [hours, change] = useState(
    current.mode === "interval" ? String(current.hours) : "1",
  );
  const [review, show] = useState<ScheduleReview>();
  const action = useAction();
  const plan =
    mode === "fixed"
      ? fixedPlan(days, times)
      : scheduleSchema.safeParse(
          mode === "manual"
            ? { mode }
            : { mode, hours: /^\d{1,4}$/.test(hours) ? Number(hours) : 0 },
        ).data;
  function cancel() {
    if (action.busy) return;
    close();
    if (action.blocked) refresh();
  }
  return (
    <Modal
      key={review ? "preview" : "edit"}
      title={review ? "核对收件计划" : "收件计划"}
      variant="work-dialog"
      onClose={cancel}
    >
      <div className="work-stack">
        <strong>{row.name}</strong>
        {review ? (
          <>
            <p>{planText(review.schedule)}</p>
            {review.next_runs.length > 0 && (
              <div className="work-aside">
                <strong>按当前时间预计的下三次收件（上海时间）</strong>
                {review.next_runs.map((at) => (
                  <p key={at}>{stamp(at)}</p>
                ))}
                {review.schedule.mode === "interval" && (
                  <p>实际间隔从计划生效时算起。</p>
                )}
              </div>
            )}
          </>
        ) : (
          <>
            <label className="work-field">
              收件频率
              <select
                data-initial
                value={mode}
                disabled={action.disabled}
                onChange={(e) => select(e.target.value as Plan["mode"])}
              >
                <option value="manual">仅手动收件</option>
                <option value="interval">每隔几小时</option>
                <option value="fixed">每周固定时间</option>
              </select>
            </label>
            {mode === "interval" && (
              <label className="work-field">
                间隔小时数
                <input
                  type="number"
                  min={1}
                  max={9999}
                  step={1}
                  value={hours}
                  disabled={action.disabled}
                  onChange={(e) => change(e.target.value)}
                />
                <small>填写 1 到 9999 之间的整数。</small>
              </label>
            )}
            {mode === "fixed" && (
              <>
                <div
                  className="scope-choices"
                  role="group"
                  aria-label="收件日期"
                >
                  {[1, 2, 3, 4, 5, 6, 0].map((day) => (
                    <button
                      key={day}
                      type="button"
                      aria-pressed={days.includes(day)}
                      disabled={action.disabled}
                      onClick={() =>
                        choose(
                          days.includes(day)
                            ? days.filter((v) => v !== day)
                            : [...days, day],
                        )
                      }
                    >
                      {weekdays[day]}
                    </button>
                  ))}
                </div>
                <label className="work-field">
                  收件时刻（上海时间）
                  <input
                    value={times}
                    disabled={action.disabled}
                    autoComplete="off"
                    spellCheck={false}
                    placeholder="09:00、18:30"
                    onChange={(e) => time(e.target.value)}
                  />
                  <small>
                    至少选一天。用 24 小时制填写，多个时刻用顿号分开，不能重复。
                  </small>
                </label>
              </>
            )}
          </>
        )}
        <p className="quiet">
          {!row.collecting
            ? "保存计划不会开启收件。请在允许读取后另行开启。"
            : mode === "manual"
              ? "保存后停止自动收件，仍可手动收件。"
              : "当前收件已开启，保存后将按新计划收件。"}
        </p>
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
              key="save"
              className="work-button"
              disabled={action.disabled}
              onClick={() =>
                void action.submit(
                  () =>
                    changeProfile(row, {
                      field: "schedule",
                      schedule: review.schedule,
                    }),
                  (saved) =>
                    complete(
                      saved.name +
                        " 的收件计划已保存。" +
                        (saved.collecting ? "" : "收件仍关闭。"),
                    ),
                )
              }
            >
              {action.busy ? "正在保存…" : "确认保存计划"}
            </button>
          ) : (
            <button
              key="preview"
              className="work-button"
              disabled={action.disabled || !plan}
              onClick={() =>
                plan && void action.submit(() => previewSchedule(plan), show)
              }
            >
              {action.busy ? "正在预览…" : "预览计划"}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}

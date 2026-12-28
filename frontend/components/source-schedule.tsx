import { useState, type FormEvent } from "react";
import { ReadError } from "@/lib/client";
import { decision, source, write, type Source } from "@/lib/operations";
import { samePlan } from "@/lib/source-plan";
import { Modal } from "./dialog";
import { Plus, X } from "./icons";
import type { useAction } from "./use-work";
import { ActionError } from "./work";
import styles from "./source-schedule.module.css";

type Plan = NonNullable<Source["schedule"]>;
const modes = {
  manual: "手动",
  interval: "固定间隔",
  fixed: "每周指定时间",
} as const;
const weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];

export function SourceSchedule({
  item,
  action,
  close,
  saved,
}: {
  item: Source;
  action: ReturnType<typeof useAction>;
  close: () => void;
  saved: (updated: Source) => void;
}) {
  function save(plan: Plan) {
    if (!item.enabled || item.profile_access) return;
    void action.submit(async () => {
      const updated = await write("sources/" + item.id, source, "PATCH", {
        ...decision(item),
        enabled: item.enabled,
        schedule: plan,
      });
      if (
        updated.id !== item.id ||
        updated.version <= item.version ||
        updated.kind !== item.kind ||
        updated.project_id !== item.project_id ||
        updated.location !== item.location ||
        updated.profile_access !== item.profile_access ||
        (updated.app_key ?? null) !== (item.app_key ?? null) ||
        !updated.enabled ||
        !samePlan(updated.schedule, plan)
      ) {
        throw new ReadError("stale", 409);
      }
      return updated;
    }, saved);
  }
  return (
    <ScheduleEditor
      item={item}
      action={action}
      close={close}
      submitPlan={save}
    />
  );
}

export function ScheduleEditor({
  item,
  action,
  close,
  submitPlan,
  review = false,
}: {
  item: Pick<Source, "schedule" | "automatic" | "label"> & {
    location?: string;
  };
  action: ReturnType<typeof useAction>;
  close: () => void;
  submitPlan: (plan: Plan) => void;
  review?: boolean;
}) {
  const current = item.schedule;
  // Older plans can be larger than this editor. Never silently slice the saved list.
  const oversized = current?.mode === "fixed" && current.times.length > 8;
  const [mode, choose] = useState<Plan["mode"] | null>(
    oversized ? null : (current?.mode ?? (item.automatic ? null : "manual")),
  );
  const [hours, setHours] = useState(
    current?.mode === "interval" ? String(current.hours) : "",
  );
  const [days, setDays] = useState(
    current?.mode === "fixed" ? current.days : [],
  );
  const [times, setTimes] = useState(
    current?.mode === "fixed" && !oversized ? current.times : ["09:00"],
  );
  const [submitted, attempted] = useState(false);

  function draft(): Plan | string {
    if (!mode) return "请选择检查频率。";
    if (mode === "manual") return { mode };
    if (mode === "interval") {
      if (!/^\d+$/.test(hours) || Number(hours) < 1 || Number(hours) > 168)
        return "请输入 1 至 168 之间的整小时数。";
      return { mode, hours: Number(hours) };
    }
    if (!days.length) return "至少选择一天。";
    if (times.some((t) => !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(t)))
      return "补全每个检查时间后再保存。";
    if (new Set(times).size !== times.length)
      return "有重复的时间，请修改或移除其中一项。";
    return {
      mode,
      days: [...days].sort((a, b) => a - b),
      times: [...times].sort(),
    };
  }

  const plan = draft();
  const unchanged =
    typeof plan !== "string" &&
    (samePlan(current, plan) ||
      (!current && !item.automatic && plan.mode === "manual"));
  function cancel() {
    if (action.busy) return;
    if (!action.blocked) action.clear();
    close();
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (action.disabled || unchanged) return;
    attempted(true);
    if (typeof plan === "string") return;
    submitPlan(plan);
  }

  return (
    <Modal title="调整检查频率" variant="work-dialog" onClose={cancel}>
      <form
        className="work-stack"
        noValidate
        autoComplete="off"
        onSubmit={submit}
      >
        <header>
          <h3>{item.label}</h3>
          {item.location && (
            <p className="quiet">
              {item.location.split("/").filter(Boolean).at(-1)}
            </p>
          )}
        </header>
        {current?.mode === "interval" && current.hours > 168 && (
          <p className="work-note caution">
            原计划每 {current.hours} 小时检查一次。此处最多设置 168
            小时，取消可保留原计划。
          </p>
        )}
        {oversized && (
          <p className="work-note caution">
            原计划有 {current.times.length} 个时刻。此处最多设置 8
            个，保存新计划会替换全部原时刻。
          </p>
        )}
        <fieldset className="work-stack" disabled={action.disabled}>
          <div className="scope-choices" role="group" aria-label="检查频率">
            {(Object.keys(modes) as Plan["mode"][]).map((key) => (
              <button
                type="button"
                key={key}
                aria-pressed={mode === key}
                data-initial={
                  mode === key || (!mode && key === "manual") || undefined
                }
                onClick={() => {
                  choose(key);
                  attempted(false);
                }}
              >
                {modes[key]}
              </button>
            ))}
          </div>
          {mode === null && !oversized && (
            <p className="quiet">
              当前使用默认计划。选择新的检查频率后再保存。
            </p>
          )}
          {mode === "manual" && (
            <p>仅手动检查。展开来源，点击「立即同步」时才会读取。</p>
          )}
          {mode === "interval" && (
            <label className="work-field">
              每隔几小时检查一次
              <input
                type="number"
                inputMode="numeric"
                min={1}
                max={168}
                step={1}
                value={hours}
                placeholder="1 至 168 的整数"
                onChange={(e) => setHours(e.target.value)}
              />
            </label>
          )}
          {mode === "fixed" && (
            <>
              <div className="work-field">
                每周重复
                <div
                  className="scope-choices"
                  role="group"
                  aria-label="每周重复"
                >
                  {weekdays.map((day, index) => {
                    const value = index + 1;
                    const selected = days.includes(value);
                    return (
                      <button
                        key={day}
                        type="button"
                        aria-pressed={selected}
                        onClick={() =>
                          setDays(
                            selected
                              ? days.filter((d) => d !== value)
                              : [...days, value],
                          )
                        }
                      >
                        {day}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="work-field">
                检查时间 · 上海时间
                <div className={styles.slots}>
                  {times.map((time, index) => (
                    <div className={styles.slot} key={index}>
                      <input
                        type="time"
                        aria-label={"检查时间 " + (index + 1)}
                        value={time}
                        onChange={(e) =>
                          setTimes(
                            times.map((t, i) =>
                              i === index ? e.target.value : t,
                            ),
                          )
                        }
                      />
                      <button
                        type="button"
                        className="icon-button"
                        disabled={times.length === 1}
                        aria-label={"移除时间 " + (index + 1)}
                        onClick={() =>
                          setTimes(times.filter((_, i) => index !== i))
                        }
                      >
                        <X size={16} aria-hidden />
                      </button>
                    </div>
                  ))}
                  <button
                    type="button"
                    className="outline-action"
                    disabled={times.length >= 8}
                    onClick={() => setTimes([...times, ""])}
                  >
                    <Plus aria-hidden size={16} />
                    增加时间
                  </button>
                </div>
                <small>每个选中的日期都会按这些时刻检查，最多 8 个。</small>
              </div>
            </>
          )}
        </fieldset>
        <p className="quiet">保存会替换此来源的原计划，不会立即同步。</p>
        {submitted && typeof plan === "string" && (
          <p className="error-line" role="alert">
            {plan}
          </p>
        )}
        <ActionError error={action.error} />
        <div className="work-actions end">
          <button
            type="button"
            className="text-link"
            disabled={action.busy}
            onClick={cancel}
          >
            取消
          </button>
          <button
            type="submit"
            className="work-button"
            disabled={action.disabled || !mode || unchanged}
          >
            {review
              ? action.busy
                ? "核对中…"
                : "预览新计划"
              : action.busy
                ? "保存中…"
                : "保存计划"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

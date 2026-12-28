import type { Source } from "./operations";

type Plan = NonNullable<Source["schedule"]>;

export function samePlan(a: Source["schedule"], b: Plan) {
  if (a?.mode !== b.mode) return false;
  if (a.mode === "manual") return true;
  if (a.mode === "interval")
    return b.mode === "interval" && a.hours === b.hours;
  return (
    b.mode === "fixed" &&
    a.days.join() === b.days.join() &&
    a.times.join() === b.times.join()
  );
}

export function planText(plan: NonNullable<Source["schedule"]>) {
  if (plan.mode === "manual") return "仅手动同步";
  if (plan.mode === "interval") return "每 " + plan.hours + " 小时";
  const days =
    plan.days.length === 7
      ? "每天"
      : plan.days.map((day) => "周" + "一二三四五六日"[day - 1]).join("、");
  return days + " " + plan.times.join("、") + "（上海时间）";
}

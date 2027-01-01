import { z } from "zod";
import { iso, shortDay } from "./calendar";

const day = z.iso.date().refine((s) => !s.startsWith("0000-"));
const count = z.int().nonnegative();
export const presets = ["last_7_days", "last_30_days", "all"] as const;
export const timeLabels = {
  last_7_days: "近 7 天",
  last_30_days: "近 30 天",
  all: "全部",
  custom: "自定义",
} as const;

export const intakeChoice = z
  .discriminatedUnion("mode", [
    z.strictObject({ mode: z.enum(presets), anchor_date: day }),
    z.strictObject({
      mode: z.literal("custom"),
      anchor_date: day,
      start_date: day,
      end_date: day,
    }),
  ])
  .refine(
    (v) =>
      v.mode !== "custom" ||
      (v.start_date <= v.end_date && v.end_date <= v.anchor_date),
  );

export const intakeReceipt = z
  .object({
    mode: z.enum([...presets, "custom"]),
    start_date: day.nullable(),
    end_date: day,
    timezone: z.literal("Asia/Shanghai"),
    as_of: z.int().positive().max(253402300799999),
    limited_by_grant: z.boolean(),
    resumed: z.boolean(),
    outside: count,
    undated: count,
    answers_withheld: count,
  })
  .refine(
    (r) =>
      (r.start_date === null
        ? r.mode === "all" && !r.limited_by_grant
        : r.start_date <= r.end_date &&
          (r.mode !== "all" || r.limited_by_grant)) &&
      r.end_date <= iso(r.as_of),
  );

export type IntakeChoice = z.infer<typeof intakeChoice>;
export type IntakeReceipt = z.infer<typeof intakeReceipt>;
export type Draft = {
  mode: IntakeChoice["mode"];
  anchor_date: string;
  start_date?: string;
  end_date?: string;
};

export function firstWeek(today: string): IntakeChoice {
  return { mode: "last_7_days", anchor_date: today };
}

// Calendar arithmetic on date strings must not depend on the browser's zone or DST.
function shift(value: string, n: number) {
  const date = new Date(value + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() + n);
  return date.toISOString().slice(0, 10);
}
export function bounds(v: IntakeChoice) {
  if (v.mode === "custom") return { from: v.start_date, to: v.end_date };
  const to = v.anchor_date;
  return {
    from:
      v.mode === "all" ? null : shift(to, v.mode === "last_7_days" ? -6 : -29),
    to,
  };
}

export function rangeText(
  from: string | null,
  to: string,
  includeYear = false,
) {
  if (!from) return "所选来源在本机可用的全部记录";
  const years = includeYear || from.slice(0, 4) !== to.slice(0, 4);
  if (from === to) return shortDay(to, years);
  return (
    shortDay(from, years) +
    "至 " +
    shortDay(to, from.slice(0, 4) !== to.slice(0, 4))
  );
}

export function receiptText(r: IntakeReceipt) {
  const span = r.start_date
    ? rangeText(r.start_date, r.end_date, true)
    : "截至 " + shortDay(r.end_date, true);
  return (
    timeLabels[r.mode] +
    " · " +
    span +
    (r.limited_by_grant ? "（已按授权范围缩短）" : "") +
    (r.resumed ? " · 接续上次收录" : "")
  );
}
export function receiptNotes(r: IntakeReceipt) {
  return [
    r.outside && r.outside + " 条不在本次时间范围内",
    r.undated &&
      r.undated +
        (r.start_date ? " 条日期不明，未收录" : " 条日期不明，按全部范围核对"),
    r.answers_withheld &&
      r.answers_withheld + " 条回答超出范围或日期不明，未导入回答",
  ]
    .filter(Boolean)
    .join("；");
}

export function chooseDay(draft: Draft, value: string): Draft {
  const { start_date: start, end_date: end, anchor_date } = draft;
  if (value > anchor_date || !day.safeParse(value).success) return draft;
  if (!start || end) return { mode: "custom", anchor_date, start_date: value };
  return {
    mode: "custom",
    anchor_date,
    start_date: value < start ? value : start,
    end_date: value < start ? start : value,
  };
}

export function monthDays(month: string) {
  const first = new Date(month + "-01T00:00:00Z");
  const blanks = (first.getUTCDay() + 6) % 7;
  first.setUTCMonth(first.getUTCMonth() + 1, 0);
  return Array.from({ length: blanks + first.getUTCDate() }, (_, i) =>
    i < blanks ? "" : month + "-" + String(i - blanks + 1).padStart(2, "0"),
  );
}

export function adjacentMonth(month: string, direction: -1 | 1) {
  const date = new Date(month + "-01T00:00:00Z");
  date.setUTCMonth(date.getUTCMonth() + direction);
  return date.toISOString().slice(0, 7);
}

// Confirm exactly the displayed dates. Only an existing grant may narrow them.
export function matchesWindow(
  sent: IntakeChoice,
  job: { window?: IntakeReceipt | null; created_at: number },
  first: boolean,
) {
  const r = job.window;
  if (
    !r ||
    r.mode !== sent.mode ||
    iso(job.created_at) !== sent.anchor_date ||
    r.as_of > job.created_at ||
    (!r.resumed && r.as_of !== job.created_at) ||
    (first && (r.resumed || r.limited_by_grant))
  )
    return false;
  const { from, to } = bounds(sent);
  return (
    r.end_date === to &&
    (r.limited_by_grant
      ? !!r.start_date && (!from || r.start_date > from)
      : r.start_date === from)
  );
}

// The counters change while reading, the confirmed scope and snapshot cannot.
export function sameWindow(a?: IntakeReceipt | null, b?: IntakeReceipt | null) {
  if (!a || !b) return !a && !b;
  return (
    a.mode === b.mode &&
    a.start_date === b.start_date &&
    a.end_date === b.end_date &&
    a.as_of === b.as_of &&
    a.limited_by_grant === b.limited_by_grant &&
    a.resumed === b.resumed
  );
}

// Repeating a relative preset on a later day must never silently move the dates.
export function retryWindow(
  r: IntakeReceipt,
  today: string,
): IntakeChoice | null {
  if (r.mode !== "custom" && !r.limited_by_grant && r.end_date === today)
    return { mode: r.mode, anchor_date: today };
  if (!r.start_date || r.end_date > today) return null;
  return {
    mode: "custom",
    anchor_date: today,
    start_date: r.start_date,
    end_date: r.end_date,
  };
}

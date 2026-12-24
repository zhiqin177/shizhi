import type { Choices, PrefInput } from "./journal";
export type Draft = { prefer: string; reduce: string; days: string };
export function preferencesDraft(c: Choices): Draft {
  return {
    prefer: c.prefer.join("，"),
    reduce: c.reduce.join("，"),
    days: c.days === null ? "" : String(c.days),
  };
}
export function splitTopics(s: string) {
  return s
    .split(/[,，\n]/u)
    .map((item) => item.trim())
    .filter(Boolean);
}
export function checkedPreferences(
  draft: Draft,
): { error: string } | { value: PrefInput } {
  const prefer = splitTopics(draft.prefer),
    reduce = splitTopics(draft.reduce);
  const topics = prefer.concat(reduce);
  if (!topics.length && !draft.days)
    return { error: "请填写至少一个主题或临期天数。" };
  if (prefer.length > 6 || reduce.length > 6)
    return { error: "每栏最多填 6 个主题。" };
  if (topics.some((x) => [...x].length > 32 || /\p{Cc}/u.test(x)))
    return { error: "每个主题限 32 个字，不能含控制字符。" };
  if (
    new Set(topics.map((x) => x.normalize("NFKC").toLowerCase())).size !==
    topics.length
  )
    return { error: "同一主题只能填写一次，请检查两栏。" };
  if (draft.days && !/^(?:[0-9]|[12]\d|30)$/.test(draft.days))
    return { error: "请填 0 到 30 之间的整数，或留空使用默认值。" };
  return {
    value: { prefer, reduce, days: draft.days ? Number(draft.days) : null },
  };
}
export function horizon(days: number | null, defaultDays: number) {
  return days === null
    ? "默认提前 " + defaultDays + " 天"
    : days === 0
      ? "仅到期当天"
      : "提前 " + days + " 天";
}

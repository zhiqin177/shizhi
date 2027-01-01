import { ReadError } from "./client";
import { journal, type Choices, type PrefInput } from "./journal";
import { checkedPreferences } from "./preferences";
import { get, send } from "./reader-data";
import { catalog, skill } from "./read-preferences";

export const ranks = ["优先", "默认", "减少"] as const;
export type Rank = (typeof ranks)[number];
const defaultSubjects = [
  "语音交互",
  "AI 动态",
  "技术深读",
  "产品方法",
  "研究问答",
];
const key = (topic: string) => topic.normalize("NFKC").toLowerCase();
export function subjects(c: PrefInput) {
  const all = [...c.prefer, ...c.reduce, ...defaultSubjects];
  return all.filter((x, i) => all.findIndex((y) => key(x) === key(y)) === i);
}
export function rank(c: PrefInput, topic: string): Rank {
  return c.prefer.includes(topic)
    ? "优先"
    : c.reduce.includes(topic)
      ? "减少"
      : "默认";
}
export function setRank(
  c: PrefInput,
  topic: string,
  level: Rank,
  original: PrefInput = c,
): PrefInput {
  // A custom topic stays in this menu after returning it to the default rank.
  if (!subjects(original).includes(topic) || rank(c, topic) === level) return c;
  const prefer = c.prefer.filter((t) => t !== topic);
  const reduce = c.reduce.filter((t) => t !== topic);
  if (level === "优先") prefer.push(topic);
  if (level === "减少") reduce.push(topic);
  return { prefer, reduce, days: c.days };
}
export function samePreference(a: PrefInput, b: PrefInput) {
  return (
    a.days === b.days &&
    ["prefer", "reduce"].every((k) => {
      const field = k as "prefer" | "reduce";
      return (
        a[field].length === b[field].length &&
        a[field].every((t) => b[field].includes(t))
      );
    })
  );
}

function stale(): never {
  throw new ReadError("stale", 409);
}
export function verifyTopics(c: Choices, next: PrefInput) {
  if (c.days !== next.days) return "请重新核对原有的临期提醒。";
  if (!next.prefer.length && !next.reduce.length && next.days === null)
    return null;
  const checked = checkedPreferences({
    prefer: next.prefer.join("，"),
    reduce: next.reduce.join("，"),
    days: next.days === null ? "" : String(next.days),
  });
  if ("error" in checked) return checked.error;
  if (!samePreference(checked.value, next))
    return "自定义主题含有分隔符，请在管理偏好中核对。";
  return null;
}
export async function saveTopics(c: Choices, next: PrefInput) {
  if (verifyTopics(c, next) || samePreference(c, next)) stale();
  const reset =
    !next.prefer.length && !next.reduce.length && next.days === null;
  const saved = reset
    ? await journal.clear(c.version)
    : await journal.choose(c.version, next);
  if (!samePreference(next, saved)) stale();
  return saved;
}
export function readSkills(signal: AbortSignal) {
  return get("settings/skills?offset=0&limit=12", catalog, signal);
}
export type BuiltinSetting = Awaited<
  ReturnType<typeof readSkills>
>["builtin"][number];
export async function saveSkill(row: BuiltinSetting) {
  const next = await send(
    "skills/" + row.skill,
    skill,
    { enabled: !row.enabled, version: row.version, confirm: true },
    "PUT",
  );
  if (
    next.skill !== row.skill ||
    next.enabled === row.enabled ||
    next.version <= row.version
  )
    stale();
  return next;
}

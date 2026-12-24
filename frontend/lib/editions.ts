import { z } from "zod";
import { iso, hm } from "./calendar";
z.config({ jitless: true });
const count = z.int().nonnegative();
const stamp = count.max(253402300799999);
const text = z.string();
const date = z.iso.date();
const flag = z.boolean();
const category = z.enum(["question", "competitor", "investigation", "report"]);
const origin = z.enum([
  "orca",
  "grok",
  "reports",
  "grok_daily",
  "manual",
  "codex",
  "claude",
  "deepseek",
  "workbuddy",
  "qwen",
  "gemini",
  "ai",
]);
export const issueSchema = z.object({
  kind: z.enum(["noon", "evening"]),
  start_at: stamp,
  cutoff: stamp,
  created_at: stamp,
  catch_up: flag,
});
const clip = z.object({
  title: text,
  excerpt: text,
  state: z.enum(["available", "withdrawn", "corrected"]),
  late: flag,
  published_at: stamp.nullable(),
});
export const article = clip.extend({
  topic: text,
  source: text,
  stated_date: flag,
  kind: z
    .enum(["announcement", "benchmark", "feedback", "practice", "lead"])
    .nullable(),
  method: text,
  step: text,
});
export const readingSchema = z.object({
  as_of: stamp,
  next_at: stamp,
  generating: flag,
  last_success: stamp.nullable(),
  latest: issueSchema.nullable(),
  issue: issueSchema.nullable(),
  incomplete: count,
  pending: count,
  actions: z.array(
    z.object({
      name: text,
      next_step: text,
      stage: text,
      due: date.nullable(),
      changed: flag,
    }),
  ),
  items: z.array(clip.extend({ missing: flag, sources: z.array(origin) })),
  total: count,
  offset: count,
  news: z.array(article),
  news_total: count,
  news_offset: count,
});

export type Issue = z.infer<typeof issueSchema>;
export type Reading = z.infer<typeof readingSchema>;
export type Article = z.infer<typeof article>;

// Desktop and phone validate the exact same read-only projection. The compact
// Today sheet only needs the fields above and remains compatible with 3-1.
const item = clip.extend({
  received_at: stamp.nullable(),
  category: category.nullable(),
  missing: flag,
  sources: z.array(origin),
  revision: z.enum(["import", "manual", "answer", "update"]).nullable(),
});
export const editionSchema = readingSchema
  .extend({
    start_at: stamp,
    history: z.array(issueSchema).max(14),
    more_history: flag,
    synced_at: stamp.nullable(),
    actions: z.array(
      readingSchema.shape.actions.element.extend({
        confirmed_at: stamp,
        near: flag,
        risk: text,
      }),
    ),
    items: z.array(item).max(20),
    news: z
      .array(article.extend({ url: text, received_at: stamp.nullable() }))
      .max(12),
  })
  .refine((r) => {
    const consistent = (i: Issue) =>
      i.start_at < i.cutoff &&
      i.created_at >= i.cutoff &&
      i.created_at <= r.as_of &&
      hm(i.cutoff) === (i.kind === "noon" ? "12:00" : "18:00");
    return (
      r.start_at <= r.as_of &&
      r.next_at > r.as_of &&
      (!r.issue || (r.issue.start_at === r.start_at && consistent(r.issue))) &&
      (!r.latest || consistent(r.latest)) &&
      r.history.every(
        (i, n, a) => consistent(i) && (!n || i.cutoff < a[n - 1].cutoff),
      ) &&
      (r.items.length === 0 || r.items.length + r.offset <= r.total) &&
      (r.news.length === 0 || r.news.length + r.news_offset <= r.news_total) &&
      r.items.every((i) => i.state !== "available" || !!i.category) &&
      r.news.every((i) => i.state !== "available" || !!i.kind)
    );
  });
export type Edition = z.infer<typeof editionSchema>;
export type EditionQuery = {
  cutoff?: number;
  before?: number;
  offset?: number;
  news_offset?: number;
};
export type ReadingNote = Edition["items"][number] | Edition["news"][number];
export function matchesEdition(r: Edition, q: EditionQuery) {
  return (
    r.issue?.cutoff === q.cutoff &&
    r.offset === (q.offset ?? 0) &&
    r.news_offset === (q.news_offset ?? 0) &&
    (!q.before || r.history.every((i) => i.cutoff < q.before!))
  );
}
export const validTime = (v: string) =>
  /^[1-9]\d{0,14}$/.test(v) && Number(v) <= 253402300799999;
export function forIssue(cutoff: number): EditionQuery {
  // Include the other issue from the same Shanghai day even on an old archive page.
  return { cutoff, before: Date.parse(iso(cutoff) + "T23:59:59.999+08:00") };
}
export function matchingDay(r: Edition) {
  const selected = r.issue ?? r.latest;
  if (!selected) return [];
  const all = [selected, ...r.history];
  return all
    .filter(
      (i, n) =>
        iso(i.cutoff) === iso(selected.cutoff) &&
        all.findIndex((it) => it.cutoff === i.cutoff) === n,
    )
    .sort((a, b) => a.cutoff - b.cutoff);
}
export function sourceUrl(raw: string) {
  if (!raw || raw !== raw.trim() || /[\\\p{Cc}]/u.test(raw)) return;
  try {
    const url = new URL(raw);
    if (
      url.protocol !== "https:" ||
      url.username ||
      url.password ||
      !url.hostname ||
      /(?:^|\.)(?:example|invalid|localhost|local|test)\.?$/i.test(url.hostname)
    )
      return;
    return url.href;
  } catch {
    return;
  }
}

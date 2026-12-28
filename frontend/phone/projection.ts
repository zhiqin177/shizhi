import { z } from "zod";
import { editionSchema, sourceUrl, type EditionQuery } from "@/lib/editions";

// These projections belong to a single phone. No schema accepts a desktop
// project, an approval identifier, a file path field or an unversioned fallback.
const date = z.iso.date();
const localMinute = z.iso
  .datetime({ local: true, precision: -1 })
  .refine((s) => s.length === 16 && date.safeParse(s.slice(0, 10)).success);
export { projectsSchema } from "./progress/contract";
export type {
  ProjectsPage as Projects,
  ProgressCard as Progress,
} from "./progress/contract";

const timeInfo = z
  .strictObject({
    basis: z.enum(["original", "daily", "record", "confirmed", "unknown"]),
    precision: z.enum(["day", "minute", "unknown"]),
    datetime: z.string().nullable(),
    label: z.string().max(64),
  })
  .refine((info) => {
    const stamp = info.datetime;
    if (info.precision === "unknown")
      return (
        stamp === null &&
        info.basis === "unknown" &&
        info.label === "时间未注明"
      );
    if (
      !stamp ||
      info.basis === "unknown" ||
      !date.safeParse(stamp.slice(0, 10)).success
    )
      return false;
    // The reader contract uses Shanghai wall time. Never backfill the publication
    // minute from the epoch used for sorting, or shift the label to the phone zone.
    if (info.precision === "day")
      return stamp.length === 10 && !info.label.includes(":");
    return (
      stamp.endsWith("+08:00") &&
      localMinute.safeParse(stamp.slice(0, -6)).success &&
      info.label.endsWith(stamp.slice(11, 16))
    );
  });
const section = z.enum(["news", "tech", "product", "research"]);
const entry = z.strictObject(editionSchema.shape.items.element.shape);
const article = z.strictObject({
  ...editionSchema.shape.news.element.shape,
  stated_time: z.boolean(),
});
const slot = z
  .strictObject({
    section: section.nullable(),
    day: date.nullable(),
    story: z.union([article, entry]),
    time_info: timeInfo,
  })
  .refine(({ story, section, day, time_info: info }) => {
    if (story.state !== "available")
      return !section && day === null && info.precision === "unknown";
    if (!section || day !== (info.datetime?.slice(0, 10) ?? null)) return false;
    if ("kind" in story) {
      if (!story.kind) return false;
      if (
        info.basis === "original" &&
        (!story.stated_date ||
          (info.precision === "minute" && !story.stated_time))
      )
        return false;
    } else if (!story.category) return false;
    return true;
  });
const offset = z.int().min(0).max(10000000);
const cursor = z.strictObject({
  cutoff: z.int().min(1).max(253402300799999).nullable(),
  before: z.null(),
  offset,
  news_offset: offset,
});
export const feedSchema = z.strictObject({
  schema_version: z.literal("phone.feed.v1"),
  today: date,
  // The cursor is authoritative even if a whole window consists of
  // corrected/withdrawn entries. Never keep their previous text in memory.
  items: z
    .array(slot)
    .max(160)
    .transform((items) => items.filter((i) => i.story.state === "available")),
  next_page: cursor.nullable(),
});
// The new projection is opt-in. A feed.v1 slot deliberately continues to
// reject "original", even if the article itself would be public.
function publicLink(value: string) {
  if (!value) return true;
  if (value.length > 400 || !sourceUrl(value)) return false;
  const parts =
    /^https:\/\/((?:[a-z\d-]+\.)+[a-z]{2,63})(\/[^?]*)?(?:\?(?:v|id)=[\w-]{1,32})?$/i.exec(
      value,
    );
  if (
    !parts ||
    /\.(?:internal|home|lan|arpa|onion)$/i.test(parts[1]) ||
    /[^!-~]|[\\@#<>"']/.test(value)
  )
    return false;
  try {
    const path = decodeURIComponent(parts[2] ?? "");
    return (
      !path.startsWith("//") &&
      !/[\p{Cc}\s\\?#@%]/u.test(path) &&
      !path.split("/").includes("..")
    );
  } catch {
    return false;
  }
}
const originalSchema = z
  .strictObject({
    state: z.enum(["available", "missing", "ambiguous"]),
    text: z
      .string()
      .refine(
        (s) =>
          s.length <= 16384 &&
          [...s].length <= 8192 &&
          !/\p{Surrogate}/u.test(s),
      ),
    source: z.string(),
    url: z.string().refine(publicLink),
    position: z.int().positive().nullable(),
  })
  .refine((o) =>
    o.state === "available"
      ? !!o.text.trim() && !!o.source.trim()
      : o.text === "" && o.position === null,
  );
const newsSlot = slot
  .safeExtend({ original: originalSchema.optional() })
  .refine(({ story, section, time_info, original }) => {
    if (!original) return true;
    if (
      !("kind" in story) ||
      story.state !== "available" ||
      section === "research" ||
      time_info.basis === "confirmed"
    )
      return false;
    return (
      (!original.source || original.source === story.source) &&
      (!original.url || original.url === story.url) &&
      publicLink(story.url)
    );
  });
export const newsSchema = feedSchema.extend({
  schema_version: z.literal("phone.news.v1"),
  items: z
    .array(newsSlot)
    .max(160)
    .transform((items) => items.filter((i) => i.story.state === "available")),
});
export type Feed = z.infer<typeof feedSchema>;
export type News = z.infer<typeof newsSchema>;
export type WindowPage = Feed | News;
export type Slot = z.infer<typeof newsSlot>;
export type Section = z.infer<typeof section>;
export type FeedQuery = Pick<EditionQuery, "cutoff" | "offset" | "news_offset">;

// Before phone.news.v1, this value identified an eligible public slot.
// It also covered unbranded files. Never rewrite the authenticated response.
export function legacyAttribution(label: string) {
  if (label === "Grok Bot 日报 · 本人核对") return "每日资讯 · 本人核对";
  return label === "Grok Bot 日报" ? "每日资讯" : label;
}

export function continuation(page: WindowPage): FeedQuery | undefined {
  const q = page.next_page;
  if (!q) return;
  return {
    ...(q.cutoff === null ? {} : { cutoff: q.cutoff }),
    offset: q.offset,
    news_offset: q.news_offset,
  };
}
export function advances(from: FeedQuery, page: WindowPage) {
  const q = continuation(page);
  if (!q) return true;
  if (from.cutoff !== q.cutoff)
    return (
      q.cutoff !== undefined &&
      (from.cutoff === undefined || q.cutoff < from.cutoff)
    );
  const news = (q.news_offset ?? 0) - (from.news_offset ?? 0);
  const entries = (q.offset ?? 0) - (from.offset ?? 0);
  return entries >= 0 && news >= 0 && (entries > 0 || news > 0);
}

import { z } from "zod";
import { editionSchema, type EditionQuery } from "@/lib/editions";

// These projections belong to a single phone. Neither schema accepts a desktop
// project, an approval identifier, a file path field or an unversioned fallback.
const date = z.iso.date();
const dayOrBlank = z.union([date, z.literal("")]);
const localMinute = z.iso
  .datetime({ local: true, precision: -1 })
  .refine((s) => s.length === 16 && date.safeParse(s.slice(0, 10)).success);
const line = (max: number, min = 0) =>
  z.string().refine((s) => {
    const n = Array.from(s).length;
    return n >= min && n <= max;
  });
const historyDate = z
  .string()
  .max(14)
  .refine((s) => {
    if (date.safeParse(s).success) return true;
    const parts = /^(\d\d?) ?月 ?(\d\d?) ?日$/.exec(s);
    return (
      !!parts &&
      date.safeParse(
        "2000-" + parts[1].padStart(2, "0") + "-" + parts[2].padStart(2, "0"),
      ).success
    );
  });
const progress = z.strictObject({
  alias: line(32, 1),
  glyph: z.enum(["layers", "voice", "folder"]).nullish(),
  stage: line(24),
  latest: line(140, 1),
  next: line(120),
  due: dayOrBlank,
  updated: z.union([localMinute, z.literal("")]),
  history: z.array(z.tuple([historyDate, line(64, 1)])).max(5),
});
export const projectsSchema = z.strictObject({
  schema_version: z.literal("phone.projects.v1"),
  items: z.array(progress).max(20),
});
export type Projects = z.infer<typeof projectsSchema>;
export type Progress = Projects["items"][number];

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
export type Feed = z.infer<typeof feedSchema>;
export type Slot = Feed["items"][number];
export type Section = z.infer<typeof section>;
export type FeedQuery = Pick<EditionQuery, "cutoff" | "offset" | "news_offset">;

export function continuation(page: Feed): FeedQuery | undefined {
  const q = page.next_page;
  if (!q) return;
  return {
    ...(q.cutoff === null ? {} : { cutoff: q.cutoff }),
    offset: q.offset,
    news_offset: q.news_offset,
  };
}
export function advances(from: FeedQuery, page: Feed) {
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

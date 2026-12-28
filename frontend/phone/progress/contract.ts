import { z } from "zod";

// Match PhoneProgressCard, including Python's Unicode code point limits.
// An edition action or a desktop approval is never a substitute for this page.
const text = (max: number, required = false) =>
  z
    .string()
    .refine(
      (s) => s.trim() === s && (!required || s !== "") && [...s].length <= max,
    );
const date = z.iso.date().refine((s) => !s.startsWith("0000-"));
const minute = z.iso
  .datetime({ local: true, precision: -1 })
  .refine((s) => s.length === 16 && date.safeParse(s.slice(0, 10)).success);
const day = z.string().refine((s) => {
  if (date.safeParse(s).success) return true;
  const match = /^([0-9]{1,2}) ?月 ?([0-9]{1,2}) ?日$/.exec(s);
  if (!match) return false;
  // Use a leap year only to validate month/day, never to fill in a missing year.
  return date.safeParse(
    ["2000", match[1].padStart(2, "0"), match[2].padStart(2, "0")].join("-"),
  ).success;
});

const progressCard = z.strictObject({
  alias: text(32, true),
  glyph: z.enum(["layers", "voice", "folder"]).optional(),
  stage: text(24),
  latest: text(140, true),
  next: text(120),
  due: z.union([date, z.literal("")]),
  updated: z.union([minute, z.literal("")]),
  history: z.array(z.tuple([day, text(64, true)])).max(5),
});

export const projectsSchema = z.strictObject({
  schema_version: z.literal("phone.projects.v1"),
  items: z
    .array(progressCard)
    .max(20)
    .refine(
      (items) => new Set(items.map((item) => item.alias)).size === items.length,
    ),
});
export type ProgressCard = z.infer<typeof progressCard>;
export type ProjectsPage = z.infer<typeof projectsSchema>;

// The host supplies a stable function bound to one active, compatible session.
// It owns encryption and session invalidation. This UI never receives device keys.
export type ReadProjects = (
  command: Readonly<{ operation: "projects" }>,
  signal: AbortSignal,
) => Promise<unknown>;

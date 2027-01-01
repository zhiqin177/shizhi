import { z } from "zod";
import { id, text, revision } from "./reader-data";
const hex = text.regex(/^#[\da-fA-F]{6}$/);
export const prefs = z.object({
  font: z.enum([
    "system",
    "serif",
    "sans",
    "mono",
    "kai",
    "song_medium",
    "sans_medium",
  ]),
  font_size: z.number().int().min(12).max(36),
  line_height: z.number().min(1.2).max(2.6),
  paper: z.enum(["white", "ivory", "sage", "gray", "custom", "mist", "night"]),
  custom_color: hex,
  theme: z.enum(["light", "dark"]),
});
export type Preferences = z.infer<typeof prefs>;
export const settings = z.object({
  schema_version: z.literal("reading.space.v1"),
  version: revision,
  preferences: prefs,
  defaults: prefs,
  preview: z.object({ text, background: hex, foreground: hex }),
});
export const typography = (s: z.infer<typeof settings>) => ({
  fontSize: s.preferences.font_size,
  lineHeight: s.preferences.line_height,
  color: s.preview.foreground,
  background: s.preview.background,
  fontWeight: s.preferences.font.endsWith("_medium") ? 600 : 400,
  fontFamily: {
    system: "inherit",
    serif: "var(--serif)",
    sans: "sans-serif",
    mono: "monospace",
    kai: '"LXGW WenKai", "Kaiti SC", "STKaiti", "KaiTi", serif',
    song_medium: "var(--serif)",
    sans_medium: "sans-serif",
  }[s.preferences.font],
});
const permission = z.object({ key: text, label: text, scope: text });
export const permissions = z.object({
  schema_version: z.literal("reading.space.v1"),
  allowed: z.array(permission),
  blocked: z.array(permission),
});
const option = z.object({
  key: z.enum([
    "off",
    "local",
    "chatgpt",
    "deepseek",
    "api",
    "ocr",
    "embedding",
  ]),
  label: text,
  model: text,
  selectable: z.boolean(),
  reason: text,
});
export const choice = z.object({
  task: z.enum(["text", "vision", "retrieval", "rerank"]),
  title: text,
  version: revision,
  selected: option.shape.key,
  recommended: option.shape.key,
  needs_confirmation: z.boolean(),
  options: z.array(option),
});
export const models = z.object({
  schema_version: z.literal("model.choices.v1"),
  advisory_only: z.literal(true),
  revision: text.min(1).max(80).optional(),
  items: z.array(choice),
});
const key = text.regex(/^[a-z-]{1,40}$/);
export const skill = z.object({
  skill: key,
  title: text,
  enabled: z.boolean(),
  version: revision,
  uses: z.number().int().min(0),
});
const policy = z.object({ recipient: text, scope: text, limits: text });
const builtin = skill.extend({ description: text, ...policy.shape });
export const draft = z.object({
  skill: key,
  name: text,
  description: text,
  question: text,
  constraints: text,
  report_format: text,
});
export const saved = draft.extend({
  id,
  enabled: z.boolean(),
  version: revision,
  skill_enabled: z.boolean(),
  skill_version: revision,
  ...policy.shape,
});
export const catalog = z.object({
  schema_version: z.literal("skill.library.v1"),
  builtin: z.array(builtin),
  items: z.array(saved),
  total: z.number(),
  offset: z.number(),
  assistant_available: z.boolean(),
  model_authoring: z
    .strictObject({
      state: z.enum(["ready", "off", "stale", "check", "blocked"]),
      message: text.trim().min(1).max(160),
    })
    .nullish(),
});
export const proposal = z.object({
  source: z.enum(["template", "assistant"]),
  draft: draft.strict(),
  notice: text.trim().min(1).max(200),
  saved: z.literal(false),
  sent: z.literal(false),
});
export const sample = policy.extend({
  id,
  version: revision,
  instruction: text,
  sent: z.literal(false),
});

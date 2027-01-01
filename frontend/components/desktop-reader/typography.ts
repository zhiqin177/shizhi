import type { z } from "zod";
import { ReadError } from "@/lib/client";
import { darkPaper } from "@/lib/print-settings";
import { prefs, settings, type Preferences } from "@/lib/read-preferences";
import * as api from "@/lib/reader-data";
import { defaults, type Appearance } from "./appearance";

const path = "reading/space/settings";
// A PUT replaces the complete preference object. Refuse to drop fields from a
// newer service when this desktop client cannot represent their wire format.
const contract = settings.extend({ preferences: prefs.strict() });
export type Typography = z.infer<typeof settings>;

// The article reader uses fixed, CSP-safe CSS classes. Older settings may
// support more values. Opening this page must never rewrite those settings.
export function forReader(p: Preferences): Appearance {
  const size = Math.max(16, Math.min(23, p.font_size));
  const desired = p.line_height * size;
  const line = ([34, 30, 40, 32, 37] as const).reduce((best, next) =>
    Math.abs(desired - next) < Math.abs(desired - best) ? next : best,
  );
  return {
    size,
    line,
    font: p.font === "system" || p.font === "mono" ? "sans" : p.font,
    paper:
      p.paper === "night"
        ? "night"
        : p.theme === "dark"
          ? "dark"
          : p.paper === "ivory"
            ? "warm"
            : p.paper === "custom"
              ? "white"
              : p.paper,
  };
}

export function isInitial(record: Typography) {
  return (
    record.version === 1 && samePreferences(record.preferences, record.defaults)
  );
}

export function serviceAppearance(record: Typography) {
  return isInitial(record) ? defaults : forReader(record.preferences);
}

function samePreferences(left: Preferences, right: Preferences) {
  return (Object.keys(left) as (keyof Preferences)[]).every(
    (key) => left[key] === right[key],
  );
}

function forSave(
  record: Typography,
  value: Appearance,
  changed: Partial<Appearance>,
): Preferences {
  const previous = record.preferences;
  const first = isInitial(record);
  const dimensions =
    first || changed.size !== undefined || changed.line !== undefined;
  const paper = first || changed.paper !== undefined;
  return {
    ...previous,
    font: first || changed.font !== undefined ? value.font : previous.font,
    font_size:
      first || changed.size !== undefined ? value.size : previous.font_size,
    line_height: dimensions
      ? Math.round((value.line / value.size) * 100) / 100
      : previous.line_height,
    paper: paper
      ? value.paper === "warm"
        ? "ivory"
        : value.paper === "dark"
          ? "white"
          : value.paper
      : previous.paper,
    theme: paper ? (darkPaper(value.paper) ? "dark" : "light") : previous.theme,
  };
}

export function updateChanges(
  baseline: Appearance,
  changed: Partial<Appearance>,
  patch: Partial<Appearance>,
) {
  const next = { ...changed, ...patch };
  for (const key of Object.keys(patch) as (keyof Appearance)[]) {
    // A repeated click keeps any explicit reset of a legacy value.
    if (next[key] === baseline[key] && changed[key] !== next[key])
      delete next[key];
  }
  return next;
}

// A reset also replaces legacy values that only look like desktop defaults.
// Compare spacing at the original size so undoing a size change undoes it too.
export function defaultChanges(record: Typography, baseline: Appearance) {
  const p = record.preferences;
  const encoded = isInitial(record) ? p : forSave(record, baseline, baseline);
  const changed: Partial<Appearance> = {};
  if (baseline.font !== defaults.font || encoded.font !== p.font)
    changed.font = defaults.font;
  if (baseline.size !== defaults.size || encoded.font_size !== p.font_size)
    changed.size = defaults.size;
  if (baseline.line !== defaults.line || encoded.line_height !== p.line_height)
    changed.line = defaults.line;
  if (
    baseline.paper !== defaults.paper ||
    encoded.paper !== p.paper ||
    encoded.theme !== p.theme
  )
    changed.paper = defaults.paper;
  return changed;
}

export function readTypography(signal: AbortSignal) {
  return api.get(path, contract, signal);
}

export async function saveTypography(
  record: Typography,
  value: Appearance,
  changed: Partial<Appearance>,
) {
  const preferences = forSave(record, value, changed);
  const accepted = await api.send(
    path,
    contract,
    { preferences, version: record.version, confirm: true },
    "PUT",
  );
  // The local service increments once for a change and keeps its version for a no-op.
  const expected =
    record.version + (samePreferences(preferences, record.preferences) ? 0 : 1);
  if (
    accepted.version !== expected ||
    !samePreferences(accepted.preferences, preferences)
  )
    throw new ReadError("stale", 409);
  return accepted;
}

"use client";

import { useSyncExternalStore } from "react";

// Only on/off choices live in browser storage. No entry IDs, queries, quotes,
// session details or timestamps. Re-read at the point of writing history.
const keys = {
  history: "shizhi.desktop.history.v1",
  reminders: "shizhi.desktop.missing-notices.v1",
};
type Preference = keyof typeof keys;
type State = "on" | "off" | "unavailable";
const changed = "shizhi:reading-options";
const stopped = new Set<Preference>();

function read(key: Preference): State {
  if (stopped.has(key)) return "unavailable";
  try {
    const saved = localStorage.getItem(keys[key]);
    if (saved === null || saved === "1") return "on";
    return saved === "0" ? "off" : "unavailable";
  } catch {
    return "unavailable";
  }
}

export function historyEnabled() {
  return read("history") === "on";
}

export function setReadingOption(key: Preference, enabled: boolean): boolean {
  const value = enabled ? "1" : "0";
  try {
    localStorage.setItem(keys[key], value);
    if (localStorage.getItem(keys[key]) !== value) throw Error("unavailable");
    stopped.delete(key);
  } catch {
    // A failed opt-out must stop writes for the rest of this page even if
    // the previous value is still readable (e.g. a full storage quota).
    if (!enabled) stopped.add(key);
    window.dispatchEvent(new Event(changed));
    return false;
  }
  window.dispatchEvent(new Event(changed));
  return true;
}

function subscribe(update: () => void) {
  window.addEventListener("storage", update);
  window.addEventListener(changed, update);
  return () => {
    window.removeEventListener("storage", update);
    window.removeEventListener(changed, update);
  };
}
export function useReadingOption(key: Preference) {
  return useSyncExternalStore(
    subscribe,
    () => read(key),
    (): State => "unavailable",
  );
}
export function useHistoryEnabled() {
  return useReadingOption("history") === "on";
}

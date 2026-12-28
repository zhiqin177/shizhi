"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import type { Channel } from "@/lib/journal";
import type { Filters } from "@/lib/library";
import { parseView } from "@/lib/today";

// A navigation hint, never a cache of the results. Returning must re-read the
// records and current permissions. Nothing is stored in history, cookies or URLs.
export type ListPlace = {
  id: string;
  filters: Filters;
  offset: number;
  compact: boolean;
  expanded: boolean;
  scroll: number;
};
type PreviewPlace = {
  entry: string;
  scroll: number;
  filtered: boolean;
  pane?: number;
};
export type NewsPlace = {
  article: string;
  version: number;
  report: string;
  filter: { q: string; channel: Channel | ""; offset: number };
  topic: string;
  evidenceOffset: number;
  scroll: number;
};
type Destination = { keyword: string } | ListPlace | PreviewPlace | NewsPlace;
export type Journey = {
  path: string;
  revision: number;
  pending?: Destination;
  arrival?: Destination;
};
export function arrive(old: Journey, path: string, view?: string | null): Journey {
  if (old.path === path) return old;
  const pending = old.pending;
  const next = { path, revision: old.revision + 1 };
  if (!pending) return next;
  if ("keyword" in pending) {
    return path === "/library" ? { ...next, arrival: pending } : next;
  }
  if ("article" in pending) {
    const detail = "/library/" + pending.report;
    if (old.path === "/news" && path === detail) return { ...next, pending };
    if (old.path === detail && path === "/news") return { ...next, arrival: pending };
    return next;
  }
  const preview = "entry" in pending;
  if (preview && pending.pane === undefined) return next;
  const source = preview ? "/today" : "/library";
  const detail = "/library/" + (preview ? pending.entry : pending.id);
  if (old.path === source && path === detail) return { ...next, pending };
  if (old.path === detail && path === source && (!preview || view === "entry:" + pending.entry))
    return { ...next, arrival: pending };
  return next;
}

export function plan(old: Journey, destination: Destination): Journey {
  if (old.path === "/library" && "keyword" in destination)
    return { path: old.path, revision: old.revision + 1, arrival: destination };
  return { ...old, pending: destination };
}

const Visit = createContext<{
  state: Journey;
  send: (d: Destination) => void;
  clear: () => void;
}>({ state: { path: "", revision: 0 }, send: () => {}, clear: () => {} });
export const useJourney = () => useContext(Visit);

export function LibraryJourney({ children }: { children: ReactNode }) {
  const path = usePathname();
  const [state, set] = useState<Journey>({ path, revision: 0 });
  if (path !== state.path) {
    // Back has already restored the hash. A fresh sidebar navigation to
    // Today may still have the old detail URL while the next page renders.
    const view =
      path === "/today" && typeof window !== "undefined" && location.pathname === path
        ? parseView(location.hash.slice(1))
        : null;
    set(arrive(state, path, view));
  }
  const send = useCallback(
    (to: Destination) => set((prev) => plan(prev, to)),
    [],
  );
  const clear = useCallback(
    () =>
      set((prev) =>
        prev.pending || prev.arrival
          ? { path: prev.path, revision: prev.revision + 1 }
          : prev,
      ),
    [],
  );
  useEffect(() => {
    window.addEventListener("pagehide", clear);
    return () => window.removeEventListener("pagehide", clear);
  }, [clear]);
  return (
    <Visit.Provider value={{ state, send, clear }}>{children}</Visit.Provider>
  );
}

export const RecordOrigin = createContext<((id: string) => void) | undefined>(
  undefined,
);
export function RecordLink({
  id,
  className,
  children,
}: {
  id: string;
  className: string;
  children: ReactNode;
}) {
  const remember = useContext(RecordOrigin);
  const { state, send } = useJourney();
  const link = useRef<HTMLAnchorElement>(null);
  const place = state.pending ?? state.arrival;
  const preview = place && "entry" in place && place.entry === id ? place : null;
  // The link mounts only after EntryInfo has re-read the matching document.
  useEffect(() => {
    if (!preview || preview !== state.arrival || preview.pane === undefined)
      return;
    const top = preview.pane;
    const frame = requestAnimationFrame(() => {
      const panel = link.current?.closest<HTMLElement>(".modal-body");
      if (!panel) return;
      link.current?.focus({ preventScroll: true });
      panel.scrollTop = top;
    });
    return () => cancelAnimationFrame(frame);
  }, [preview, state.arrival]);
  return (
    <Link
      ref={link}
      prefetch={false}
      href={"/library/" + id}
      onNavigate={() => {
        remember?.(id);
        const panel = link.current?.closest(".modal-body");
        if (preview && panel) send({ ...preview, pane: panel.scrollTop });
      }}
      className={className}
    >
      {children}
    </Link>
  );
}

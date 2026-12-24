"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import type { Filters } from "@/lib/library";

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
type Destination = { keyword: string } | ListPlace;
export type Journey = {
  path: string;
  revision: number;
  pending?: Destination;
  arrival?: Destination;
};
export function arrive(old: Journey, path: string): Journey {
  if (old.path === path) return old;
  const pending = old.pending;
  const next = { path, revision: old.revision + 1 };
  if (!pending) return next;
  if ("keyword" in pending) {
    return path === "/library" ? { ...next, arrival: pending } : next;
  }
  const detail = "/library/" + pending.id;
  if (old.path === "/library" && path === detail) return { ...next, pending };
  if (old.path === detail && path === "/library")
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
  if (path !== state.path) set(arrive(state, path));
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
  return (
    <Link
      prefetch={false}
      href={"/library/" + id}
      onNavigate={() => remember?.(id)}
      className={className}
    >
      {children}
    </Link>
  );
}

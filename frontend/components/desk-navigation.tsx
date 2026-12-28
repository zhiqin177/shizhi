"use client";

import Link from "next/link";
import { workQuery } from "@/lib/reading-navigation";
import { usePathname, useSearchParams } from "next/navigation";
import {
  createContext,
  startTransition,
  use,
  useContext,
  useLayoutEffect,
  useState,
  useRef,
  type RefObject,
  type ReactNode,
} from "react";
import { DeskReads, type Visit, type Load } from "@/lib/desk-reads";

const Incoming = createContext<Visit | null>(null);
const Navigation = createContext<{
  begin: (href: string) => void;
  target?: string;
  sidebarTop?: RefObject<number>;
  revision?: number;
}>({ begin: () => {} });

// The browser's URL still describes the previous page while React prepares
// the next one. Use the router's destination for filters and launch intents.
export function useDeskQuery() {
  return (
    useSearchParams() ??
    new URLSearchParams(
      typeof window === "undefined" ? "" : window.location.search,
    )
  );
}

export function useWorkKey() {
  const { revision } = useContext(Navigation);
  return (revision ?? 0) + ":" + workQuery(useDeskQuery().toString());
}

function canLeave() {
  return (
    window.dispatchEvent(new Event("shizhi-leave", { cancelable: true })) ||
    window.confirm("放弃本次尚未保存的内容？")
  );
}

export function DeskNavigation({ children }: { children: ReactNode }) {
  const path = usePathname();
  const query = useDeskQuery().toString();
  const here = path + (query ? "?" + query : "");
  const sidebarTop = useRef(0);
  const [reads] = useState(() => new DeskReads(here));
  const [pending, set] = useState<Visit | null>(null);
  const [revision, refresh] = useState(0);
  const arriving = reads.forPage(here, revision);
  const target = pending?.active && !arriving ? pending.to : undefined;

  function begin(href: string) {
    reads.discard();
    // The current section can have local filters, even if its URL is bare.
    // Selecting it again restores the default view. Returning during a slow
    // navigation simply cancels that navigation and keeps the current state.
    const repeat = href === here && !target;
    const next = reads.forPage(href, repeat ? revision + 1 : revision);
    next?.prepare();
    set(next);
    if (repeat) startTransition(() => refresh(revision + 1));
  }

  useLayoutEffect(() => {
    reads.commit(here, revision);
  }, [here, revision, reads]);

  useLayoutEffect(() => {
    const discard = () => reads.discard();
    function traverse(event: NavigateEvent) {
      if (
        event.navigationType === "traverse" &&
        event.cancelable &&
        event.destination.sameDocument &&
        !event.hashChange &&
        !canLeave()
      ) {
        event.preventDefault();
      }
    }
    window.navigation?.addEventListener("navigate", traverse);
    window.addEventListener("pagehide", discard);
    return () => {
      window.navigation?.removeEventListener("navigate", traverse);
      window.removeEventListener("pagehide", discard);
      discard();
    };
  }, [reads]);

  return (
    <Navigation.Provider
      value={{
        begin,
        sidebarTop,
        target,
        revision,
      }}
    >
      <Incoming.Provider value={arriving}>{children}</Incoming.Provider>
    </Navigation.Provider>
  );
}

export function useFirstRead<T>(key: string, load: Load<T>) {
  const visit = useContext(Incoming);
  return visit?.active && visit.includes(key)
    ? use(visit.read(key, load))
    : undefined;
}

export function DeskLink({
  href,
  current,
  close,
  children,
}: {
  href: string;
  current?: boolean;
  close?: () => void;
  children: ReactNode;
}) {
  const { begin, target } = useContext(Navigation);
  return (
    <Link
      href={href}
      prefetch={false}
      aria-current={current ? "page" : undefined}
      aria-busy={target === href || undefined}
      onNavigate={(event) => {
        if (target === href) {
          event.preventDefault();
          return;
        }
        if (!target && href === "/today" && current) {
          event.preventDefault();
          close?.();
          return;
        }
        if (!canLeave()) {
          event.preventDefault();
          return;
        }
        if (href === location.pathname) close?.();
        begin(href);
      }}
    >
      {children}
    </Link>
  );
}

// Each destination owns its authorized buttons. Preserve only the scroll
// offset across mounts, keeping the selected item visible in short windows.
export function Sidebar({ children }: { children: ReactNode }) {
  const { sidebarTop } = useContext(Navigation);
  const rail = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const node = rail.current;
    if (!node || !sidebarTop || !node.clientHeight) return;
    node.scrollTop = sidebarTop.current;
    const active = node
      .querySelector('[aria-current="page"]')
      ?.getBoundingClientRect();
    if (active && active.top < 0) node.scrollTop += active.top;
    if (active && active.bottom > node.clientHeight)
      node.scrollTop += active.bottom - node.clientHeight;
    function remember() {
      if (node?.clientHeight && sidebarTop) sidebarTop.current = node.scrollTop;
    }
    node.addEventListener("scroll", remember);
    return () => {
      remember();
      node.removeEventListener("scroll", remember);
    };
  }, [sidebarTop]);
  return (
    <nav ref={rail} aria-label="阅读导航" className="reading-nav">
      {children}
    </nav>
  );
}

"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { revoked } from "@/lib/desk-reads";
import { useFirstRead } from "./desk-navigation";
import { explain, type ReadError } from "@/lib/client";

export const WorkspaceContext = createContext<{
  demo: boolean;
  discovery?: boolean;
  firstUse?: boolean;
  deny: (fault: ReadError) => void;
}>({
  demo: false,
  deny: () => {},
});
export const useWorkspace = () => useContext(WorkspaceContext);

export function needsCheck(e: ReadError | null) {
  return (
    !!e &&
    (e.status === 0 ||
      e.status === 404 ||
      e.status >= 500 ||
      [
        "stale",
        "stale_version",
        "stale_preview",
        "project_list_stale",
        "project_source_unavailable",
        "review_closed",
        "pair_active",
        "pair_closed",
        "pair_locked",
        "reader_disabled",
        "archived",
        "empty_preferences",
        "already_syncing",
        "paused",
      ].includes(e.code))
  );
}

export function useRead<T>(key: string, load: (s: AbortSignal) => Promise<T>) {
  const { deny } = useWorkspace();
  const first = useFirstRead("page:" + key, load);
  const started = useRef(first && { key, ...first });
  const [result, set] = useState<
    | {
        key: string;
        data?: T;
        error?: ReadError;
      }
    | undefined
  >(first ? { key, ...first } : undefined);
  const [attempt, advance] = useState(0);
  const active = useRef<AbortController | null>(null);
  const get = useEffectEvent(load);
  useEffect(() => {
    const ctrl = new AbortController();
    active.current = ctrl;
    const signal = ctrl.signal;
    queueMicrotask(async () => {
      if (signal.aborted) return;
      try {
        const initial = started.current;
        started.current = undefined;
        if (initial?.key === key && !attempt) {
          if (initial.error && revoked(initial.error)) deny(initial.error);
          return;
        }
        const data = await get(signal);
        if (!signal.aborted) set({ key, data });
      } catch (err) {
        if (signal.aborted) return;
        const error = explain(err);
        if (revoked(error)) deny(error);
        else set({ key, error });
      }
    });
    return () => ctrl.abort();
  }, [key, attempt, deny]);
  const reload = useCallback(() => {
    active.current?.abort();
    set(undefined);
    advance((n) => n + 1);
  }, []);
  const install = useCallback(
    (data: T) => {
      active.current?.abort();
      set({ key, data });
    },
    [key],
  );
  // Independent rows can finish their work out of order. Merge against the most
  // recent response for this key, never a previous list captured by a callback.
  const update = useCallback(
    (merge: (data: T) => T) => {
      set((previous) =>
        previous?.key === key && previous.data !== undefined
          ? { key, data: merge(previous.data) }
          : previous,
      );
    },
    [key],
  );
  const current = result?.key === key ? result : undefined;
  return {
    data: current?.data,
    error: current?.error,
    loading: !current,
    reload,
    install,
    update,
  };
}

// An action is always initiated by a user gesture. If the result is ambiguous,
// leave this form locked until the caller checks its original resource.
export function useAction() {
  const { deny } = useWorkspace();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ReadError | null>(null);
  const lock = useRef(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const blocked = needsCheck(error);
  async function submit<T>(run: () => Promise<T>, done: (value: T) => void) {
    if (lock.current || blocked) return;
    lock.current = true;
    setBusy(true);
    setError(null);
    try {
      const value = await run();
      if (mounted.current) done(value);
    } catch (err) {
      const e = explain(err);
      if (revoked(e)) deny(e);
      else if (mounted.current) setError(e);
    } finally {
      lock.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  return {
    submit,
    busy,
    error,
    blocked,
    disabled: busy || blocked,
    clear: () => setError(null),
  };
}

export function usePolling<T>(
  id: string | null,
  load: (signal: AbortSignal) => Promise<T>,
  receive: (data: T) => boolean,
) {
  const { deny } = useWorkspace();
  const [fault, setFault] = useState<{
    id: string;
    error: ReadError;
    last: number;
    count: number;
  } | null>(null);
  const [retry, again] = useState(0);
  const get = useEffectEvent(load);
  const accept = useEffectEvent(receive);
  useEffect(() => {
    if (!id) return;
    const ctrl = new AbortController();
    const signal = ctrl.signal;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let count = 0,
      last = Date.now(),
      stopped = false,
      running = false;
    function schedule(delay: number) {
      clearTimeout(timer);
      if (!document.hidden && !signal.aborted && !stopped && !running)
        timer = setTimeout(tick, delay);
    }
    async function tick() {
      if (running || document.hidden || stopped || signal.aborted) return;
      running = true;
      try {
        const data = await get(signal);
        if (signal.aborted) return;
        count = 0;
        last = Date.now();
        setFault(null);
        stopped = !accept(data);
      } catch (err) {
        if (signal.aborted) return;
        const error = explain(err);
        if (revoked(error)) {
          stopped = true;
          deny(error);
          return;
        }
        count += 1;
        if (count >= 3 || error.status === 404 || error.code === "stale")
          stopped = true;
        setFault({ id: id!, error, last, count: stopped ? 3 : count });
      } finally {
        running = false;
        schedule(2000 * 2 ** count);
      }
    }
    function resume() {
      schedule(0);
    }
    schedule(retry ? 0 : 2000);
    window.addEventListener("online", resume);
    document.addEventListener("visibilitychange", resume);
    return () => {
      stopped = true;
      ctrl.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("online", resume);
    };
  }, [id, retry, deny]);
  return {
    fault: fault?.id === id ? fault : null,
    reconnect: () => {
      setFault(null);
      again((x) => x + 1);
    },
  };
}

// Optional leave guard for a non-modal panel. Closing it must not discard a
// draft in a different section of the same window.
export const PanelLeaveContext = createContext<string | null>(null);
export function useDirty(dirty: boolean) {
  const panel = useContext(PanelLeaveContext);
  // Keep navigation and reload in sync with the visible save status,
  // including async saves that commit outside the original click.
  useLayoutEffect(() => {
    if (!dirty) return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    function guard(event: Event) {
      event.preventDefault();
    }
    window.addEventListener("shizhi-leave", guard);
    if (panel) window.addEventListener(panel, guard);
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("shizhi-leave", guard);
      if (panel) window.removeEventListener(panel, guard);
      window.removeEventListener("beforeunload", warn);
    };
  }, [dirty, panel]);
  return () => !dirty || window.confirm("放弃本次尚未保存的内容？");
}

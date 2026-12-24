import { useCallback, useEffect, useRef, useState } from "react";
import { client, explain, ReadError } from "@/lib/client";
import { loadDesk, parseView, type Dashboard, type View } from "@/lib/today";

export function goToLogin(expired = false) {
  location.replace(expired ? "/login?expired" : "/login");
}

function locationView() {
  return parseView(location.hash.slice(1));
}

export function useDesk() {
  const [desk, setDesk] = useState<Dashboard | null>(null);
  const [failure, setFailure] = useState<ReadError | null>(null);
  const [busy, setBusy] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [view, setView] = useState<View | null>(null);
  const flight = useRef<AbortController | null>(null);
  const loggingOut = useRef(false);
  const peers = useRef<BroadcastChannel | null>(null);
  const openedHere = useRef(false);
  // A browser traversal finishes asynchronously. Keep the latest panel intent
  // until it lands, so a late hashchange cannot dismiss a new search or reader.
  const returning = useRef<{ next: View | null } | null>(null);
  const verified = useRef(false);
  const authLost = useCallback((reason?: ReadError) => {
    flight.current?.abort();
    flight.current = null;
    returning.current = null;
    setDesk(null);
    setView(null);
    setBusy(false);
    // An existing session can be denied by a policy. Redirecting in this case
    // would bounce a still-authenticated user between login and today.
    if (reason?.status === 403) {
      setFailure(reason);
      return;
    }
    setFailure(null);
    goToLogin(verified.current || !!locationView());
  }, []);
  const reload = useCallback(async () => {
    if (flight.current || loggingOut.current) return;
    const controller = new AbortController();
    flight.current = controller;
    setBusy(true);
    try {
      const fresh = await loadDesk(controller.signal);
      if (controller.signal.aborted) return;
      verified.current = true;
      setDesk(fresh);
      setFailure(null);
      if (!returning.current) setView((current) => current ?? locationView());
    } catch (error) {
      if (controller.signal.aborted) return;
      const reason = explain(error);
      if (reason.unauthorized) {
        authLost(reason);
        return;
      }
      setFailure(reason);
    } finally {
      if (flight.current === controller) {
        flight.current = null;
        if (!controller.signal.aborted) setBusy(false);
      }
    }
  }, [authLost]);

  const open = useCallback((next: View) => {
    setView(next);
    if (returning.current) {
      returning.current.next = next;
      return;
    }
    // Write our own links synchronously. Only browser navigation should
    // notify the hashchange listener. Never put a search or menu in the URL.
    if (
      next === "brief" ||
      next === "job" ||
      next.startsWith("entry:") ||
      next.startsWith("project:")
    ) {
      const hash = "#view=" + encodeURIComponent(next);
      if (!locationView()) {
        history.pushState(history.state, "", hash);
        openedHere.current = true;
      } else if (hash !== location.hash)
        history.replaceState(history.state, "", hash);
    }
  }, []);
  const close = useCallback(() => {
    setView(null);
    if (returning.current) {
      returning.current.next = null;
      return;
    }
    if (!locationView()) return;
    if (openedHere.current) {
      returning.current = { next: null };
      history.back();
    } else history.replaceState(history.state, "", "#today");
  }, []);

  useEffect(() => {
    let alive = true;
    function back() {
      const next = locationView();
      const pending = returning.current;
      returning.current = null;
      if (!next) {
        openedHere.current = false;
        if (pending?.next) return open(pending.next);
      }
      setView(next);
    }
    function refresh() {
      if (!document.hidden) void reload();
    }
    function restore(event: PageTransitionEvent) {
      if (event.persisted) void reload();
    }
    function conceal(event: PageTransitionEvent) {
      if (event.persisted) {
        returning.current = null;
        setDesk(null);
        setView(null);
      }
    }
    function onLogout(event: MessageEvent) {
      if (event.data === "signed-out" && !loggingOut.current) authLost();
    }
    const channel =
      typeof BroadcastChannel === "undefined"
        ? null
        : new BroadcastChannel("shizhi-session");
    peers.current = channel;
    channel?.addEventListener("message", onLogout);
    window.addEventListener("hashchange", back);
    window.addEventListener("pageshow", restore);
    window.addEventListener("pagehide", conceal);
    window.addEventListener("online", refresh);
    document.addEventListener("visibilitychange", refresh);
    queueMicrotask(() => {
      if (alive) {
        back();
        void reload();
      }
    });
    return () => {
      alive = false;
      channel?.close();
      peers.current = null;
      flight.current?.abort();
      flight.current = null;
      window.removeEventListener("hashchange", back);
      window.removeEventListener("pageshow", restore);
      window.removeEventListener("pagehide", conceal);
      window.removeEventListener("online", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [reload, authLost, open]);

  useEffect(() => {
    function command(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (!e.isComposing && !document.querySelector("dialog[open]"))
          open("find");
      }
    }
    window.addEventListener("keydown", command);
    return () => window.removeEventListener("keydown", command);
  }, [open]);

  async function logout() {
    if (loggingOut.current) return;
    loggingOut.current = true;
    setSigningOut(true);
    flight.current?.abort();
    flight.current = null;
    try {
      if ((await client.logout()).authenticated) throw new ReadError("stale");
    } catch (error) {
      const reason = explain(error);
      if (reason.status !== 401) {
        setFailure(reason);
        setBusy(false);
        setSigningOut(false);
        loggingOut.current = false;
        if (reason.status === 403) authLost(reason);
        else if (view) close();
        return;
      }
    }
    // Reuse the listener. A second channel in this tab would receive its own
    // logout as an expiry and start a competing navigation to the login page.
    peers.current?.postMessage("signed-out");
    setDesk(null);
    setView(null);
    goToLogin(false);
  }

  // A previously authorized job can outlast a page. Poll just that record, never create a new job.
  const job = desk?.job.data;
  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.state)) return;
    let errors = 0;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    const tick = async () => {
      if (controller.signal.aborted || document.hidden) return;
      try {
        const data = await client.job(job.id, controller.signal);
        if (data.id !== job.id) throw new ReadError("stale");
        if (!controller.signal.aborted) {
          setDesk((current) =>
            current?.job.data === job ? { ...current, job: { data } } : current,
          );
        }
      } catch (error) {
        if (controller.signal.aborted) return;
        const problem = explain(error);
        if (problem.unauthorized) return authLost(problem);
        if (++errors >= 3) {
          setDesk((current) =>
            current?.job.data === job
              ? { ...current, job: { error: problem } }
              : current,
          );
          return;
        }
        timer = setTimeout(tick, 2000 * 2 ** errors);
      }
    };
    timer = setTimeout(tick, 2000);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [job, authLost]);

  return {
    desk,
    view,
    open,
    close,
    logout,
    signingOut,
    busy,
    failure,
    reload,
    authLost,
  };
}

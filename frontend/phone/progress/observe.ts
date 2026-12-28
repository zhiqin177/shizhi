import { iso } from "@/lib/calendar";
import { ReaderFault } from "../transport";
import {
  projectsSchema,
  type ProjectsPage,
  type ReadProjects,
} from "./contract";

type Failure = "denied" | "rate" | "invalid" | "offline";
export type ProgressState =
  | { phase: "loading" }
  | { phase: "ready"; page: ProjectsPage; year: string }
  | { phase: "error"; reason: Failure };

// Recheck the projection while it is visible. A successful status check alone
// cannot tell us that one card was withdrawn on the desktop.
export function observeProgress(
  read: ReadProjects,
  publish: (value: ProgressState) => void,
) {
  let timer: ReturnType<typeof setTimeout>;
  let pending: AbortController | undefined;
  let stopped = false;

  function cancel() {
    clearTimeout(timer);
    pending?.abort();
    pending = undefined;
  }

  function fail(reason: Failure) {
    if (stopped) return;
    stopped = true;
    cancel();
    publish({ phase: "error", reason });
  }

  function hide() {
    if (stopped) return;
    cancel();
    publish({ phase: "loading" });
  }

  async function load() {
    if (stopped || pending || document.hidden) return;
    clearTimeout(timer);
    pending = new AbortController();
    const { signal } = pending;
    timer = setTimeout(() => fail("offline"), 10_000);
    try {
      const result = await read({ operation: "projects" }, signal);
      if (signal.aborted) return;
      if (document.hidden) return hide();
      const checked = projectsSchema.safeParse(result);
      if (!checked.success) return fail("invalid");
      clearTimeout(timer);
      pending = undefined;
      publish({
        phase: "ready",
        page: checked.data,
        year: iso(Date.now()).slice(0, 4),
      });
      timer = setTimeout(load, 18_000);
    } catch (error) {
      if (signal.aborted) return;
      const kind = error instanceof ReaderFault ? error.kind : "offline";
      fail(kind === "mismatch" || kind === "missing" ? "invalid" : kind);
    }
  }

  const visibility = () => (document.hidden ? hide() : void load());
  const restore = (event: PageTransitionEvent) => {
    if (event.persisted) void load();
  };
  const offline = () => fail("offline");
  document.addEventListener("visibilitychange", visibility);
  window.addEventListener("pagehide", hide);
  window.addEventListener("pageshow", restore);
  window.addEventListener("offline", offline);
  void load();
  return () => {
    stopped = true;
    cancel();
    document.removeEventListener("visibilitychange", visibility);
    window.removeEventListener("pagehide", hide);
    window.removeEventListener("pageshow", restore);
    window.removeEventListener("offline", offline);
  };
}

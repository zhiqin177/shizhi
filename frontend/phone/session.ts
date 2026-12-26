import type { Edition } from "@/lib/editions";
import { stored, StorageFailure, type DeviceKeys } from "./device";
import { transport, ReaderFault, type Offer } from "./transport";
import { pageFor, type Page } from "./route";
import {
  continuation,
  advances,
  type Feed,
  type FeedQuery,
  type Projects,
} from "./projection";

type Api = Omit<typeof transport, "projects" | "feed"> &
  Partial<Pick<typeof transport, "projects" | "feed">>;
const isStream = (p: Page) => p.view === "projects" || p.view === "feed";

type Screen =
  | "checking"
  | "idle"
  | "waiting"
  | "reading"
  | "expired"
  | "ended"
  | "unavailable"
  | "unverified"
  | "storage"
  | "missing";
type Problem = "offline" | "rate" | "invalid" | "logout";
export type Snapshot = {
  screen: Screen;
  busy: boolean;
  page: Page;
  data?: Edition;
  feed?: Feed[];
  projects?: Projects;
  loadingMore?: boolean;
  prompt?: { digits: string; expires_at: number };
  fault?: Problem;
  stopped?: boolean;
};
type Op = "start" | "verify" | "refresh" | "logout" | "more";
const initial = (page: Page): Snapshot => ({
  screen: "checking",
  busy: false,
  page,
});
export class Reader {
  private current: Snapshot;
  private listeners = new Set<() => void>();
  private keys?: DeviceKeys;
  private active?: AbortController;
  private task?: Op;
  private timer?: ReturnType<typeof setTimeout>;
  private failures = 0;
  private hidden = false;
  private invalidated = false;
  private intended: Page;
  private restoreDepth = 1;
  private checkPage = 0;

  // The published reader must always possess the current device, including
  // on bookmarked legacy edition links. Standalone edition clients keep the
  // earlier snapshot protocol. Entering a live projection is always one-way.
  static forDevice(page: Page) {
    return new Reader(page, transport, stored, true);
  }
  private onClose?: (id: string) => void;
  constructor(
    page: Page,
    private api: Api = transport,
    private storage = stored,
    private live = isStream(page),
  ) {
    this.current = initial(page);
    this.intended = page;
  }
  subscribe = (f: () => void) => {
    this.listeners.add(f);
    return () => {
      this.listeners.delete(f);
    };
  };
  snapshot = () => this.current;
  private set(value: Snapshot) {
    this.current = value;
    this.listeners.forEach((f) => f());
  }
  private patch(value: Partial<Snapshot>) {
    this.set({ ...this.current, ...value });
  }
  private cancel() {
    clearTimeout(this.timer);
    this.active?.abort();
    this.active = undefined;
    this.task = undefined;
  }
  private schedule() {
    clearTimeout(this.timer);
    if (
      !this.keys ||
      this.active ||
      this.hidden ||
      this.current.stopped ||
      this.invalidated
    )
      return;
    const interval = this.failures
      ? 2000 * 2 ** this.failures
      : this.current.screen === "waiting"
        ? 2000
        : 18000;
    this.timer = setTimeout(() => void this.run("verify"), interval);
  }
  private close(reason: Screen, announce: boolean) {
    const id = this.keys?.id;
    this.cancel();
    this.keys = undefined;
    this.invalidated = true;
    this.set({ ...initial(pageFor("")), screen: reason });
    if (id) {
      if (announce) this.onClose?.(id);
      void this.storage(id).catch(() => undefined);
    }
  }
  invalidate(id: string) {
    if (this.keys?.id === id) this.close("expired", false);
  }
  start(offer: Offer | null, closed?: (id: string) => void) {
    this.onClose = closed;
    return this.run("start", offer);
  }
  hide() {
    this.hidden = true;
    clearTimeout(this.timer);
    if (
      this.live &&
      (this.current.screen === "reading" ||
        this.task === "verify" ||
        this.task === "refresh")
    ) {
      this.cancel();
      this.restoreDepth = 1;
      if (this.current.screen !== "waiting") this.set(initial(this.intended));
    }
  }
  suspend() {
    this.hide();
    this.cancel();
    if (!this.invalidated) this.set(initial(this.intended));
  }
  resume() {
    this.hidden = false;
    if (this.invalidated || this.task === "start" || this.task === "logout")
      return;
    if (this.keys || this.current.screen === "checking") return this.refresh();
  }
  offline() {
    if (!this.keys || this.invalidated || this.task === "logout") return;
    this.cancel();
    if (this.live) {
      this.restoreDepth = 1;
      this.set({ ...initial(this.intended), fault: "offline", stopped: true });
    } else this.patch({ fault: "offline", busy: false, stopped: true });
  }
  navigate(page: Page) {
    if (
      page.view === "feed" &&
      this.current.page.view === "feed" &&
      this.current.feed &&
      !this.current.fault
    )
      return;
    if (isStream(page)) this.live = true;
    if (page.view === "projects" && this.current.feed)
      this.restoreDepth = this.current.feed.length;
    else if (page.view !== "feed" || this.current.page.view !== "projects")
      this.restoreDepth = 1;
    this.intended = page;
    if (
      !this.keys ||
      this.task === "logout" ||
      this.current.screen === "waiting"
    )
      return;
    if (
      this.current.screen === "reading" &&
      this.current.fault &&
      page.view === "connection"
    ) {
      this.patch({ page });
      return;
    }
    return this.refresh();
  }
  refresh = () => {
    if (this.invalidated || this.task === "logout" || this.task === "start")
      return;
    this.failures = 0;
    return this.run(this.keys ? "refresh" : "start");
  };
  more = () => {
    if (
      (this.active && this.task !== "verify") ||
      this.hidden ||
      this.invalidated ||
      !this.keys ||
      this.current.page.view !== "feed" ||
      !this.current.feed?.at(-1)?.next_page
    )
      return;
    return this.run("more");
  };
  logout = () => {
    if (
      this.invalidated ||
      !this.keys ||
      this.task === "logout" ||
      this.current.screen !== "reading"
    )
      return;
    return this.run("logout");
  };
  private async ensureCurrent(keys: DeviceKeys, signal: AbortSignal) {
    signal.throwIfAborted();
    const device = await this.storage();
    signal.throwIfAborted();
    if (device?.id !== keys.id) throw new ReaderFault("denied");
  }
  private async readStream(keys: DeviceKeys, signal: AbortSignal, op: Op) {
    const read = this.api.feed;
    if (!read) throw new ReaderFault("mismatch");
    const previous = this.current.feed;
    const get = async (q: FeedQuery = {}) => {
      signal.throwIfAborted();
      const result = await read(keys, signal, q);
      signal.throwIfAborted();
      if (!advances(q, result)) throw new ReaderFault("mismatch");
      return result;
    };
    const first = await get();
    // "paired" alone cannot prove that yesterday's approved summary is still
    // visible. Re-read the live window before following an older cursor.
    if (previous && (op === "more" || op === "verify")) {
      if (JSON.stringify(first) !== JSON.stringify(previous[0])) return [first];
      if (op === "more") {
        const q = continuation(previous[previous.length - 1]);
        if (q) return [...previous, await get(q)];
      } else if (previous.length > 1) {
        // Check one older window per round, keeping the cost per poll bounded.
        const n = 1 + (this.checkPage++ % (previous.length - 1));
        const q = continuation(previous[n - 1]);
        if (!q || JSON.stringify(await get(q)) !== JSON.stringify(previous[n]))
          return [first];
      }
      return previous;
    }
    // Only the number of windows survives a trip to projects. Request the
    // current projection again instead of restoring cached private rows.
    const depth = this.restoreDepth;
    this.restoreDepth = 1;
    const pages = [first];
    while (pages.length < depth) {
      const q = continuation(pages[pages.length - 1]);
      if (!q) break;
      pages.push(await get(q));
    }
    return pages;
  }
  private async run(op: Op, offer?: Offer | null) {
    this.cancel();
    const ctrl = new AbortController();
    const signal = ctrl.signal;
    this.active = ctrl;
    this.task = op;
    if (op === "more") this.patch({ busy: true, loadingMore: true });
    else if (op === "logout" || (this.live && op !== "verify")) {
      const switching =
        op === "refresh" &&
        this.current.screen === "reading" &&
        isStream(this.intended);
      this.set({
        ...initial(this.intended),
        ...(switching ? { screen: "reading" as const } : {}),
        busy: true,
      });
    } else if (op !== "verify") this.patch({ busy: true, stopped: false });
    try {
      if (op === "start") {
        if (offer) {
          // A POST to claim a QR can succeed even if its reply is lost. Never replay it.
          const { session, challenge } = await this.api.exchange(offer, signal);
          if (signal.aborted) return;
          const previous = await this.storage(session);
          if (signal.aborted) return;
          if (previous && previous.id !== session.id)
            this.onClose?.(previous.id);
          this.keys = session;
          this.set({
            screen: "waiting",
            prompt: challenge,
            busy: false,
            page: this.intended,
          });
          return;
        }
        const saved = await this.storage();
        if (signal.aborted) return;
        if (!saved) {
          this.set({ screen: "idle", busy: false, page: this.intended });
          return;
        }
        this.keys = saved;
        // Device lookup is complete. The first authorized read is cancellable
        // just like a refresh. The one-shot QR claim above is never replayed.
        this.task = "refresh";
      }
      const keys = this.keys;
      if (!keys) return;
      if (this.live && this.hidden && op !== "logout") {
        this.set(initial(this.intended));
        return;
      }
      if (this.live) await this.ensureCurrent(keys, signal);
      if (op === "logout") {
        await this.api.logout(keys, signal);
        if (!signal.aborted) this.close("ended", true);
        return;
      }
      const paired = await this.api.status(keys, signal);
      if (signal.aborted) return;
      if (!paired) {
        this.failures = 0;
        this.set({
          screen: "waiting",
          prompt: this.current.prompt,
          busy: false,
          page: this.intended,
        });
        return;
      }
      if (
        op === "verify" &&
        !this.live &&
        this.current.data &&
        !this.current.fault
      )
        return;
      if (this.current.screen === "waiting")
        this.set({ ...initial(this.intended), busy: true });
      const page = this.intended;
      const next: Snapshot = { screen: "reading", page, busy: false };
      if (page.view === "projects") {
        if (!this.api.projects) throw new ReaderFault("mismatch");
        next.projects = await this.api.projects(keys, signal);
      } else if (page.view === "feed") {
        next.feed = await this.readStream(keys, signal, op);
      } else if (page.view !== "connection") {
        next.data = await this.api.read(keys, signal, page.query);
      }
      if (signal.aborted) return;
      if (this.live) await this.ensureCurrent(keys, signal);
      if (signal.aborted || (this.live && this.hidden)) return;
      this.failures = 0;
      this.set(next);
    } catch (err) {
      if (signal.aborted) return;
      if (err instanceof StorageFailure) {
        this.close("storage", false);
        return;
      }
      const kind = err instanceof ReaderFault ? err.kind : "offline";
      if (kind === "denied") {
        this.close("expired", true);
        return;
      }
      if (offer) {
        this.close("unverified", false);
        return;
      }
      if (kind === "missing") {
        this.set({
          ...initial(this.intended),
          screen: "missing",
          stopped: true,
        });
        return;
      }
      const fault =
        op === "logout" ? "logout" : kind === "mismatch" ? "invalid" : kind;
      const stopped = ++this.failures >= 3 || fault !== "offline" || !this.keys;
      if (this.live) {
        this.restoreDepth = 1;
        this.set({ ...initial(this.intended), fault, stopped });
      } else this.patch({ fault, stopped, busy: false });
    } finally {
      if (!signal.aborted) {
        this.active = undefined;
        this.task = undefined;
        this.schedule();
      }
    }
  }
}

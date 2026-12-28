import type { Edition } from "@/lib/editions";
import { stored, StorageFailure, type DeviceKeys } from "./device";
import { transport, ReaderFault, type Offer } from "./transport";
import { pageFor, type Page } from "./route";
import {
  continuation,
  advances,
  type WindowPage,
  type FeedQuery,
  type Projects,
} from "./projection";

type Api = Omit<typeof transport, "projects" | "feed" | "news" | "negotiate"> &
  Partial<Pick<typeof transport, "projects" | "feed" | "news" | "negotiate">>;
const isStream = (p: Page) => p.view === "projects" || p.view === "feed";

type Screen =
  | "checking"
  | "changed"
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
  supportsFeed?: boolean;
  supportsNews?: boolean;
  supportsProjects?: boolean;
  legacyFallback?: boolean;
  feed?: WindowPage[];
  projects?: Projects;
  loadingMore?: boolean;
  rechecked?: boolean;
  prompt?: { digits: string; expires_at: number };
  fault?: Problem;
  stopped?: boolean;
};
type Projection = "news" | "feed" | "projects" | "read";
const VERIFY_MS = 18_000;
const MIN_VERIFY_MS = 4_500;
type Op = "start" | "verify" | "refresh" | "renew" | "logout" | "more";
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
  private readonly checkedPages = new Set<number>();
  private lastPoll = 0;
  private viewedWindow = -1;

  // A UI hint can only prioritize rechecking an already loaded window.
  // Never accept a cursor, grant or article content from the component.
  viewing(index: number) {
    this.viewedWindow = index;
  }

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
    if (!value.feed || value.feed.length < 2) this.checkedPages.clear();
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
  private schedule(paginating: boolean) {
    clearTimeout(this.timer);
    if (
      !this.keys ||
      this.active ||
      this.hidden ||
      this.current.stopped ||
      this.invalidated
    )
      return;
    // Spend one old read on the open article and at least one on rotation.
    // Six loaded windows can therefore be covered in four polls. Cap the
    // rate even for very long lists. Pagination must not reset the deadline.
    const windows = this.current.feed?.length ?? 1;
    const rounds = Math.max(1, windows - 2);
    const cadence = Math.max(MIN_VERIFY_MS, Math.floor(VERIFY_MS / rounds));
    const now = performance.now();
    if (!paginating) this.lastPoll = now;
    const interval = this.failures
      ? 2000 * 2 ** this.failures
      : this.current.screen === "waiting"
        ? 2000
        : Math.max(0, cadence - (now - this.lastPoll));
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
  // Lifecycle events must preserve the manual recheck prompt. An ordinary
  // offline stop may still reconnect when the device comes back online.
  private get needsManualRecheck() {
    return this.current.screen === "changed" && this.current.stopped === true;
  }
  hide() {
    this.hidden = true;
    clearTimeout(this.timer);
    if (this.needsManualRecheck) return;
    if (
      this.live &&
      (this.current.screen === "reading" ||
        this.task === "verify" ||
        this.task === "renew" ||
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
    if (!this.invalidated && !this.needsManualRecheck)
      this.set(initial(this.intended));
  }
  resume() {
    this.hidden = false;
    if (this.needsManualRecheck) return;
    if (this.invalidated || this.task === "start" || this.task === "logout")
      return;
    if (this.keys || this.current.screen === "checking") return this.refresh();
  }
  offline() {
    if (this.needsManualRecheck) return;
    if (!this.keys || this.invalidated || this.task === "logout") return;
    this.cancel();
    if (this.live) {
      this.restoreDepth = 1;
      this.set({ ...initial(this.intended), fault: "offline", stopped: true });
    } else this.patch({ fault: "offline", busy: false, stopped: true });
  }
  navigate(page: Page) {
    if (this.needsManualRecheck) return;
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
  private olderChecks(pages: WindowPage[], more: boolean) {
    const count = pages.length - 1;
    if (count < 1) return [];
    const selected = this.viewedWindow;
    const checks = selected > 0 && selected <= count ? [selected] : [];
    // Keep the open page first. Spend the remaining slot on an unchecked
    // page, then the least recently verified one, even after switching stories.
    const budget = Math.min(more ? 1 : 2, count);
    for (let n = 1; n <= count && checks.length < budget; n++) {
      if (n !== selected && !this.checkedPages.has(n)) checks.push(n);
    }
    for (const n of this.checkedPages) {
      if (checks.length === budget) break;
      if (n !== selected && n <= count) checks.push(n);
    }
    return checks;
  }
  private async readStream(
    keys: DeviceKeys,
    signal: AbortSignal,
    op: Op,
    withOriginals: boolean,
  ) {
    const read = withOriginals ? this.api.news : this.api.feed;
    if (!read) throw new ReaderFault("mismatch");
    const previous = this.current.feed;
    const get = async (q: FeedQuery = {}) => {
      signal.throwIfAborted();
      if (q.offset !== undefined || q.news_offset !== undefined)
        await this.ensureCurrent(keys, signal);
      const result = await read(keys, signal, q);
      signal.throwIfAborted();
      if (
        result.schema_version !==
          (withOriginals ? "phone.news.v1" : "phone.feed.v1") ||
        !advances(q, result)
      )
        throw new ReaderFault("mismatch");
      return result;
    };
    const first = await get();
    // "paired" alone cannot prove that yesterday's approved summary is still
    // visible. Re-read the live window before following an older cursor.
    if (previous && (op === "more" || op === "verify")) {
      if (JSON.stringify(first) !== JSON.stringify(previous[0])) return [first];
      for (const n of this.olderChecks(previous, op === "more")) {
        const q = continuation(previous[n - 1]);
        if (!q || JSON.stringify(await get(q)) !== JSON.stringify(previous[n]))
          return [first];
        // Only a completed check moves an index to the back of the queue.
        this.checkedPages.delete(n);
        this.checkedPages.add(n);
      }
      if (op === "more") {
        const q = continuation(previous[previous.length - 1]);
        if (q) return [...previous, await get(q)];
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
  private async run(
    op: Op,
    offer?: Offer | null,
    renewing?: Projection,
  ): Promise<void> {
    let reading: Projection | undefined;
    this.cancel();
    const ctrl = new AbortController();
    const signal = ctrl.signal;
    this.active = ctrl;
    this.task = op;
    if (op === "renew") {
      this.restoreDepth = 1;
      this.set({ ...initial(this.intended), screen: "changed", busy: true });
    } else if (op === "more") this.patch({ busy: true, loadingMore: true });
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
      const { paired, capabilities = [] } =
        this.live && this.api.negotiate
          ? await this.api.negotiate(keys, signal)
          : {
              paired: await this.api.status(keys, signal),
              capabilities: [] as string[],
            };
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
      // Old servers interpret an unknown operation as a denied device. Never
      // probe with "feed" or "projects". Re-negotiate on every refresh and
      // never infer project permission from the legacy edition's actions.
      const supportsNews = capabilities.includes("phone.news.v1");
      const supportsFeed =
        supportsNews || capabilities.includes("phone.feed.v1");
      const supportsProjects = capabilities.includes("phone.projects.v1");
      // An authenticated downgrade revokes what is already on screen. Do
      // not wait for the replacement view, which may be delayed or offline.
      if (
        (this.current.supportsNews && !supportsNews) ||
        (this.current.supportsFeed && !supportsFeed) ||
        (this.current.supportsProjects && !supportsProjects)
      ) {
        this.restoreDepth = 1;
        this.set({ ...initial(this.intended), busy: true });
      }
      // Another tab may have replaced this phone during the status request.
      if (this.live) await this.ensureCurrent(keys, signal);
      const legacyFallback =
        (this.intended.view === "feed" && !supportsFeed) ||
        (this.intended.view === "projects" && !supportsProjects);
      const page = legacyFallback ? pageFor("#home") : this.intended;
      reading =
        page.view === "projects"
          ? "projects"
          : page.view === "feed"
            ? supportsNews
              ? "news"
              : "feed"
            : page.view === "connection" || (!supportsFeed && !supportsProjects)
              ? undefined
              : "read";
      if (op === "renew" && (!reading || renewing !== reading)) {
        // Do not follow a changed projection into a fallback or a new grant.
        this.set({
          ...initial(this.intended),
          screen: "changed",
          stopped: true,
        });
        return;
      }
      const next: Snapshot = {
        screen: "reading",
        page,
        busy: false,
        supportsFeed,
        supportsNews,
        supportsProjects,
        legacyFallback,
      };
      if (page.view === "projects") {
        if (!this.api.projects) throw new ReaderFault("mismatch");
        next.projects = await this.api.projects(keys, signal);
      } else if (page.view === "feed") {
        next.feed = await this.readStream(keys, signal, op, supportsNews);
      } else if (page.view !== "connection") {
        next.data = await this.api.read(keys, signal, page.query);
      }
      if (signal.aborted) return;
      if (this.live) await this.ensureCurrent(keys, signal);
      if (signal.aborted || (this.live && this.hidden)) return;
      this.failures = 0;
      if (op === "renew") next.rechecked = true;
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
      if (
        err instanceof ReaderFault &&
        err.kind === "mismatch" &&
        err.detail === "projection_changed" &&
        reading &&
        this.live &&
        this.keys
      ) {
        // Starting the replacement operation cancels this one synchronously
        // and removes every old page before the next status can be requested.
        if (op !== "renew") return this.run("renew", undefined, reading);
        this.set({
          ...initial(this.intended),
          screen: "changed",
          stopped: true,
        });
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
      const stopped =
        op === "renew" ||
        ++this.failures >= 3 ||
        fault !== "offline" ||
        !this.keys;
      if (this.live) {
        this.restoreDepth = 1;
        this.set({ ...initial(this.intended), fault, stopped });
      } else this.patch({ fault, stopped, busy: false });
    } finally {
      if (!signal.aborted) {
        this.active = undefined;
        this.task = undefined;
        this.schedule(op === "more");
      }
    }
  }
}

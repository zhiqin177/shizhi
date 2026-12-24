import type { Edition } from "@/lib/editions";
import { stored, StorageFailure, type DeviceKeys } from "./device";
import { transport, ReaderFault, type Offer } from "./transport";
import { pageFor, type Page } from "./route";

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
  prompt?: { digits: string; expires_at: number };
  fault?: Problem;
  stopped?: boolean;
};
type Op = "start" | "verify" | "refresh" | "logout";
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
  private onClose?: (id: string) => void;
  constructor(
    page: Page,
    private api = transport,
    private storage = stored,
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
    this.patch({ fault: "offline", busy: false, stopped: true });
  }
  navigate(page: Page) {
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
  private async run(op: Op, offer?: Offer | null) {
    this.cancel();
    const ctrl = new AbortController();
    const signal = ctrl.signal;
    this.active = ctrl;
    this.task = op;
    if (op === "logout") this.set({ ...initial(this.intended), busy: true });
    else if (op !== "verify") this.patch({ busy: true, stopped: false });
    try {
      if (op === "start") {
        if (offer) {
          // A POST to claim a QR can succeed even if its reply is lost. Never replay it.
          const { session, challenge } = await this.api.exchange(offer, signal);
          if (signal.aborted) return;
          await this.storage(session);
          if (signal.aborted) return;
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
      }
      const keys = this.keys;
      if (!keys) return;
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
      if (op === "verify" && this.current.data && !this.current.fault) return;
      if (this.current.screen === "waiting")
        this.set({ ...initial(this.intended), busy: true });
      const page = this.intended;
      const data = await this.api.read(keys, signal, page.query);
      if (signal.aborted) return;
      this.failures = 0;
      this.set({ screen: "reading", page, data, busy: false });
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
      this.patch({ fault, stopped, busy: false });
    } finally {
      if (!signal.aborted) {
        this.active = undefined;
        this.task = undefined;
        this.schedule();
      }
    }
  }
}

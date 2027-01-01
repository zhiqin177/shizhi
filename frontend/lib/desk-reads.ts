import { client, explain, type ReadError } from "./client";

export function revoked(e: ReadError) {
  return (
    e.status === 401 ||
    (e.status === 403 && !["demo_only", "metered_disabled", "restricted_mode", "probe_confirmation"].includes(e.code))
  );
}

type Result<T> =
  { data: T; error?: never } | { error: ReadError; data?: never };
export type Load<T> = (signal: AbortSignal) => Promise<T>;

// The router can retry a suspended render. Share only that click's initial
// GETs, and release them on commit, cancellation, or leaving the document.
export class Visit {
  private denial?: Promise<Result<never>>;
  private controller = new AbortController();
  private reads = new Map<string, Promise<Result<unknown>>>();

  constructor(readonly to: string) {}

  // A detail may have many related rows. Wait for its own record, leaving
  // optional history and related items on their independent loading paths.
  includes(key: string) {
    return (
      !this.to.startsWith("/library/") ||
      key === "workspace" ||
      key === "page:" + this.to.slice("/library/".length)
    );
  }

  prepare() {
    void this.read("workspace", client.workspace);
  }

  read<T>(key: string, load: Load<T>): Promise<Result<T>> {
    if (this.denial) return this.denial;
    const existing = this.reads.get(key);
    if (existing) return existing as Promise<Result<T>>;
    const loading = Promise.resolve()
      .then(() => {
        this.controller.signal.throwIfAborted();
        return load(this.controller.signal);
      })
      .then(
        (data) => ({ data }),
        (reason) => {
          const error = explain(reason);
          if (this.active && revoked(error))
            this.denial = Promise.resolve({ error });
          return { error };
        },
      );
    this.reads.set(key, loading);
    return loading;
  }

  get active() {
    return !this.controller.signal.aborted;
  }

  stop() {
    this.controller.abort();
    this.reads.clear();
    this.denial = undefined;
  }
}

// Lifetime is the mounted layout, not the JavaScript module. The router also
// changes the destination on Back/Forward, without a sidebar click.
export class DeskReads {
  private visits = new Map<string, Visit>();

  constructor(
    private current: string,
    private revision = 0,
  ) {}

  forPage(destination: string, revision: number) {
    if (
      (destination === this.current && revision === this.revision) ||
      !/^\/(?:[a-z]+(?:\?|$)|briefs\/(?:\d{1,15}|history)(?:\?|$)|library\/[a-f0-9]{32}$)/.test(
        destination,
      )
    )
      return null;
    const existing = this.visits.get(destination);
    if (existing) return existing;
    const next = new Visit(destination);
    this.visits.set(destination, next);
    return next;
  }

  commit(destination: string, revision: number) {
    this.revision = revision;
    this.current = destination;
    this.discard();
  }

  discard() {
    this.visits.forEach((visit) => visit.stop());
    this.visits.clear();
  }
}

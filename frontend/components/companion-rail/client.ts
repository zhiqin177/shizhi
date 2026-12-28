import { call, ReadError } from "@/lib/client";
import {
  citeSchema,
  currentSchema,
  exactRange,
  lookupSchema,
  pinSchema,
  referenceSchema,
  topicsSchema,
  validQuestion,
  type Cite,
  type CompanionLocation,
  type Current,
  type Target,
  type Topic,
  type Turn,
} from "./contracts";

const sessions = "desk/reading/space/sessions";
const library = "desk/library/ask";
function check(ok: unknown): asserts ok {
  if (!ok) throw new ReadError("stale", 409);
}
function pageOffset(n: number) {
  check(Number.isSafeInteger(n) && n >= 0 && n <= 1_000_000);
  return n;
}
function verifyPage(value: Current, offset = 0) {
  const d = value.dialogue;
  if (d) {
    const last = d.turn_count - offset;
    check(
      d.turns.length === Math.min(20, Math.max(0, last)) &&
        d.more === last > 20,
    );
    check(!d.turns.length || d.turns.at(-1)?.number === last);
  } else check(!offset);
  return value;
}

export async function readCurrent(signal: AbortSignal, offset = 0) {
  const query = offset ? "?offset=" + pageOffset(offset) + "&limit=20" : "";
  return verifyPage(
    await call(sessions + "/current" + query, currentSchema, signal),
    offset,
  );
}

export async function readTopics(signal: AbortSignal, offset = 0) {
  const value = await call(
    sessions + "/topics?offset=" + pageOffset(offset) + "&limit=12",
    topicsSchema,
    signal,
  );
  check(!value.more || value.items.length === 12);
  return value;
}
export async function openTopic(
  signal: AbortSignal,
  version: number,
  item: Topic,
) {
  check(item.available);
  const value = verifyPage(
    await call(sessions + "/open", currentSchema, signal, "POST", {
      confirm: true,
      version,
      dialogue_id: item.id,
      dialogue_version: item.version,
    }),
  );
  check(
    value.version === version + 1 &&
      value.dialogue?.id === item.id &&
      value.dialogue.version === item.version,
  );
  return value;
}

export type Submission =
  | { mode: "text"; question: string }
  | { mode: "transcript"; question: string; confirmedText: string };

export async function sendQuestion(
  signal: AbortSignal,
  version: number,
  target: Exclude<Target, { kind: "library" }>,
  data: Submission,
) {
  const { mode, question } = data;
  if (
    (mode !== "text" && mode !== "transcript") ||
    !validQuestion(question) ||
    (mode === "transcript" && data.confirmedText !== question)
  )
    throw new ReadError("invalid_input", 422);
  if (target.kind === "pin") check(pinSchema.safeParse(target.pin).success);
  const scope = target.kind === "pin" ? target.pin.scope : target.scope;
  const address =
    target.kind === "pin"
      ? { pin_id: target.pin.id, pin_version: target.pin.version }
      : { dialogue_id: target.id, dialogue_version: target.version };
  const current = verifyPage(
    await call(sessions + "/input", currentSchema, signal, "POST", {
      version,
      request_id: crypto.randomUUID().replaceAll("-", ""),
      confirm: true,
      ...address,
      scope,
      question,
      mode,
      transcript_confirmed: mode === "transcript",
    }),
  );
  const d = current.dialogue;
  check(current.version === version + 1 && d && !d.has_draft);
  if (target.kind === "pin")
    check(
      d.pin.id === target.pin.id &&
        d.pin.version === target.pin.version &&
        d.turn_count === 1,
    );
  else
    check(
      d.id === target.id &&
        d.pin.id === target.pinId &&
        d.version > target.version &&
        d.turn_count === target.count + 1,
    );
  const last = d.turns.at(-1);
  check(last?.question === question && last.scope === scope);
  return current;
}

export async function olderTurns(
  signal: AbortSignal,
  current: Current,
  offset: number,
) {
  const earlier = await readCurrent(signal, offset);
  const a = earlier.dialogue,
    b = current.dialogue;
  check(
    a &&
      b &&
      earlier.version === current.version &&
      a.id === b.id &&
      a.version === b.version &&
      a.turn_count === b.turn_count &&
      a.pin.id === b.pin.id &&
      a.pin.version === b.pin.version &&
      a.pin.kind === b.pin.kind &&
      a.pin.current_version === b.pin.current_version &&
      a.pin.reference.id === b.pin.reference.id &&
      a.pin.reference.edition_id === b.pin.reference.edition_id &&
      a.pin.reference.version === b.pin.reference.version &&
      a.pin.reference.start === b.pin.reference.start &&
      a.pin.reference.end === b.pin.reference.end &&
      a.pin.span.quote === b.pin.span.quote &&
      earlier.title === current.title,
  );
  return a;
}

export async function resolveTurn(
  signal: AbortSignal,
  current: Current,
  turn: Turn,
): Promise<CompanionLocation> {
  const d = current.dialogue;
  check(d && turn.citation);
  // Page from the newest message, just as the backend does. Do not trust a
  // cached text match, including when another paragraph has the same wording.
  const fresh = await olderTurns(
    signal,
    current,
    Math.floor((d.turn_count - turn.number) / 20) * 20,
  );
  const verified = fresh.turns.find(
    (t) => t.id === turn.id && t.number === turn.number,
  );
  const span = verified?.citation,
    ref = fresh.pin.reference;
  check(
    span &&
      span.start === turn.citation.start &&
      span.end === turn.citation.end &&
      span.quote === turn.citation.quote &&
      span.utf16_start === turn.citation.utf16_start &&
      span.utf16_end === turn.citation.utf16_end &&
      verified.question === turn.question &&
      verified.status === turn.status,
  );
  return {
    entryId: ref.id,
    editionId: ref.edition_id,
    version: fresh.pin.current_version,
    title: current.title,
    origin: fresh.pin.kind,
    start: span.start,
    end: span.end,
    utf16Start: span.utf16_start,
    utf16End: span.utf16_end,
    quote: span.quote,
  };
}

/** Separate, explicit local lookup. It never pretends to be an article dialogue. */
export async function lookup(signal: AbortSignal, question: string) {
  if (!validQuestion(question)) throw new ReadError("invalid_input", 422);
  const q = question.trim();
  const value = await call(library, lookupSchema, signal, "POST", { q });
  check(value.queries[0] === q);
  return value;
}
export async function resolveLookup(
  signal: AbortSignal,
  item: Cite,
): Promise<CompanionLocation> {
  const citation = citeSchema.safeParse(item);
  check(citation.success);
  const value = await call(
    library + "/reference",
    referenceSchema,
    signal,
    "POST",
    citation.data,
  );
  const location: CompanionLocation = {
    entryId: item.id,
    editionId: item.edition_id,
    version: item.version,
    title: item.title,
    origin: "original",
    start: item.start,
    end: item.end,
    quote: item.quote,
  };
  const range = exactRange(value.body, location);
  check(
    range &&
      item.id === value.id &&
      item.edition_id === value.edition_id &&
      item.version === value.version &&
      item.title === value.title &&
      item.start === value.start &&
      item.end === value.end &&
      item.quote === value.quote,
  );
  return { ...location, utf16Start: range.start, utf16End: range.end };
}

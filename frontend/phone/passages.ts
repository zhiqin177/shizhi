export type Paragraph = { start: number; end: number; body: string };
export type Citation = { start: number; end: number; quote: string };

// Offsets are UTF-16 indices into the unmodified, single approved story.
// Never join adjacent stories or normalize line endings before locating a quote.
export function paragraphs(text: string): Paragraph[] {
  const parts: Paragraph[] = [];
  for (const match of text.matchAll(/[^\r\n\u2028\u2029]+/gu)) {
    const body = match[0];
    if (body.trim())
      parts.push({ start: match.index, end: match.index + body.length, body });
  }
  return parts;
}
export function paragraphTitle(part: Paragraph, index: number) {
  const chars = Array.from(part.body.trim());
  return (
    "第 " +
    (index + 1) +
    " 段 · " +
    chars.slice(0, 20).join("") +
    (chars.length > 20 ? "…" : "")
  );
}
export function paragraphOf(parts: Paragraph[], citation: Citation) {
  const { start, end, quote } = citation;
  if (
    !Number.isSafeInteger(start) ||
    !Number.isSafeInteger(end) ||
    start < 0 ||
    end <= start ||
    end - start !== quote.length ||
    !quote.trim() ||
    /\p{Surrogate}/u.test(quote)
  )
    return -1;
  return parts.findIndex(
    (part) =>
      part.start <= start &&
      end <= part.end &&
      part.body.slice(start - part.start, end - part.start) === quote,
  );
}

// Unlike a personal note, this is just another view of the live document.
// Derive every range from the original code units, including repeated text.
const segmenter =
  typeof Intl.Segmenter === "function"
    ? new Intl.Segmenter("zh", { granularity: "sentence" })
    : undefined;

export function sentences(part: Paragraph) {
  const rows = segmenter?.segment(part.body) ?? [
    { segment: part.body, index: 0 },
  ];
  const result: Citation[] = [];
  for (const { segment, index } of rows) {
    const quote = segment.trim();
    if (!quote) continue;
    const start = part.start + index + segment.indexOf(quote);
    result.push({ start, end: start + quote.length, quote });
  }
  return result;
}

// Cards contain a plain-text window into a document. The server may already
// have folded newlines or cut the window in the middle of a link. Never use
// these labels as saved content, search input, or source offsets.
const TITLE = 48;
const EXCERPT = 128;

function withoutDestinations(text: string) {
  // Keep the text inside a Markdown link, including links whose destination
  // ends in a balanced pair of parentheses. Never turn a partial URL into a link.
  const link = /!?\[([^[\]\n]*)\]\(/g;
  let output = "";
  let start = 0;
  for (let match; (match = link.exec(text));) {
    output += text.slice(start, match.index) + match[1];
    let i = link.lastIndex;
    let depth = 1;
    for (; i < text.length && depth && !/[\n|]/.test(text[i]); i++) {
      if (text[i] === "(") depth++;
      else if (text[i] === ")") depth--;
    }
    if (depth) {
      const gap = text.slice(link.lastIndex, i).search(/[\s，。；、！？【】]/);
      if (gap >= 0) i = link.lastIndex + gap;
    }
    start = link.lastIndex = i;
  }
  return (output + text.slice(start))
    .replace(/!?\[([^[\]\n]*)\]\[[^[\]\n]*\]/g, "$1")
    .replace(/^…[a-z0-9._~-]*[/?=&%][^\s|，。；]*/i, "…")
    .replace(/<?(?:https?:\/\/|www\.)[^\s<>|，。；、！？（）【】]*>?/gi, "链接")
    .replace(/(?:https?:\/?|www)…$/i, "链接")
    .replace(/!?\[([^[\]\n]*)…$/, "$1…");
}

function words(text: string) {
  return text
    .trim()
    .replace(/^>+\s*/, "")
    .replace(
      /^(?:#{1,6}\s+|#{2,6}(?=[^\s#])|[-+*]\s+(?:\[[ xX]\]\s+)?(?=\D))/,
      "",
    )
    .replace(/\s+#{1,6}$/, "")
    .replace(/(?<!\w)__([^_]+)__(?!\w)/g, "$1")
    .replace(/(?<!\d)\*{2,3}|\*{2,3}(?!\d)/g, "")
    .replace(/~~([^~]+)~~/g, "（已划去：$1）")
    .replace(/(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])/g, "$1")
    .replace(/(?<!\w)_([^_\s][^_]*?)_(?!\w)/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

function lines(value: string) {
  const text = withoutDestinations(value.slice(0, 4096))
    .replace(/^\s*```[\w+-]*/gm, "")
    .replace(/`+/g, "")
    .trim();
  const rows: string[] = [];
  for (const line of text.split(/\n+|[ \t](?=#{1,6}\s)/)) {
    const cells = line.split("|");
    const separator = cells.some((c) => /^:?-{2,}:?$/.test(c.trim()));
    const table =
      separator ||
      /^\s*\||\|\s*$/.test(line) ||
      (cells.length >= 3 && /\s\||\|\s/.test(line));
    if (!table) {
      const part = words(line);
      if (part && !/^[-=_*]{3,}$/.test(part)) rows.push(part);
      continue;
    }
    // Retain the order of cells without guessing column names for a clipped
    // row. Two adjacent delimiters often mark the end of a flattened row.
    const group: string[] = [];
    function endRow() {
      if (group.length) rows.push(group.join(" · "));
      group.length = 0;
    }
    if (cells[0].trim() && separator) {
      const before = words(cells.shift()!);
      if (before) rows.push(before);
    }
    for (const cell of cells) {
      const part = words(cell);
      if (!part || /^:?-+:?$/.test(part)) endRow();
      else group.push(part);
    }
    endRow();
  }
  return rows;
}

function shorten(value: string, limit: number, term: string) {
  const chars = Array.from(value);
  if (chars.length <= limit) return value;
  const needle = term.trim().toLowerCase();
  const found = needle ? value.toLowerCase().indexOf(needle) : -1;
  const hit = found > 0 ? Array.from(value.slice(0, found)).length : 0;
  const size = found >= 0 ? Array.from(needle).length : 0;
  const width = Math.min(chars.length, Math.max(limit - 2, size));
  const padding = Math.floor((width - size) / 2);
  const start = Math.min(Math.max(0, hit - padding), chars.length - width);
  const end = start + width;
  return (
    (start ? "…" : "") +
    chars.slice(start, end).join("") +
    (end < chars.length ? "…" : "")
  );
}

// Leave the stored question, source and search offsets intact. A short
// courtesy phrase adds no subject. Never remove a matched search term.
export function questionHeading(title: string, term = "") {
  const text = title.trim();
  // Older imports could keep just the punctuation or 一下 after 请问.
  // Do not change the source label used for editions or matching offsets.
  const heading = text
    .replace(/^(?:[，,]|(?:一下|好的)[，,：:])\s*/u, "")
    .replace(
      /^(?:(?:你好|您好)[，, ]+)?(?:(?:我想(?:再|先)?(?:请教|咨询|问)(?:你|您)?|请问)(?:一下|下|(?=[，,：: ]))|能否请教一下|麻烦你解释一下|请你帮我解释一下)[，,：: ]*/u,
      "",
    );
  const query = term.trim().toLowerCase();
  if (
    query &&
    text.toLowerCase().includes(query) &&
    !heading.toLowerCase().includes(query)
  )
    return text;
  return /[\p{L}\p{N}]/u.test(heading) ? heading : text;
}

export function readableTitle(title: string, excerpt = "", term = "") {
  const rows = lines(title);
  const needle = term.trim().toLowerCase();
  // For a table-only question, a generic header can hide the only hit.
  const match =
    needle && /^\s*\|/.test(title)
      ? rows.find((row) => row.toLowerCase().includes(needle))
      : undefined;
  const heading = match || rows[0];
  const lead =
    !heading || heading === "链接" || heading === "…"
      ? lines(excerpt)[0] || heading || "未命名资料"
      : heading;
  return shorten(lead, TITLE, term);
}

export function excerptText(excerpt: string) {
  return lines(excerpt).join("；");
}

export function readableExcerpt(excerpt: string, term = "") {
  return shorten(excerptText(excerpt), EXCERPT, term);
}

// Older automatic labels can consist entirely of the first Markdown marker.
// Keep the stored array untouched for editing and exact filter values.
export function readingTags(tags: readonly string[]) {
  return tags.filter(
    (tag) => !/^(?:#{1,6}|\*{2,3}|_{2,3}|---+|\|[:|-]*\|)$/.test(tag.trim()),
  );
}

// A report is untrusted text, never HTML. Parse the document line by line so
// storage, citation offsets and the original spelling remain untouched.
type Alignment = "left" | "center" | "right";
export type ReportBlock =
  | { kind: "paragraph" | "quote" | "code"; text: string }
  | { kind: "heading"; text: string; depth: number }
  | { kind: "rule" }
  | { kind: "list"; start?: number; items: string[] }
  | { kind: "table"; heads: string[]; align: Alignment[]; rows: string[][] };

function columns(line: string) {
  const row = line.trim();
  const values: string[] = [];
  let start = row.startsWith("|") ? 1 : 0;
  let code = false;
  for (let i = start; i < row.length; i++) {
    if (row[i] === "\\") i++;
    else if (row[i] === "`") code = !code;
    else if (row[i] === "|" && !code) {
      values.push(row.slice(start, i).trim());
      start = i + 1;
    }
  }
  if (start < row.length) values.push(row.slice(start).trim());
  return values;
}

function tableHeader(line: string, next?: string) {
  if (!line.includes("|") || !next?.includes("|") || !/^[\s|:-]+$/.test(next))
    return;
  const separators = columns(next);
  if (!separators.length || !separators.every((s) => /^:?-+:?$/.test(s)))
    return;
  const heads = columns(line);
  if (heads.length !== separators.length) return;
  const align = separators.map((s): Alignment =>
    !s.endsWith(":") ? "left" : s.startsWith(":") ? "center" : "right",
  );
  return { heads, align };
}

const listItem = /^\s*(?:[-+*]|(\d{1,9})[.)])\s+(.+)$/;
const heading = /^ {0,3}(#{1,6})[ \t]+(.+)$/;
const quote = /^ {0,3}>[ \t]?/;
const fence = /^ {0,3}(`{3,}|~{3,})/;
const rule = /^ {0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/;

export function reportBlocks(text: string): ReportBlock[] {
  const lines = text.split(/\r\n?|\n/);
  const blocks: ReportBlock[] = [];
  let paragraph: string[] = [];
  const flush = () => {
    if (paragraph.length)
      blocks.push({ kind: "paragraph", text: paragraph.join("\n") });
    paragraph = [];
  };
  for (let i = 0; i < lines.length;) {
    const line = lines[i++];
    const title = heading.exec(line);
    const marker = fence.exec(line)?.[1];
    const list = listItem.exec(line);
    const table = tableHeader(line, lines[i]);
    if (
      line.trim() &&
      !marker &&
      !title &&
      !table &&
      !list &&
      !quote.test(line) &&
      !rule.test(line)
    ) {
      paragraph.push(line);
      continue;
    }
    flush();
    if (marker) {
      const start = i;
      while (i < lines.length) {
        const end = lines[i].trim();
        if (end.startsWith(marker) && /^(`+|~+)$/.test(end)) break;
        i++;
      }
      blocks.push({ kind: "code", text: lines.slice(start, i).join("\n") });
      i++;
    } else if (title) {
      blocks.push({
        kind: "heading",
        depth: title[1].length,
        text: title[2].trimEnd().replace(/\s#+$/, "").trimEnd(),
      });
    } else if (table) {
      i++;
      const rows: string[][] = [];
      while (
        i < lines.length &&
        lines[i].includes("|") &&
        !tableHeader(lines[i], lines[i + 1])
      ) {
        const row = columns(lines[i]);
        if (row.length !== table.heads.length) break;
        rows.push(row);
        i++;
      }
      blocks.push({ kind: "table", ...table, rows });
    } else if (list) {
      const start = list[1] ? Number(list[1]) : undefined;
      const items = [list[2]];
      while (i < lines.length) {
        const next = listItem.exec(lines[i]);
        if (!next || !!next[1] !== !!list[1]) break;
        items.push(next[2]);
        i++;
      }
      blocks.push({ kind: "list", start, items });
    } else if (quote.test(line)) {
      const parts = [line.replace(quote, "")];
      while (i < lines.length && quote.test(lines[i]))
        parts.push(lines[i++].replace(quote, ""));
      blocks.push({ kind: "quote", text: parts.join("\n") });
    } else if (rule.test(line)) blocks.push({ kind: "rule" });
  }
  flush();
  return blocks;
}

// A URL may contain balanced parentheses. Consume the destination once,
// including an optional quoted title. Never activate an incomplete prefix.
export function* inlineTokens(value: string) {
  const syntax =
    /\\[\\|`*_[\]~<>]|`(?<code>[^`\n]+)`|(?<image>!?)\[(?<label>[^[\]\n]*)\]\(|<[^<>\n]+>|\*\*(?<strong>[^*\n]+)\*\*|__(?<bold>[^_\n]+)__|~~(?<removed>[^~\n]+)~~|\*(?!\s)(?<emphasis>[^*\n]*?\S)\*|(?<!\w)_(?!\s)(?<italic>[^_\n]*?\S)_(?!\w)|https?:\/\/[^\s<>"'`，。；、！？（）【】「」]+/gi;
  for (let token = syntax.exec(value); token; token = syntax.exec(value)) {
    const groups = token.groups!;
    let url: string | undefined;
    if (groups.label !== undefined) {
      const start = syntax.lastIndex;
      let depth = 0;
      while (syntax.lastIndex < value.length) {
        const current = value[syntax.lastIndex];
        if (/\s/.test(current)) break;
        if (current === "(") depth++;
        if (current === ")") {
          if (depth === 0) break;
          depth--;
        }
        syntax.lastIndex++;
      }
      const end = syntax.lastIndex;
      const closing = /(?:[ \t]+"[^"\n]*")?\)/y;
      closing.lastIndex = end;
      if (depth === 0 && closing.test(value)) {
        url = value.slice(start, end);
        syntax.lastIndex = closing.lastIndex;
      } else {
        // A clipped link must not swallow the next sentence in Chinese.
        const stop = value.slice(start, end).search(/[，。；、！？【】]/);
        if (stop !== -1) syntax.lastIndex = start + stop;
      }
    }
    yield {
      raw: value.slice(token.index, syntax.lastIndex),
      index: token.index,
      groups,
      url,
    };
  }
}

export const hasMarkup = (text: string) =>
  /^(?: {0,3}(?:#{1,6}[ \t]|>|[-*+][ \t]|\d{1,9}[.)][ \t]|---|\*\*\*|___|~~~)|[ \t]*(?:\|[ \t]*)?:?-+:?[ \t]*\|)|[`*]|\]\(|__|~~|https?:\/\/|(?:^|\s)_\S/im.test(
    text,
  );

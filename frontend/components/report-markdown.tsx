import {
  createElement,
  Fragment,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { hasMarkup, inlineTokens, reportBlocks } from "@/lib/report-markdown";
import { excerptText, readableTitle } from "@/lib/readable";
import { matchText } from "@/lib/interaction";
import { sourceUrl } from "@/lib/editions";
import { Matched, Original } from "./matched";

function destination(raw: string) {
  if (!/^https:\/\//i.test(raw) || /[\s<>\p{Cf}…]|\.{3}$/u.test(raw)) return;
  const href = sourceUrl(raw);
  if (!href) return;
  const host = new URL(href).hostname;
  if (
    !host.includes(".") ||
    host.startsWith("[") ||
    /^\d+(\.\d+){3}$/.test(host)
  )
    return;
  return href;
}

function format(text: string, term: string) {
  if (!hasMarkup(text)) return null;
  let matched = false;
  function highlight(value: string) {
    if (!term || matched) return value;
    const hit = matchText(value, term);
    if (!hit) return value;
    matched = true;
    return (
      <>
        {hit.start}
        <mark tabIndex={-1}>{hit.hit}</mark>
        {hit.end}
      </>
    );
  }

  function link(raw: string, label: ReactNode) {
    const href = destination(raw);
    return href ? (
      <a
        href={href}
        target="_blank"
        rel="noreferrer noopener"
        referrerPolicy="no-referrer"
        title={href}
      >
        {label}
      </a>
    ) : (
      label
    );
  }

  function inline(value: string, depth = 0): ReactNode {
    if (depth === 3) return highlight(value);
    const nodes: ReactNode[] = [];
    let cursor = 0;
    for (const token of inlineTokens(value)) {
      const { raw, groups, url } = token;
      const { code, image, label, strong, bold, removed, emphasis, italic } =
        groups;
      if (token.index > cursor)
        nodes.push(
          <Fragment key={cursor}>
            {highlight(value.slice(cursor, token.index))}
          </Fragment>,
        );
      let node;
      if (code !== undefined) node = <code>{highlight(code)}</code>;
      else if (label !== undefined && url === undefined) {
        node = /\]\(<?https?:/i.test(raw)
          ? highlight((label || "参考资料") + "（链接未收全）")
          : highlight(raw);
      } else if (image) node = <span>{highlight(label || "图片")}</span>;
      else if (label !== undefined && url !== undefined) {
        const target =
          url.startsWith("<") && url.endsWith(">") ? url.slice(1, -1) : url;
        node = link(target, highlight(label.trim() || target));
      } else if (strong || bold)
        node = <strong>{inline(strong || bold, depth + 1)}</strong>;
      else if (removed) node = <del>{inline(removed, depth + 1)}</del>;
      else if (emphasis || italic)
        node = <em>{inline(emphasis || italic, depth + 1)}</em>;
      else if (raw.startsWith("\\")) node = highlight(raw.slice(1));
      else if (/^<https?:\/\//i.test(raw))
        node = link(raw.slice(1, -1), highlight(raw.slice(1, -1)));
      else if (raw.startsWith("<")) node = highlight(raw);
      else {
        // Keep incomplete destinations in excerpts inert. A punctuation mark
        // following a bare URL belongs to the sentence, not to the URL.
        let end = raw.length;
        while (end && /[.,;:!?]/.test(raw[end - 1])) end--;
        const target = raw.slice(0, end);
        if (raw.endsWith("...")) node = highlight(raw);
        else
          node = (
            <>
              {link(target, highlight(target))}
              {raw.slice(end)}
            </>
          );
      }
      nodes.push(<Fragment key={token.index}>{node}</Fragment>);
      cursor = token.index + raw.length;
    }
    if (!cursor) return highlight(value);
    if (cursor < value.length)
      nodes.push(
        <Fragment key={cursor}>{highlight(value.slice(cursor))}</Fragment>,
      );
    return nodes;
  }

  const body = reportBlocks(text).map((block, i) => {
    switch (block.kind) {
      case "heading":
        return createElement(
          "h" + Math.min(6, 2 + block.depth),
          { key: i, className: "report-title" },
          inline(block.text),
        );
      case "paragraph":
        return <p key={i}>{inline(block.text)}</p>;
      case "code":
        return (
          <pre key={i}>
            <code>{highlight(block.text)}</code>
          </pre>
        );
      case "rule":
        return <hr key={i} />;
      case "quote":
        return <blockquote key={i}>{inline(block.text)}</blockquote>;
      case "list": {
        const items = block.items.map((item, j) => (
          <li key={j}>{inline(item)}</li>
        ));
        return block.start === undefined ? (
          <ul key={i}>{items}</ul>
        ) : (
          <ol key={i} start={block.start}>
            {items}
          </ol>
        );
      }
      case "table":
        return (
          <div
            key={i}
            role="region"
            aria-label="报告表格"
            tabIndex={0}
            className="report-table"
          >
            <table>
              <thead>
                <tr>
                  {block.heads.map((head, j) => (
                    <th key={j} scope="col" data-align={block.align[j]}>
                      {inline(head)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {block.rows.map((row, j) => (
                  <tr key={j}>
                    {row.map((cell, k) => (
                      <td key={k} data-align={block.align[k]}>
                        {inline(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
    }
  });
  return { body, matched };
}

// A question can be the only text retained for an entry. The server may have
// shortened it before storage, so never promise the whole original conversation.
export function CollectedTitle({
  title,
  question,
  term = "",
}: {
  title: string;
  question: boolean;
  term?: string;
}) {
  const [mode, setMode] = useState<"closed" | "reading" | "source">("closed");
  if (!title || readableTitle(title, "", term) === title) return null;
  const expanded = mode !== "closed";
  const label = question ? "问题" : "标题";
  const plain = excerptText(title);
  const clipped =
    expanded &&
    Array.from(inlineTokens(title)).some(
      ({ groups, raw, url }) =>
        groups.label !== undefined &&
        /\]\(<?https?:/i.test(raw) &&
        (!url || url.includes("…") || url.endsWith("...")),
    );
  return (
    <div className="collected-title">
      <button
        type="button"
        className="text-link"
        aria-expanded={expanded}
        onClick={() => setMode(expanded ? "closed" : "reading")}
      >
        {expanded ? "收起" : "展开"}
        {label}
      </button>
      {expanded && (
        <>
          {plain !== title && (
            <button
              type="button"
              className="text-link"
              onClick={() => setMode(mode === "source" ? "reading" : "source")}
            >
              {mode === "source" ? "返回排版" : "查看原始" + label}
            </button>
          )}
          <p>
            <Matched value={mode === "source" ? title : plain} term={term} />
          </p>
          {clipped && <small>链接未收全，无法打开。</small>}
        </>
      )}
    </div>
  );
}

export function ReportMarkdown({
  text,
  term = "",
}: {
  text: string;
  term?: string;
}) {
  const [source, showSource] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const view = useMemo(() => format(text, term.trim()), [text, term]);
  if (!view) return <Original value={text} term={term} />;
  const hit = matchText(text, term);
  function locate() {
    const mark = root.current?.querySelector("mark");
    mark?.focus({ preventScroll: true });
    mark?.scrollIntoView({ block: "center" });
  }
  return (
    <div className="report-reader" ref={root}>
      <div className="report-tools">
        <button
          type="button"
          className="text-link"
          onClick={() => showSource(!source)}
        >
          {source ? "返回排版" : "查看原始文本"}
        </button>
        {!source && hit && (hit.start.length > 210 || !view.matched) && (
          <button
            type="button"
            className="text-link locate-hit"
            onClick={() => {
              if (view.matched) locate();
              else {
                showSource(true);
                requestAnimationFrame(locate);
              }
            }}
          >
            定位正文中的「{hit.hit}」
          </button>
        )}
      </div>
      {source ? (
        <Original value={text} term={term} />
      ) : (
        <div className="original report-markdown">{view.body}</div>
      )}
    </div>
  );
}

// Read the actual rendered headings, including formatted links and search marks.
// No text is turned into an id, selector, URL fragment or HTML.
export function sections(body: HTMLElement, source?: HTMLElement | null) {
  const headings = Array.from(
    body.querySelectorAll<HTMLElement>(
      ".report-markdown > .report-title, [data-chapter]",
    ),
  )
    .map((node) => ({
      node,
      title: node.dataset.chapterLabel || node.textContent.trim(),
      nested: node.matches("h5,h6"),
    }))
    .filter((s) => s.title);
  if (!headings.length)
    headings.push({ node: body, title: "正文", nested: false });
  if (source)
    headings.push({
      node: source,
      title:
        source.querySelector<HTMLElement>("[data-source-title]")?.dataset
          .sourceTitle || "原文与出处",
      nested: false,
    });
  return headings;
}

// In a record detail the source can sit alongside the article. It remains a
// jump destination but isn't an ordered heading above every paragraph.
export function chapterAt(
  items: ReturnType<typeof sections>,
  edge: number,
  sideSource: boolean,
) {
  let left = 0;
  let right = items.length - Number(sideSource);
  while (left < right) {
    const mid = (left + right) >> 1;
    if (items[mid].node.getBoundingClientRect().top <= edge) left = mid + 1;
    else right = mid;
  }
  return Math.max(0, left - 1);
}

export function jump(node: HTMLElement, bar: HTMLElement) {
  const pane = bar.closest<HTMLElement>(".modal-body");
  const top = node.getBoundingClientRect().top;
  const edge =
    (pane?.getBoundingClientRect().top ?? 0) +
    (parseFloat(getComputedStyle(bar).top) || 0);
  const offset = top - edge - bar.offsetHeight - 14;
  if (pane) pane.scrollTop += offset;
  else window.scrollBy(0, offset);
  node.tabIndex = -1;
  node.focus({ preventScroll: true });
}

// Native scroll anchoring differs between WebKit and Chrome. Keep a local
// block, not a percentage of the entire article, when earlier text reflows.
export function readingPoint(body: HTMLElement, bar: HTMLElement) {
  const edge = bar.getBoundingClientRect().bottom + 6;
  if (body.getBoundingClientRect().top >= edge) return;
  const blocks = body.querySelectorAll<HTMLElement>(
    ".report-markdown > *, .original:not(.report-markdown), [data-chapter]",
  );
  let left = 0;
  let right = blocks.length;
  while (left < right) {
    const mid = (left + right) >> 1;
    if (blocks[mid].getBoundingClientRect().bottom <= edge) left = mid + 1;
    else right = mid;
  }
  const node = blocks[left] ?? body;
  const before = node.getBoundingClientRect();
  const fraction = Math.min(
    1,
    Math.max(0, (edge - before.top) / (before.height || 1)),
  );
  return () => {
    if (!node.isConnected) return;
    const after = node.getBoundingClientRect();
    const shift =
      after.top - before.top + fraction * (after.height - before.height);
    const pane = bar.closest<HTMLElement>(".modal-body");
    if (pane) pane.scrollTop += shift;
    else if (shift) window.scrollBy(0, shift);
  };
}

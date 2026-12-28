import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from "react";
import { AppearanceDialog, paperAttributes } from "./appearance";
import { useArticleAppearance } from "./article-appearance";
import { chapterAt, jump, readingPoint, sections } from "./position";
import css from "./reader.module.css";
import icon from "./glyphs.module.css";

export type Turn = { title: string; open: () => void };
export type Sequence = {
  back: () => void;
  previous?: Turn;
  next?: Turn;
};

function Pair({ sequence }: { sequence: Sequence }) {
  return (
    <nav aria-label="连续阅读" className={css.pair}>
      {[sequence.previous, sequence.next].map((item, index) => (
        <button type="button" key={index} onClick={item?.open ?? sequence.back}>
          <span>
            {!index && <i className={icon.readLeft} aria-hidden />}
            {index
              ? item
                ? "下一篇"
                : "读完了"
              : item
                ? "上一篇"
                : "已是首篇"}
            {!!index && <i className={icon.readRight1} aria-hidden />}
          </span>
          <strong>{item?.title ?? "返回列表"}</strong>
        </button>
      ))}
    </nav>
  );
}

function Contents({
  body,
  source,
  bar,
}: {
  body: RefObject<HTMLDivElement | null>;
  source: RefObject<HTMLElement | null>;
  bar: RefObject<HTMLElement | null>;
}) {
  const [list, setList] = useState<ReturnType<typeof sections>>([]);
  const [active, setActive] = useState(0);
  const [shown, show] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const nav = useRef<HTMLElement>(null);

  useEffect(() => {
    const root = body.current!;
    const header = bar.current!;
    const scroller = root.closest(".modal-body") ?? window;
    let frame = 0;
    let items: ReturnType<typeof sections> = [];
    const sourceNode = source.current;
    const sideSource =
      !!sourceNode && !root.parentElement?.contains(sourceNode);
    function schedule() {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const edge = header.getBoundingClientRect().bottom + 24;
        const atEnd =
          scroller instanceof Element &&
          scroller.scrollTop > 0 &&
          scroller.scrollTop + scroller.clientHeight >=
            scroller.scrollHeight - 2;
        const onSource =
          sideSource &&
          sourceNode === document.activeElement &&
          sourceNode.getBoundingClientRect().bottom > edge;
        setActive(
          atEnd || onSource
            ? items.length - 1
            : chapterAt(items, edge, sideSource),
        );
      });
    }
    function refresh() {
      items = sections(root, source.current);
      setList(items);
      schedule();
    }
    refresh();
    // A switch to raw Markdown removes the headings. Re-index only this
    // article, and never treat code fences or hidden markup as sections.
    const observer = new MutationObserver(refresh);
    observer.observe(root, {
      childList: true,
      subtree: true,
      characterData: true,
    });
    scroller.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      scroller.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, [bar, body, source]);

  // Scroll only the index itself. scrollIntoView would also move the story.
  useLayoutEffect(() => {
    const current = nav.current?.querySelector<HTMLElement>("[aria-current]");
    const clip = shown ? current?.parentElement : nav.current;
    if (!current || !clip || !clip.clientHeight) return;
    const a = current.getBoundingClientRect();
    const b = clip.getBoundingClientRect();
    if (a.top < b.top) clip.scrollTop += a.top - b.top;
    else if (a.bottom > b.bottom) clip.scrollTop += a.bottom - b.bottom;
  }, [active, list, shown]);

  return (
    <nav
      ref={nav}
      aria-label="文章目录"
      className={css.contents}
      data-open={shown}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) show(false);
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape" && shown) {
          e.preventDefault();
          e.stopPropagation();
          show(false);
          toggle.current?.focus({ preventScroll: true });
        }
      }}
    >
      <strong>文章目录</strong>
      <button
        type="button"
        ref={toggle}
        aria-expanded={shown}
        className={css.compact}
        onClick={(event) => {
          // WebKit doesn't automatically focus a tapped button. Keep Escape
          // inside the open index instead of cancelling the article dialog.
          event.currentTarget.focus({ preventScroll: true });
          show(!shown);
        }}
      >
        文章目录
      </button>
      <div>
        {list.map(({ node, title, nested }, i) => (
          <button
            key={i}
            type="button"
            data-nested={nested}
            title={title}
            aria-current={i === active ? "location" : undefined}
            onMouseDown={(event) => {
              if (shown) event.preventDefault();
            }}
            onClick={() => {
              show(false);
              if (!node.isConnected || !bar.current) return;
              jump(node, bar.current);
              setActive(i);
            }}
          >
            {title}
          </button>
        ))}
      </div>
    </nav>
  );
}

export function ArticleReader({
  heading,
  children,
  sources,
  sourceRef,
  sequence,
  back,
  footer,
  inline = false,
  actions,
  full = false,
  night = false,
  label,
}: {
  heading?: ReactNode;
  children: ReactNode;
  sources?: ReactNode;
  sourceRef?: RefObject<HTMLElement | null>;
  sequence?: Sequence;
  back?: () => void;
  footer?: ReactNode;
  inline?: boolean;
  actions?: ReactNode;
  full?: boolean;
  night?: boolean;
  label?: string;
}) {
  const [settings, open] = useState(false);
  const body = useRef<HTMLDivElement>(null);
  const localSource = useRef<HTMLElement>(null);
  const bar = useRef<HTMLElement>(null);
  const restore = useRef<(() => void) | undefined>(undefined);
  const leave = back ?? sequence?.back;
  const beforeApply = useCallback(() => {
    restore.current = readingPoint(body.current!, bar.current!);
  }, []);
  const { value, saved, change, service } = useArticleAppearance(
    full,
    night,
    beforeApply,
  );
  useLayoutEffect(() => {
    restore.current?.();
    restore.current = undefined;
  }, [value]);

  const settingsButton = (
    <button type="button" aria-haspopup="dialog" onClick={() => open(true)}>
      <i className={icon.readSliders} aria-hidden />
      阅读设置
    </button>
  );
  const returnButton = leave && (
    <button type="button" className={css.back} onClick={leave}>
      <i className={icon.readBack} aria-hidden />
      返回列表
    </button>
  );
  return (
    <>
      <div
        className={css.reader}
        data-inline={inline}
        data-full={full || undefined}
        {...paperAttributes(value)}
      >
        <aside className={css.rail}>
          {returnButton}
          <Contents bar={bar} body={body} source={sourceRef ?? localSource} />
          {settingsButton}
        </aside>
        <article className={css.column}>
          <header ref={bar} className={css.bar}>
            {returnButton}
            <span>{label}</span>
            {settingsButton}
            {actions}
          </header>
          <div className={css.story}>
            {heading}
            <div ref={body} className={css.copy}>
              {children}
            </div>
            {sources && (
              <section ref={localSource} className={css.sources}>
                {sources}
              </section>
            )}
            <div className={css.end}>
              <button
                type="button"
                onClick={() => {
                  const header = bar.current!;
                  const pane = header.closest<HTMLElement>(".modal-body");
                  if (pane) pane.scrollTop = 0;
                  else window.scrollTo(0, 0);
                  header
                    .querySelector<HTMLButtonElement>("button:last-child")
                    ?.focus({ preventScroll: true });
                }}
              >
                <i className={icon.readUp} aria-hidden />
                返回开头
              </button>
            </div>
            {sequence && <Pair sequence={sequence} />}
          </div>
        </article>
        {settings && (
          <AppearanceDialog
            value={value}
            change={change}
            saved={saved}
            service={service}
            close={() => open(false)}
          />
        )}
      </div>
      {/* The catalogue link belongs directly to the scrolling preview.
        The existing navigation restores that parent and the link's focus. */}
      {footer}
    </>
  );
}

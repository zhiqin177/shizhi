import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Edition } from "@/lib/editions";
import { CaretLeft, CaretRight, CaretUp } from "./icons";

const titles = ["安排", "研究", "资讯"] as const;

export function ReadingTools({
  data,
  large,
  toggle,
  jump,
}: {
  jump: (index: number) => void;
  data: Edition;
  large: boolean;
  toggle: () => void;
}) {
  const counts = [data.actions.length, data.total, data.news_total];
  const nav = useRef<HTMLElement>(null);
  const [current, highlight] = useState(0);
  useEffect(() => {
    const bar = nav.current;
    if (!bar) return;
    const blocks = Array.from(
      bar.parentElement!.querySelectorAll<HTMLElement>(":scope > section"),
    );
    let frame = 0;
    function update() {
      if (!bar) return;
      const edge = bar.getBoundingClientRect().bottom + 32;
      const item = blocks.findLastIndex(
        (block) => block.getBoundingClientRect().top <= edge,
      );
      const end =
        window.scrollY + window.innerHeight >=
        document.documentElement.scrollHeight - 3;
      highlight(
        end && window.scrollY > 80 ? blocks.length - 1 : Math.max(0, item),
      );
    }
    function schedule() {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(update);
    }
    schedule();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, [large, data]);
  const anchor = useRef<{ row: HTMLElement; top: number } | null>(null);
  function changeSize() {
    const bar = nav.current;
    // Keep the paragraph currently being read in view after all preceding
    // lines reflow. Do nothing when the page is still at the cover.
    if (bar && window.scrollY > 0) {
      const edge = bar.getBoundingClientRect().bottom;
      const blocks = bar.parentElement?.querySelectorAll<HTMLElement>(
        ":scope > section > h2, article, .edition-empty, .edition-caveat",
      );
      const row =
        blocks &&
        Array.from(blocks).find((node) => {
          const box = node.getBoundingClientRect();
          return box.bottom > edge + 10 && box.top < window.innerHeight;
        });
      if (row) anchor.current = { row, top: row.getBoundingClientRect().top };
    }
    toggle();
  }
  useLayoutEffect(() => {
    const point = anchor.current;
    anchor.current = null;
    if (point?.row.isConnected)
      window.scrollBy(0, point.row.getBoundingClientRect().top - point.top);
  }, [large]);
  return (
    <nav ref={nav} className="reading-tools" aria-label="阅读工具">
      {titles.map((title, i) => (
        <button
          type="button"
          key={title}
          aria-current={current === i ? "location" : undefined}
          onClick={() => {
            jump(i);
            highlight(i);
          }}
        >
          {title}
          <small>{counts[i]}</small>
        </button>
      ))}
      <button
        type="button"
        className="type-size"
        aria-label="大字阅读"
        title="大字阅读"
        aria-pressed={large}
        onClick={changeSize}
      >
        <span aria-hidden>A</span>
        <span aria-hidden>A</span>
      </button>
      <button
        type="button"
        title="回到顶部"
        aria-label="回到顶部"
        className="to-top"
        onClick={() => {
          window.scrollTo(0, 0);
          document
            .querySelector<HTMLElement>(".edition-tabs a[aria-current]")
            ?.focus({ preventScroll: true });
        }}
      >
        <CaretUp size={17} aria-hidden />
      </button>
    </nav>
  );
}

export function ExcerptSteps({
  position,
  count,
  move,
}: {
  position: number;
  count: number;
  move: (next: number) => void;
}) {
  if (count < 2) return null;
  return (
    <div className="excerpt-steps">
      <button
        type="button"
        disabled={position < 1}
        onClick={() => move(position - 1)}
        aria-label="上一条摘录"
      >
        <CaretLeft size={16} aria-hidden />
        上一条
      </button>
      <span role="status">
        {position + 1} / {count}
      </span>
      <button
        type="button"
        disabled={position + 1 >= count}
        onClick={() => move(position + 1)}
        aria-label="下一条摘录"
      >
        下一条
        <CaretRight size={16} aria-hidden />
      </button>
    </div>
  );
}

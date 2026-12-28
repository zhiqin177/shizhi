import { useState, type ReactNode } from "react";
import Link from "next/link";
import { ArrowLeft, BookmarkSimple, MagnifyingGlass, X } from "./icons";
export function SavedLink() {
  return (
    <Link href="/bookmarks?manage=1" prefetch={false} className="outline-action">
      <BookmarkSimple size={17} aria-hidden />
      我的收藏
    </Link>
  );
}
export function FindJournal({
  hint,
  initial = "",
  submit,
  children,
  active,
  reset,
}: {
  hint: string;
  initial?: string;
  submit: (q: string) => void;
  children?: ReactNode;
  active: boolean;
  reset: () => void;
}) {
  const [term, set] = useState(initial);
  return (
    <form
      className="journal-search"
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        submit(term.trim());
      }}
    >
      <label className="journal-box">
        <MagnifyingGlass size={18} aria-hidden />
        <input
          type="search"
          autoComplete="off"
          aria-label={hint}
          placeholder={hint}
          maxLength={140}
          value={term}
          onChange={(e) => set(e.target.value)}
        />
      </label>
      {children}
      <button type="submit" className="work-button">
        查找
      </button>
      {active && (
        <button
          className="text-link"
          type="button"
          onClick={() => {
            set("");
            reset();
          }}
        >
          <X size={14} aria-hidden />
          清除筛选
        </button>
      )}
    </form>
  );
}
export function focusHere(event: React.MouseEvent<HTMLElement>) {
  event.currentTarget.focus({ preventScroll: true });
}

function goTo(element?: HTMLElement | null) {
  if (!element) return;
  element.focus({ preventScroll: true });
  element.scrollIntoView({ block: "start" });
}
export function revealSelection(event: React.MouseEvent<HTMLButtonElement>) {
  const grid = event.currentTarget.closest(".journal-grid");
  if (!grid) return;
  requestAnimationFrame(() => {
    const target = grid.querySelector<HTMLElement>(".selection-detail");
    if (window.matchMedia("(max-width: 830px)").matches) goTo(target);
    else if (target && target.getBoundingClientRect().top < 78)
      target.scrollIntoView({ block: "start" });
  });
}
export function SelectionDetail({ children }: { children: ReactNode }) {
  return (
    <div className="selection-detail" tabIndex={-1}>
      <button
        type="button"
        className="text-link return-list"
        onClick={(e) =>
          goTo(
            e.currentTarget
              .closest(".journal-grid")
              ?.querySelector<HTMLElement>(
                ".journal-options [aria-pressed=true]",
              ),
          )
        }
      >
        <ArrowLeft size={16} aria-hidden />
        返回列表
      </button>
      {children}
    </div>
  );
}

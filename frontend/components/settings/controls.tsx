"use client";

import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ReadState } from "../work";
import { type ReadError } from "@/lib/client";
import art from "./art.module.css";
import s from "./settings.module.css";

export type SymbolName =
  | "archive"
  | "sliders"
  | "user"
  | "layers"
  | "spark"
  | "shield"
  | "phone"
  | "brand"
  | "book"
  | "search"
  | "right"
  | "down"
  | "plus"
  | "minus"
  | "lock"
  | "laptop"
  | "voice"
  | "link"
  | "folder"
  | "today"
  | "alert"
  | "x"
  | "history-on"
  | "reminders-on"
  | "research-on"
  | "ai-on"
  | "projects-off";
export function Icon({ name }: { name: SymbolName }) {
  return <i aria-hidden="true" className={art.icon} data-symbol={name} />;
}

export function Row({
  icon,
  title,
  detail,
  children,
  onClick,
}: {
  icon?: SymbolName;
  title: ReactNode;
  detail?: ReactNode;
  children: ReactNode;
  onClick?: () => void;
}) {
  return (
    <div
      className={s.row}
      data-openable={!!onClick || undefined}
      onClick={
        onClick
          ? (event) => {
              if (
                !(event.target as Element).closest(
                  "button,a,summary,input,select,textarea,[role=dialog]",
                )
              )
                onClick();
            }
          : undefined
      }
    >
      {icon && (
        <div className={s.tile}>
          <Icon name={icon} />
        </div>
      )}
      <div className={s.copy}>
        <strong>{title}</strong>
        {detail && <div className={s.detail}>{detail}</div>}
      </div>
      <div className={s.actions}>{children}</div>
    </div>
  );
}

export function Toggle({
  label,
  on,
  disabled,
  change,
  icon,
}: {
  label: string;
  on: boolean;
  disabled?: boolean;
  change: () => void;
  icon?: "history-on" | "reminders-on" | "research-on" | "ai-on";
}) {
  return (
    <button
      type="button"
      className={s.toggle}
      aria-label={label}
      role="switch"
      aria-checked={on}
      disabled={disabled}
      onClick={change}
    >
      <Icon name={on ? (icon ?? "history-on") : "projects-off"} />
    </button>
  );
}

export function Pending({
  error,
  retry,
}: {
  error?: ReadError;
  retry: () => void;
}) {
  return (
    <div className={s.pending}>
      <ReadState error={error} reload={retry} />
    </div>
  );
}

export function Group({
  id,
  title,
  tools,
  note,
  children,
}: {
  id: string;
  title: string;
  tools?: ReactNode;
  note?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section
      className={s.group}
      id={"settings-" + id}
      data-panel={id}
      aria-labelledby={"setting-title-" + id}
    >
      <header className={s.heading}>
        <h2 id={"setting-title-" + id}>{title}</h2>
        <div className={s.actions}>{tools}</div>
      </header>
      <div className={s.card}>{children}</div>
      {note}
    </section>
  );
}

type Close = () => void;
export type Option<T extends string | number> = {
  key: T;
  label: string;
  detail?: string;
  disabled?: boolean;
  swatch?: string;
};

// The browser's top layer escapes scroll clipping, including inside a native dialog.
// Only the menu moves. The trigger and every other setting retain their layout.
export function Pop({
  label,
  value,
  disabled,
  align = "right",
  tone = "soft",
  wide = false,
  preferAbove = false,
  children,
  expanded,
  onExpanded,
  closeOnLeave = true,
}: {
  label: string;
  value: ReactNode;
  disabled?: boolean;
  align?: "left" | "right";
  tone?: "soft" | "quiet" | "text" | "find" | "small" | "plus";
  wide?: boolean;
  preferAbove?: boolean;
  children: (close: Close) => ReactNode;
  expanded?: boolean;
  onExpanded?: (open: boolean) => void;
  closeOnLeave?: boolean;
}) {
  const id = useId();
  const b = useRef<HTMLButtonElement>(null);
  const [local, set] = useState(false);
  const open = expanded ?? local;
  function show(next: boolean) {
    if (expanded === undefined) set(next);
    onExpanded?.(next);
  }
  function close() {
    show(false);
  }
  return (
    <>
      <button
        ref={b}
        type="button"
        aria-label={label}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        className={s.trigger}
        data-tone={tone}
        disabled={disabled}
        onClick={() => show(!open)}
      >
        {value}
        {tone !== "plus" && <Icon name="down" />}
      </button>
      {open && (
        <Floating
          id={id}
          label={label}
          align={align}
          wide={wide}
          preferAbove={preferAbove}
          origin={() => b.current}
          close={close}
          closeOnLeave={closeOnLeave}
        >
          {children(close)}
        </Floating>
      )}
    </>
  );
}

function Floating({
  origin,
  close,
  align,
  id,
  label,
  wide,
  preferAbove,
  children,
  closeOnLeave,
}: {
  origin: () => HTMLElement | null;
  close: Close;
  align: "left" | "right";
  id: string;
  label: string;
  wide: boolean;
  preferAbove: boolean;
  children: ReactNode;
  closeOnLeave: boolean;
}) {
  const el = useRef<HTMLDivElement>(null);
  const dismiss = useRef(close);
  useLayoutEffect(() => {
    dismiss.current = close;
  }, [close]);
  useLayoutEffect(() => {
    const panel = el.current,
      opener = origin();
    if (!panel || !opener) return;
    const native = typeof panel.showPopover === "function";
    if (native) panel.showPopover();
    function place() {
      if (!panel || !opener) return;
      const rect = opener.getBoundingClientRect();
      const above = rect.top - 16,
        below = window.innerHeight - rect.bottom - 16;
      const room = Math.max(above, below);
      const needed = Math.min(panel.scrollHeight + 2, 475);
      const belowFirst = preferAbove
        ? above < needed && below > above
        : below >= needed || below >= above;
      const top = belowFirst ? rect.bottom + 6 : rect.top - 6;
      panel.style.maxHeight =
        Math.min(520, Math.max(100, room), window.innerHeight - 20) + "px";
      const left =
        align === "left" ? rect.left : rect.right - panel.offsetWidth;
      panel.style.left =
        Math.round(
          Math.max(
            10,
            Math.min(left, window.innerWidth - panel.offsetWidth - 10),
          ),
        ) + "px";
      panel.style.top =
        Math.round(
          Math.max(
            10,
            Math.min(
              window.innerHeight - panel.offsetHeight - 10,
              belowFirst ? top : top - panel.offsetHeight,
            ),
          ),
        ) + "px";
    }
    function clickAway(event: Event) {
      const t = event.target;
      if (
        !(t instanceof Node) ||
        panel?.contains(t) ||
        opener?.contains(t) ||
        (document.querySelector("dialog[open]")?.contains(t) &&
          !panel?.closest("dialog"))
      )
        return;
      if (closeOnLeave) dismiss.current();
    }
    function key(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      const active = document.querySelector("dialog[open]");
      if (active && !active.contains(panel)) return;
      event.preventDefault();
      event.stopPropagation();
      dismiss.current();
    }
    function scroll(event: Event) {
      if (event.target instanceof Node && panel?.contains(event.target)) return;
      if (closeOnLeave) dismiss.current();
      else place();
    }
    document.addEventListener("pointerdown", clickAway, true);
    document.addEventListener("keydown", key, true);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", scroll, true);
    const observer =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(place) : null;
    observer?.observe(panel);
    observer?.observe(opener);
    place();
    const first =
      panel.querySelector<HTMLElement>(
        "[data-first], [role=menuitemradio][aria-checked=true]:not(:disabled)",
      ) ?? panel;
    first.focus({ preventScroll: true });
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", scroll, true);
      document.removeEventListener("pointerdown", clickAway, true);
      document.removeEventListener("keydown", key, true);
      const active = panel.contains(document.activeElement);
      if (native && panel.matches(":popover-open")) panel.hidePopover();
      if (active && opener.isConnected) opener.focus({ preventScroll: true });
    };
    // Each menu is mounted for exactly one trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [align, closeOnLeave, preferAbove]);
  return (
    <div
      role="dialog"
      aria-label={label}
      className={s.pop}
      ref={el}
      id={id}
      popover="manual"
      data-wide={wide || undefined}
      tabIndex={-1}
      onKeyDown={(e) => {
        if (
          !["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key) ||
          (e.target as HTMLElement).matches("input, textarea, select")
        )
          return;
        const buttons = [
          ...e.currentTarget.querySelectorAll<HTMLElement>(
            "[role=menuitemradio]:not(:disabled), [data-option]:not(:disabled)",
          ),
        ];
        if (!buttons.length) return;
        const i = buttons.indexOf(document.activeElement as HTMLElement);
        e.preventDefault();
        buttons[
          e.key === "Home"
            ? 0
            : e.key === "End"
              ? buttons.length - 1
              : e.key === "ArrowUp"
                ? i < 1
                  ? buttons.length - 1
                  : i - 1
                : (i + 1) % buttons.length
        ]?.focus();
      }}
    >
      {children}
    </div>
  );
}

export function Choices<T extends string | number>({
  label,
  options,
  selected,
  onSelect,
}: {
  label: string;
  options: readonly Option<T>[];
  selected: T;
  onSelect: (key: T) => void;
}) {
  return (
    <div role="menu" aria-label={label}>
      {options.map((item) => (
        <button
          type="button"
          key={item.key}
          role="menuitemradio"
          aria-checked={item.key === selected}
          className={s.option}
          onClick={() => onSelect(item.key)}
          disabled={item.disabled}
        >
          {item.swatch && (
            <span className={s.swatch} data-paper={item.swatch} />
          )}
          <span>
            {item.label}
            {item.detail && <small>{item.detail}</small>}
          </span>
          {item.key === selected && (
            <span aria-hidden className={s.check}>
              ✓
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

export function Select<T extends string | number>({
  label,
  current,
  choices,
  choose,
  disabled,
  tone,
  explanation,
}: {
  label: string;
  current: T;
  choices: readonly Option<T>[];
  choose: (key: T) => void;
  disabled?: boolean;
  tone?: "soft" | "small";
  explanation?: ReactNode;
}) {
  const selected = choices.find((t) => t.key === current);
  return (
    <Pop
      label={label}
      value={<span>{selected?.label ?? "当前选项不可用"}</span>}
      disabled={disabled}
      tone={tone}
    >
      {(close) => (
        <>
          <Choices
            options={choices}
            label={label}
            selected={current}
            onSelect={(id) => {
              choose(id);
              close();
            }}
          />
          {explanation && <div className={s.explain}>{explanation}</div>}
        </>
      )}
    </Pop>
  );
}

export function Status({ children }: { children?: ReactNode }) {
  return children ? (
    <p className={s.note} role="status">
      {children}
    </p>
  ) : null;
}

export function useReceipt() {
  const [message, say] = useState("");
  useEffect(() => {
    if (!message) return;
    const id = setTimeout(() => say(""), 4800);
    return () => clearTimeout(id);
  }, [message]);
  return [message, say] as const;
}

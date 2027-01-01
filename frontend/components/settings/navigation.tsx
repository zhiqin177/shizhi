"use client";
import {
  Fragment,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
} from "react";
import { panels, type Panel } from "@/lib/reading-navigation";
import {
  type Destination,
  configure,
  outline,
  visiblePanel,
  titles,
  settingsMatches,
} from "@/lib/settings-navigation";
import { DeskLink } from "../desk-navigation";
import { Icon, Pop, type SymbolName } from "./controls";
import s from "./settings.module.css";

const icons: Record<Panel, SymbolName> = {
  sources: "archive",
  appearance: "sliders",
  preferences: "user",
  skills: "layers",
  models: "spark",
  permissions: "shield",
  devices: "phone",
};
function TargetList({ go }: { go: (value: Destination) => void }) {
  const [value, search] = useState("");
  const items = settingsMatches(value);
  return (
    <>
      <input
        className={s.searchField}
        aria-label="搜索设置名称"
        placeholder="搜索设置名称"
        data-first
        value={value}
        onChange={(e) => search(e.target.value)}
        onKeyDown={(e) => {
          if (e.nativeEvent.isComposing) return;
          if (e.key === "Enter" && items.length) {
            e.preventDefault();
            go(items[0]);
          }
          if (e.key === "ArrowDown")
            e.currentTarget.parentElement
              ?.querySelector<HTMLButtonElement>("[data-option]")
              ?.focus();
        }}
      />
      {!items.length && (
        <p role="status" className={s.note}>
          没有匹配的设置
        </p>
      )}
      {items.map((key) => (
        <button
          type="button"
          key={key}
          data-option
          className={s.option}
          onClick={() => go(key)}
        >
          <Icon
            name={
              key === "api" ? "link" : key === "model" ? "spark" : icons[key]
            }
          />
          <span>{titles[key]}</span>
        </button>
      ))}
    </>
  );
}

function group(main: HTMLElement, key: Panel) {
  return main.querySelector<HTMLElement>('[data-panel="' + key + '"]');
}
function position(main: HTMLElement, which: Panel) {
  const target = group(main, which);
  if (!target) return;
  const top =
    target.getBoundingClientRect().top -
    main.getBoundingClientRect().top +
    main.scrollTop;
  if (Math.abs(main.scrollTop - top) > 1) main.scrollTop = top;
}
export function useSections(start: Panel) {
  const main = useRef<HTMLElement>(null);
  const [active, mark] = useState(start);
  const pin = useRef<Panel | undefined>(start);
  const alignedAt = useRef(0);
  const jump = useCallback((key: Panel) => {
    pin.current = key;
    if (main.current) {
      position(main.current, key);
      alignedAt.current = main.current.scrollTop;
    }
    mark(key);
  }, []);
  useLayoutEffect(() => {
    const element = main.current;
    if (!element) return;
    const host = element;
    pin.current = start;
    position(host, start);
    alignedAt.current = host.scrollTop;
    const frame = requestAnimationFrame(() => mark(start));
    // A scroll notification can arrive after pending sections have shrunk.
    // Keep a requested heading pinned until the user takes over the scroll.
    const release = (event: Event) => {
      const t = event.target;
      if (t instanceof Element && t.closest("[popover],dialog")) return;
      pin.current = undefined;
    };
    const keyboard = (event: KeyboardEvent) => {
      if (
        [
          "Tab",
          "PageUp",
          "PageDown",
          "Home",
          "End",
          "ArrowDown",
          "ArrowUp",
          " ",
        ].includes(event.key) &&
        !(event.target as Element)?.closest?.(
          "input:not([type=checkbox]),select,textarea,[popover],dialog",
        )
      )
        release(event);
    };
    const begin = (e: PointerEvent) => {
      if (e.target === host) release(e);
    };
    function sync() {
      // Assistive scrolling may have no wheel, touch or key event.
      const maxTop = host.scrollHeight - host.clientHeight;
      if (
        pin.current &&
        Math.abs(host.scrollTop - Math.min(maxTop, alignedAt.current)) < 1
      ) {
        layout();
        return;
      }
      pin.current = undefined;
      const top = host.getBoundingClientRect().top;
      const sections = outline.flatMap((key) => {
        const target = group(host, key);
        return target
          ? [{ key, top: target.getBoundingClientRect().top - top }]
          : [];
      });
      const remaining = host.scrollHeight - host.scrollTop - host.clientHeight;
      mark(visiblePanel(sections, host.scrollTop > 0 && remaining < 2));
    }
    function layout() {
      if (!pin.current) return sync();
      position(host, pin.current);
      alignedAt.current = host.scrollTop;
    }
    const resize =
      typeof ResizeObserver === "undefined" ? null : new ResizeObserver(layout);
    resize?.observe(host);
    if (host.firstElementChild) resize?.observe(host.firstElementChild);
    for (const key of outline) {
      const target = group(host, key);
      if (target) resize?.observe(target);
    }
    host.addEventListener("scroll", sync, { passive: true });
    host.addEventListener("wheel", release, { passive: true });
    host.addEventListener("touchmove", release, { passive: true });
    host.addEventListener("pointerdown", begin);
    host.addEventListener("keydown", keyboard);
    window.addEventListener("resize", layout);
    return () => {
      resize?.disconnect();
      cancelAnimationFrame(frame);
      host.removeEventListener("scroll", sync);
      host.removeEventListener("wheel", release);
      host.removeEventListener("touchmove", release);
      host.removeEventListener("pointerdown", begin);
      host.removeEventListener("keydown", keyboard);
      window.removeEventListener("resize", layout);
    };
  }, [start]);
  return { main, active, jump };
}

export function Rail({
  active,
  choose,
  dialog,
  opened,
  toggle,
  rail,
}: {
  active: Panel;
  choose: (item: Destination) => void;
  dialog?: keyof typeof configure;
  opened: boolean;
  toggle: (open: boolean) => void;
  rail: RefObject<HTMLElement | null>;
}) {
  useEffect(() => {
    const current = rail.current?.querySelector<HTMLElement>(
      '[aria-current="location"]',
    );
    const box = rail.current?.getBoundingClientRect();
    if (current && box && box.height) {
      const b = current.getBoundingClientRect();
      if (b.top < box.top || b.bottom > box.bottom)
        current.scrollIntoView({ block: "nearest" });
    }
  }, [active, opened, rail]);
  return (
    <>
      <button
        type="button"
        className={s.navToggle}
        aria-label="设置导航菜单"
        aria-controls="setting-navigation"
        aria-expanded={opened}
        onClick={() => toggle(!opened)}
      >
        <span>
          <Icon name="brand" />
          设置 · {panels[active]}
        </span>
        <Icon name={opened ? "x" : "down"} />
      </button>
      <nav
        id="setting-navigation"
        ref={rail}
        className={s.rail}
        aria-label="设置导航"
      >
        <div className={s.logo}>
          <Icon name="brand" />
          <b>拾知</b>
          <span>设置</span>
        </div>
        <Pop
          label="查找设置"
          align="left"
          tone="find"
          value={
            <>
              <Icon name="search" />
              <span>查找设置</span>
            </>
          }
        >
          {(close) => (
            <TargetList
              go={(item) => {
                close();
                choose(item);
              }}
            />
          )}
        </Pop>
        <div className={s.menu}>
          {outline.map((key) => (
            <Fragment key={key}>
              {(key === "skills" || key === "permissions") && (
                <div className={s.break} aria-hidden />
              )}
              <button
                type="button"
                aria-controls={"settings-" + key}
                aria-current={active === key ? "location" : undefined}
                onClick={() => choose(key)}
              >
                <Icon name={icons[key]} />
                {panels[key]}
              </button>
              {key === "models" &&
                (["api", "model"] as const).map((id) => (
                  <button
                    type="button"
                    key={id}
                    className={s.sub}
                    aria-haspopup="dialog"
                    data-open={dialog === id || undefined}
                    onClick={() => choose(id)}
                  >
                    {configure[id]}
                    <Icon name="right" />
                  </button>
                ))}
            </Fragment>
          ))}
        </div>
        <div className={s.back}>
          <DeskLink href="/today">
            <Icon name="book" />
            回到阅读
          </DeskLink>
        </div>
      </nav>
    </>
  );
}

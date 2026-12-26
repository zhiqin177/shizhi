import {
  BookOpen,
  Newspaper,
  PlugsConnected,
  SlidersHorizontal,
  Stack,
} from "@/components/icons";
import type { Page } from "./route";

export function ReaderNav({
  view,
  settings,
  rememberList,
  backToList,
}: {
  view: Page["view"];
  settings?: () => void;
  rememberList?: () => void;
  backToList?: () => boolean;
}) {
  const current =
    view === "feed" || view === "projects" || view === "connection"
      ? view
      : "home";
  return (
    <nav className="phone-nav" aria-label="阅读导航">
      {(
        [
          ["feed", "今日阅读", BookOpen],
          ["projects", "项目进度", Stack],
          ["home", "简报", Newspaper],
          ["connection", "连接", PlugsConnected],
        ] as const
      ).map(([route, text, Icon]) => (
        <a
          key={route}
          href={"#" + route}
          aria-current={current === route ? "page" : undefined}
          onClick={(event) => {
            if (
              event.button !== 0 ||
              event.metaKey ||
              event.ctrlKey ||
              event.shiftKey ||
              event.altKey
            )
              return;
            if (route === "projects" && view === "feed") rememberList?.();
            if (route === "feed" && backToList?.()) {
              event.preventDefault();
              return;
            }
            if (route === view) window.scrollTo(0, 0);
          }}
        >
          <Icon
            aria-hidden
            size={21}
            weight={current === route ? "fill" : "regular"}
          />
          {text}
        </a>
      ))}
      {settings && (
        <button type="button" onClick={settings}>
          <SlidersHorizontal aria-hidden size={21} />
          阅读设置
        </button>
      )}
    </nav>
  );
}

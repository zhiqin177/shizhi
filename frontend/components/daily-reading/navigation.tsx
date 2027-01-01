import type { ReactNode } from "react";
import { useHistoryEnabled } from "@/lib/history-visibility";
import {
  labels,
  names,
  readerHref,
  libraryManagement,
  projectManagement,
  bookmarkManagement,
  intake,
  route,
  type View,
} from "@/lib/reading-navigation";
import { DeskLink } from "../desk-navigation";

// The reader switches sections in place. Auxiliary pages use real links
// so drafts, history, new tabs and the reader's access checks keep working.
export function MainNav({
  current,
  go,
  night,
  theme,
  tools,
  account,
  shortcuts,
}: {
  current?: View;
  go?: (key: View) => void;
  night?: boolean;
  theme?: () => void;
  tools: () => void;
  account?: ReactNode;
  shortcuts?: ReactNode;
}) {
  const historyVisible = useHistoryEnabled();
  const brand = (
    <>
      <i className="sz-art sz-brand" aria-hidden />
      拾知
    </>
  );
  return (
    <>
      {go ? (
        <button className="reading-brand" onClick={() => go("today")}>
          {brand}
        </button>
      ) : (
        <div className="reading-brand">
          <DeskLink href={readerHref("today")}>{brand}</DeskLink>
        </div>
      )}
      {names
        .filter((key) => historyVisible || key !== "history")
        .map((key) => {
          const label = (
            <>
              <i aria-hidden className={"sz-art sz-" + key} />
              {labels[key]}
            </>
          );
          return go ? (
            <button
              key={key}
              aria-current={current === key ? "page" : undefined}
              onClick={() => go(key)}
            >
              {label}
            </button>
          ) : (
            <DeskLink
              key={key}
              href={readerHref(key)}
              current={current === key}
            >
              {label}
            </DeskLink>
          );
        })}
      {shortcuts}
      <div className="reading-bottom">
        <button onClick={tools}>
          <i className="sz-art sz-library" aria-hidden />
          更多工具
        </button>
        {theme && (
          <button aria-pressed={night} onClick={theme}>
            <i className="sz-art sz-moon" aria-hidden />
            {night ? "日间模式" : "夜间模式"}
          </button>
        )}
        <DeskLink href={route("sources")}>
          <i className="sz-art sz-gear" aria-hidden />
          设置
        </DeskLink>
        {account}
      </div>
    </>
  );
}
export function More({ inDesk = false }: { inDesk?: boolean }) {
  return (
    <div className="reading-tools">
      {!inDesk && <DeskLink href={intake}>收录与同步</DeskLink>}
      <DeskLink href={libraryManagement}>知识库管理</DeskLink>
      <DeskLink href={projectManagement}>项目跟进</DeskLink>
      <DeskLink href="/news">AI 观察</DeskLink>
      <DeskLink href="/methods">方法库</DeskLink>
      <DeskLink href={bookmarkManagement}>收藏夹管理</DeskLink>
      <DeskLink href={route("sources")}>资料来源</DeskLink>
      <DeskLink href={route("models")}>模型与服务</DeskLink>
      <DeskLink href={route("preferences")}>个人偏好</DeskLink>
      <DeskLink href={route("devices")}>手机与设备</DeskLink>
    </div>
  );
}

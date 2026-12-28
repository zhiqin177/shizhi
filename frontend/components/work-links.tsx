import { DeskLink } from "./desk-navigation";
import type { ReactNode } from "react";
import {
  BookmarkSimple,
  Books,
  PlugsConnected,
  ShieldCheck,
  Stack,
  Newspaper,
  Planet,
  Compass,
  DeviceMobile,
  SlidersHorizontal,
} from "./icons";

export const sections = {
  briefs: "每日简报",
  projects: "项目跟进",
  library: "知识库",
  news: "AI 观察",
  methods: "方法库",
  bookmarks: "收藏夹",
  sources: "资料来源",
  models: "模型与授权",
  devices: "手机访问",
  preferences: "偏好与记忆",
};
const icons = {
  briefs: Newspaper,
  news: Planet,
  methods: Compass,
  bookmarks: BookmarkSimple,
  devices: DeviceMobile,
  preferences: SlidersHorizontal,
  projects: Stack,
  library: Books,
  sources: PlugsConnected,
  models: ShieldCheck,
};
export type Section = keyof typeof sections;

export function WorkLinks({
  current,
  pending = 0,
  close,
  children,
}: {
  current: Section | "today";
  pending?: number;
  close?: () => void;
  children?: ReactNode;
}) {
  function link(key: Section) {
    const Icon = icons[key];
    return (
      <DeskLink href={"/" + key} current={current === key} close={close}>
        <Icon weight={current === key ? "fill" : "regular"} aria-hidden />
        {sections[key]}
        {key === "projects" && pending > 0 && (
          <span aria-label={pending + " 项待核对"}>{pending}</span>
        )}
      </DeskLink>
    );
  }
  return (
    <>
      {link("projects")}
      <span className="nav-caption">知识与洞察</span>
      {link("library")}
      {link("news")}
      {link("methods")}
      {link("bookmarks")}
      {children && <span className="nav-shortcuts">{children}</span>}
      <span className="nav-caption">管理</span>
      {link("sources")}
      {link("models")}
      {link("devices")}
      {link("preferences")}
    </>
  );
}

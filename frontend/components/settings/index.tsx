"use client";

import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useDeskQuery } from "../desk-navigation";
import { useWorkspace, PanelLeaveContext } from "../use-work";
import { FirstUse } from "../first-use";
import { ProjectSetup, type ProjectStart } from "../project-start";
import { ReaderSettings } from "../reader-settings";
import { ReadingAccess } from "../reading-access";
import { ReadingDevices } from "../reading-devices";
import { PreferenceSettings } from "../preferences";
import { SourceManager } from "../sources";
import { ModelTasks } from "../models";
import { DeviceManagement } from "../devices";
import { FormatPanel } from "../reading-settings-format";
import { loadAppearance } from "../desktop-reader/appearance";
import { darkPaper } from "@/lib/print-settings";
import { type Source } from "@/lib/operations";
import { isSkillLaunch } from "@/lib/model-task-targets";
import { type Panel, readerHref } from "@/lib/reading-navigation";
import type { Destination } from "@/lib/settings-navigation";
import { Icon, useReceipt } from "./controls";
import { SourceGroup } from "./sources";
import { PersonalGroup, SkillGroup } from "./personal";
import { ServiceGroup, useServices } from "./services";
import { PermissionGroup, DeviceGroup } from "./access";
import { Rail, useSections } from "./navigation";
import s from "./settings.module.css";

const names = {
  sources: "收录与同步",
  manual: "手动添加来源",
  skills: "管理 Skill",
  models: "账号与任务",
  preferences: "管理个人偏好",
  permissions: "应用与工具授权",
  devices: "设备授权范围",
  pair: "配对与撤销",
  original: "管理设置",
};
type Tool = keyof typeof names;
type Props = {
  start: Panel;
  summary: (list: Source[]) => ReactNode;
  children?: ReactNode;
};
const panelEvent = "shizhi-close-settings-panel";
function canLeave(event: string) {
  return (
    window.dispatchEvent(new Event(event, { cancelable: true })) ||
    window.confirm("放弃本次尚未保存的内容？")
  );
}

function Detail({
  tool,
  close,
  children,
}: {
  tool: Tool;
  close: () => void;
  children: ReactNode;
}) {
  const box = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const active = document.activeElement;
    if (!document.querySelector("dialog[open]"))
      box.current?.focus({ preventScroll: true });
    return () => {
      if (active instanceof HTMLElement && active.isConnected)
        active.focus({ preventScroll: true });
    };
  }, []);
  return (
    <aside
      ref={box}
      className={s.panel}
      tabIndex={-1}
      aria-label={names[tool]}
      onKeyDown={(e) => {
        if (
          e.key === "Escape" &&
          !e.defaultPrevented &&
          !document.querySelector("dialog[open]")
        ) {
          e.stopPropagation();
          close();
        }
      }}
    >
      <header>
        <h2>{names[tool]}</h2>
        <button
          type="button"
          className={s.link}
          onClick={close}
          aria-label={"关闭" + names[tool]}
        >
          完成 <Icon name="x" />
        </button>
      </header>
      <div className={s.inside + " reading-settings-detail work"}>
        <PanelLeaveContext.Provider value={panelEvent}>
          {children}
        </PanelLeaveContext.Provider>
      </div>
    </aside>
  );
}

export function SettingsHome({ start, children, summary }: Props) {
  const params = useDeskQuery();
  const { demo, discovery } = useWorkspace();
  const { main, active, jump } = useSections(start);
  const [mobile, menu] = useState(false);
  const nav = useRef<HTMLElement>(null);
  const [message, say] = useReceipt();
  const services = useServices();
  const [night] = useState(() => darkPaper(loadAppearance().paper));
  const [tool, set] = useState<Tool | undefined>(() =>
    children
      ? "original"
      : isSkillLaunch(params)
        ? "skills"
        : start === "sources" && params.get("action") === "source"
          ? "sources"
          : undefined,
  );
  const [intro, begin] = useState(false);
  const [setup, project] = useState<ProjectStart>();
  const [refresh, invalidate] = useState<Record<string, number>>({});
  function updated(...areas: Panel[]) {
    invalidate((current) => ({
      ...current,
      ...Object.fromEntries(
        areas.map((area) => [area, (current[area] ?? 0) + 1]),
      ),
    }));
  }
  useEffect(() => {
    function follow() {
      if (
        start === "sources" &&
        ["#scan-locations", "#discover"].includes(window.location.hash)
      )
        set("sources");
    }
    const frame = window.requestAnimationFrame(follow);
    window.addEventListener("hashchange", follow);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("hashchange", follow);
    };
  }, [start]);
  function close() {
    if (!tool) return true;
    if (!canLeave(panelEvent)) return false;
    if (tool === "models" || tool === "permissions" || tool === "original")
      services.refresh();
    if (tool === "permissions" || tool === "sources" || tool === "manual")
      updated("sources", "permissions");
    else if (tool === "devices" || tool === "pair" || tool === "original")
      updated("devices");
    else if (tool === "preferences" || tool === "skills") updated(tool);
    set(undefined);
    return true;
  }
  function choose(target: Destination) {
    if (!close()) return;
    menu(false);
    if (target === "api" || target === "model") {
      jump("models");
      services.open(target);
    } else jump(target);
  }
  function add() {
    if (discovery && !demo) begin(true);
    else set("manual");
  }
  function finish() {
    begin(false);
    project(undefined);
    updated("sources", "permissions");
  }
  function view(path: string) {
    finish();
    if (canLeave("shizhi-leave")) window.location.assign(path);
  }
  function projects(id?: string) {
    view(
      readerHref("projects") +
        (id && /^[a-f0-9]{32}$/.test(id) ? "#reading-projects/" + id : ""),
    );
  }
  const manage = () => set("sources");
  const rights = () => set("permissions");
  return (
    <div
      className={"reading-shell " + s.shell}
      data-menu={mobile}
      data-night={night}
      onKeyDown={(e) => {
        if (mobile && e.key === "Escape" && !e.defaultPrevented) menu(false);
      }}
    >
      <Rail
        rail={nav}
        opened={mobile}
        toggle={menu}
        choose={choose}
        active={active}
        dialog={services.show === "qwen" ? "api" : services.show}
      />
      <main
        ref={main}
        className={s.main}
        tabIndex={-1}
        aria-label="拾知设置"
        inert={!!tool}
        onPointerDown={() => {
          if (mobile) menu(false);
        }}
      >
        <div className={s.wrap}>
          <SourceGroup
            key={"sources" + refresh.sources}
            report={say}
            add={add}
            manual={() => set("manual")}
            access={rights}
            manage={manage}
          />
          <FormatPanel />
          <PersonalGroup
            key={"personal" + refresh.preferences}
            manage={() => set("preferences")}
            report={say}
          />
          <SkillGroup
            key={"skills" + refresh.skills}
            manage={() => set("skills")}
            report={say}
          />
          <ServiceGroup
            services={services}
            more={() => set("models")}
            report={say}
          />
          <PermissionGroup
            key={"permissions" + refresh.permissions}
            services={services}
            manage={rights}
            report={say}
          />
          <DeviceGroup
            key={"devices" + refresh.devices}
            manage={() => set("devices")}
            pair={() => set("pair")}
          />
        </div>
      </main>
      {tool && (
        <Detail tool={tool} close={close}>
          {tool === "original" && children}
          {tool === "skills" && <ReaderSettings page="技能库" />}
          {tool === "permissions" && <ReadingAccess />}
          {tool === "devices" && <ReadingDevices />}
          {tool === "pair" && <DeviceManagement />}
          {tool === "preferences" && <PreferenceSettings embedded />}
          {(tool === "sources" || tool === "manual") && (
            <SourceManager
              initialManual={tool === "manual"}
              renderSummary={summary}
            />
          )}
          {tool === "models" && <ModelTasks embedded />}
        </Detail>
      )}
      {intro && discovery && !demo && (
        <FirstUse
          close={finish}
          open={(item) =>
            view(
              item === "research"
                ? "/today?view=today#reading-research"
                : readerHref(item),
            )
          }
          projects={(start, id) => {
            begin(false);
            if (start === "list" || id) projects(id);
            else project({ kind: start });
          }}
        />
      )}
      {setup && (
        <ProjectSetup
          start={setup}
          cancel={finish}
          complete={(id) => (id ? projects(id) : finish())}
          connect={() => {
            project(undefined);
            add();
          }}
        />
      )}
      {message && (
        <div className={s.toast} role="status">
          {message}
        </div>
      )}
    </div>
  );
}

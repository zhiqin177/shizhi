"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import type { ReadError } from "@/lib/client";
import { authorSkill } from "@/lib/model-task-targets";
import { readAccess, readDiscovery, type Access } from "@/lib/reading-access";
import { Modal } from "./dialog";
import { ToolAccess } from "./tool-access";
import { BillingControls } from "./billing-controls";
import { VoiceSettings } from "./voice-settings";
import { useRead, useWorkspace } from "./use-work";
import s from "./reading-access.module.css";

// Status text has no switch affordance. Actions next to it are real controls.
export function GrantMark({
  value,
  label,
}: {
  value?: boolean;
  label?: string;
}) {
  return (
    <span
      className={s.mark}
      data-state={value === undefined ? "unknown" : String(value)}
    >
      <span>
        {label ??
          (value === undefined ? "未核对" : value ? "已允许" : "未允许")}
      </span>
    </span>
  );
}

// Recheck both panels after backgrounding or a lost connection. When
// suspended, unmount the detail view so late scope reads cannot reappear.
export function useInspectionVisibility(reload: () => void) {
  const [visible, setVisible] = useState(true);
  useEffect(() => {
    function suspend() {
      setVisible(false);
    }
    function resume() {
      if (document.hidden || !navigator.onLine) return suspend();
      reload();
      setVisible(true);
    }
    function restore(event: PageTransitionEvent) {
      if (event.persisted) resume();
    }
    window.addEventListener("pagehide", suspend);
    window.addEventListener("pageshow", restore);
    window.addEventListener("offline", suspend);
    window.addEventListener("online", resume);
    document.addEventListener("visibilitychange", resume);
    return () => {
      window.removeEventListener("pagehide", suspend);
      window.removeEventListener("pageshow", restore);
      window.removeEventListener("offline", suspend);
      window.removeEventListener("online", resume);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [reload]);
  return visible;
}

export function InspectionState({
  error,
  reload,
}: {
  error?: ReadError;
  reload: () => void;
}) {
  if (!error)
    return (
      <p className={s.empty} role="status">
        正在核对已保存的范围…
      </p>
    );
  return (
    <div className={s.notice} role="alert">
      <p>
        {error.status === 404
          ? "当前版本未提供这项核对，或这条记录已不可用。"
          : error.status === 409
            ? "授权或资料版本已变化，旧内容已隐藏。"
            : "暂时无法核对，旧内容已隐藏。"}
      </p>
      <button className={s.action} type="button" onClick={reload}>
        重新核对
      </button>
    </div>
  );
}

export function InspectionModal({
  title,
  close,
  children,
  device = false,
  action,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  device?: boolean;
  action?: ReactNode;
}) {
  useEffect(() => {
    const hide = () => {
      if (document.hidden) close();
    };
    window.addEventListener("offline", close);
    window.addEventListener("pagehide", close);
    document.addEventListener("visibilitychange", hide);
    return () => {
      window.removeEventListener("offline", close);
      window.removeEventListener("pagehide", close);
      document.removeEventListener("visibilitychange", hide);
    };
  }, [close]);
  return (
    <Modal
      title={title}
      onClose={close}
      variant={s.dialog + (device ? " " + s.phoneDialog : "")}
    >
      {children}
      <footer className={s.footer}>
        {action}
        <button className={s.primary} type="button" onClick={close}>
          知道了
        </button>
      </footer>
    </Modal>
  );
}

const locations = [
  ["system", "所有用户的应用程序", "公共应用目录", "layers"],
  ["personal", "我的应用程序", "仅当前用户的应用目录", "folder"],
  ["commands", "常用命令行工具", "仅检查工具是否可用", "list"],
] as const;
function DiscoveryLocations({ allowed }: { allowed?: boolean }) {
  const { data, error, reload } = useRead("access:locations", readDiscovery);
  if (!data) return <InspectionState error={error} reload={reload} />;
  if (allowed !== data.scan_enabled)
    return (
      <p className={s.warning} role="alert">
        应用发现状态已变化。请关闭窗口，刷新权限后重新核对。
      </p>
    );
  return (
    <>
      <p>
        只在所选位置查找应用名称和图标。发现应用不会读取对话、文件或项目内容。
      </p>
      {locations.map(([id, title, description, icon]) => {
        const checked = data.scan_locations.includes(id);
        return (
          <div key={id} className={s.row}>
            <span className={s.circle}>
              <i aria-hidden className={s[icon]} />
            </span>
            <div className={s.copy}>
              <strong>{title}</strong>
              <p>{description}</p>
            </div>
            <GrantMark value={checked} label={checked ? "已选择" : "未选择"} />
          </div>
        );
      })}
      <p className={s.help}>
        {data.scan_enabled
          ? "发现已开启。"
          : "发现已关闭，所选位置不会自动扫描。"}
        这里只显示已保存的位置。
      </p>
    </>
  );
}
const groups = {
  reports: ["本机研究资料", "指定的文档和报告来源"],
  progress: ["项目进度", "本人选择的进度文件或投递目录"],
  research: ["读取对话记录", "仅已授权的会话来源或导出文件"],
} as const;
type Group = keyof typeof groups;
type View = Group | "discovery" | "all" | "voice" | "sending";

function Snapshot({
  data,
  reload,
  changed,
}: {
  data: Access;
  reload: () => void;
  changed: (message: string) => void;
}) {
  const { demo, discovery } = useWorkspace();
  const [view, show] = useState<View>();
  const right = (key: string) => data.rights.find((r) => r.key === key);
  const discoveryRight = right("discovery");
  const close = () => show(undefined);
  const group = (key: Group) => {
    const entries = data.sources.filter((item) => item.purpose === key);
    const count = entries.filter((item) => item.allowed).length;
    const [name, description] = groups[key];
    const state =
      entries.length && count === entries.length
        ? true
        : entries.length && !count
          ? false
          : undefined;
    return (
      <div className={s.row}>
        <div className={s.copy}>
          <strong>{name}</strong>
          <p>
            {entries.length
              ? entries
                  .map((p) => p.label)
                  .slice(0, 2)
                  .join("、") +
                (entries.length > 2 ? " 等" : "") +
                " · " +
                count +
                "/" +
                entries.length +
                " 已允许"
              : description + " · 暂无来源"}
          </p>
        </div>
        {!entries.length && !demo && (
          <Link
            className={s.link}
            href="/today?view=settings&panel=sources"
            prefetch={false}
          >
            选择来源 <i className={s.detail} aria-hidden />
          </Link>
        )}
        {!!entries.length && (
          <button
            type="button"
            className={s.link}
            aria-label={"查看" + name + "范围"}
            onClick={() => show(key)}
          >
            查看范围
            <i className={s.detail} aria-hidden />
          </button>
        )}
        <GrantMark
          value={state}
          label={
            state === undefined
              ? entries.length
                ? "部分允许"
                : "未设置"
              : undefined
          }
        />
      </div>
    );
  };
  const rule = (
    title: string,
    key: "recording" | "upload" | "api" | "metered",
    fallback: string,
  ) => {
    const entry = right(key);
    return (
      <div className={s.row}>
        <div className={s.copy}>
          <strong>{title}</strong>
          <p>{entry?.scope ?? fallback}</p>
        </div>
        <GrantMark
          value={entry?.allowed}
          label={
            key === "upload" && !entry?.allowed
              ? "不会自动发送"
              : key === "recording" && entry?.allowed
                ? "拾知已允许"
                : undefined
          }
        />
        {key === "upload" ? (
          <button
            type="button"
            className={s.link}
            aria-haspopup="dialog"
            onClick={() => show("sending")}
          >
            查看发送范围 <i className={s.detail} aria-hidden />
          </button>
        ) : demo ? (
          <small>体验版只读</small>
        ) : key === "recording" ? (
          <button
            type="button"
            className={s.link}
            aria-haspopup="dialog"
            onClick={() => show("voice")}
          >
            语音输入与千问朗读 <i className={s.detail} aria-hidden />
          </button>
        ) : (
          <BillingControls kind={key} changed={changed} />
        )}
      </div>
    );
  };
  return (
    <>
      <ToolAccess entries={data.tools} changed={changed} />
      <h2>本机访问</h2>
      {group("reports")}
      {group("progress")}
      <div className={s.row}>
        <div className={s.copy}>
          <strong>发现可用应用</strong>
          <p>{discoveryRight?.scope ?? "未提供应用发现状态"}</p>
        </div>
        <button
          type="button"
          className={s.link}
          onClick={() => show("discovery")}
        >
          查看位置
          <i className={s.detail} aria-hidden />
        </button>
        <GrantMark value={discoveryRight?.allowed} />
      </div>
      {group("research")}
      <h2>语音、发送与费用</h2>
      {rule("麦克风", "recording", "先核对电脑的语音输入权限。")}
      {rule("自动外发伴读内容", "upload", "未提供自动外发状态。")}
      {rule("自选 API", "api", "未提供接口状态，发送资料前仍须单独确认。")}
      {rule("按量调用", "metered", "未提供按量调用状态。")}
      <div className={s.row}>
        <div className={s.copy}>
          <strong>写回项目进度</strong>
          <p>本人逐项核对后才能采纳。进度与截止日分开确认。</p>
        </div>
        <GrantMark label="逐项确认" />
        <Link className={s.link} href="/today?view=projects" prefetch={false}>
          查看在研项目 <i className={s.detail} aria-hidden />
        </Link>
      </div>
      <p className={s.help}>
        <i className={s.gear} aria-hidden />
        查看范围不会触发扫描，也不会更改资料收录或设备权限。
      </p>
      <div className={s.actions}>
        <button type="button" className={s.action} onClick={() => show("all")}>
          全部权限 · {data.rights.length}
        </button>
        <Link
          className={s.action}
          href="/today?view=settings&panel=sources"
          prefetch={false}
        >
          资料来源
        </Link>
        <button type="button" className={s.link} onClick={reload}>
          刷新权限
        </button>
      </div>
      {view === "voice" && !demo && (
        <VoiceSettings changed={changed} close={close} />
      )}
      {view === "sending" && (
        <InspectionModal
          title="哪些内容会发送"
          close={close}
          action={
            !demo && (
              <>
                <Link className={s.action} href="/models?tab=accounts" prefetch={false}>
                  选择示例材料
                </Link>
                <Link className={s.action} href={authorSkill} prefetch={false}>
                  用公开需求助写 Skill
                </Link>
              </>
            )
          }
        >
          <strong>本机伴读只在本机查证</strong>
          <p>
            问题、选文、历史和录音都不会自动发给外部服务。开启接口或允许按量调用也不会改变这一点。
          </p>
          <strong>需要外部服务时</strong>
          <p>
            在「模型与授权」可手动选择虚构示例，核对发送对象、范围和费用。打开选择页不会发送材料，也不会自动读取私人资料。
          </p>
          <p>Skill 模型助写有独立的预览和确认，不会附加伴读记录。</p>
        </InspectionModal>
      )}
      {view === "discovery" && (
        <InspectionModal
          title="应用发现范围"
          close={close}
          action={
            discovery &&
            !demo && (
              <Link
                className={s.action}
                href="/today?view=settings&panel=sources#scan-locations"
                prefetch={false}
              >
                管理扫描位置
              </Link>
            )
          }
        >
          {discovery && !demo ? (
            <DiscoveryLocations allowed={discoveryRight?.allowed} />
          ) : (
            <p>
              本次没有提供应用发现位置。未扫描应用，也未读取对话、文件或项目。
            </p>
          )}
        </InspectionModal>
      )}
      {view === "all" && (
        <InspectionModal title="全部权限" close={close}>
          {data.rights.length ? (
            data.rights.map((r) => (
              <div key={r.key} className={s.row}>
                <div className={s.copy}>
                  <strong>{r.label}</strong>
                  <p>{r.scope}</p>
                </div>
                <GrantMark value={r.allowed} />
              </div>
            ))
          ) : (
            <p>当前没有返回可核对的权限。</p>
          )}
        </InspectionModal>
      )}
      {(view === "reports" || view === "progress" || view === "research") && (
        <InspectionModal
          title={groups[view][0]}
          close={close}
          action={
            !demo && (
              <Link
                className={s.action}
                href="/today?view=settings&panel=sources"
                prefetch={false}
              >
                管理资料来源
              </Link>
            )
          }
        >
          <p>{groups[view][1]}。归类、允许读取和开始收件是三个独立状态。</p>
          {data.sources
            .filter((p) => p.purpose === view)
            .map((p) => (
              <div key={p.key} className={s.row}>
                <div className={s.copy}>
                  <strong>{p.label}</strong>
                  <p>{p.scope}</p>
                  {p.detail && <p>{p.detail}</p>}
                </div>
                <GrantMark value={p.allowed} />
              </div>
            ))}
        </InspectionModal>
      )}
    </>
  );
}

export function ReadingAccess() {
  const { demo } = useWorkspace();
  const [message, notify] = useState("");
  const { data, error, reload } = useRead("access:overview", readAccess);
  const refresh = useCallback(() => {
    notify("");
    reload();
  }, [reload]);
  const visible = useInspectionVisibility(refresh);
  return (
    <section className={s.panel} aria-label="权限管理">
      <header className={s.header}>
        <div className={s.title}>
          <h1>权限管理</h1>
          <span className={s.badge}>{demo ? "只读核对" : "本机设置"}</span>
        </div>
        <p>
          {demo
            ? "查看已授权的资料、应用和操作。这里只显示当前设置，不会修改权限。"
            : "查看资料、应用和操作权限。添加工具和更改读取范围都需要单独确认。"}
        </p>
      </header>
      {!visible ? (
        <p className={s.empty} role="status">
          旧内容已隐藏，返回页面并恢复连接后会重新核对。
        </p>
      ) : data ? (
        <>
          {message && (
            <p className={s.help} role="status">
              {message}
            </p>
          )}
          <Snapshot
            data={data}
            reload={refresh}
            changed={(text) => {
              notify(text);
              reload();
            }}
          />
        </>
      ) : (
        <InspectionState error={error} reload={reload} />
      )}
    </section>
  );
}

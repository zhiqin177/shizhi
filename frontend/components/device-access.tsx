"use client";

import { useEffect, useState } from "react";
import type { Device } from "@/lib/journal";
import {
  getDeviceScope,
  saveOptions,
  withdraw,
  type DeviceScope,
  type Options,
  type Shared,
} from "@/lib/device-scope";
import { Modal } from "./dialog";
import {
  DeviceMobile,
  Newspaper,
  FileText,
  Stack,
  ArrowsClockwise,
} from "./icons";
import { useRead, useAction } from "./use-work";
import { ActionError, ReadState, Result } from "./work";
import { SavedContent } from "./device-card";
import { DeviceEditor, type ShareMode } from "./device-editor";

const categories = [
  {
    key: "public_news",
    name: "公开资讯",
    icon: Newspaper,
    note: "可阅读公开的资讯与快讯。",
  },
  {
    key: "research",
    name: "研究摘要",
    icon: FileText,
    note: "逐条确认脱敏摘要，手机可在「今日阅读」里查看。",
  },
  {
    key: "projects",
    name: "项目进度",
    icon: Stack,
    note: "摘要在「今日阅读」里，具体进度在「项目进度」里。每个项目只能分享其中一种。",
  },
] as const;
const none: Options = { public_news: false, research: false, projects: false };

function entries(scope: DeviceScope, key: keyof Options): Shared[] {
  return [
    ...scope.summaries.filter((s) => s.kind === key),
    ...(key === "projects" ? scope.items : []),
  ];
}

type Screen =
  | { page: "home" }
  | { page: "scope"; clear?: boolean }
  | { page: "editor"; mode: ShareMode; existing?: Shared }
  | { page: "withdraw"; item: Shared };

type StateProps = {
  scope: DeviceScope;
  label: string;
  close: () => void;
  back: () => void;
  refresh: () => void;
  saved: (message: string) => void;
};

function RangeEditor({
  scope,
  clear,
  label,
  close,
  back,
  refresh,
  saved,
}: StateProps & { clear?: boolean }) {
  const { public_news, research, projects, legacy } = scope;
  const [next, set] = useState<Options>(
    clear || legacy ? none : { public_news, research, projects },
  );
  const action = useAction();
  const changed =
    legacy || categories.some(({ key }) => scope[key] !== next[key]);
  const removed = categories.flatMap(({ key }) =>
    next[key] ? [] : entries(scope, key),
  );
  const off = !categories.some(({ key }) => next[key]);
  return (
    <Modal
      title={legacy ? "切换到逐条授权" : "调整可见范围"}
      variant="work-dialog device-modal"
      onClose={() => {
        if (!action.busy) close();
      }}
    >
      <div className="device-stack">
        <p className="device-hint">
          只更改「{label}
          」，每次确认一个类别。开启研究或项目后，还要逐条预览并确认内容。
        </p>
        {legacy && (
          <p className="device-warning">
            确认后，旧版整份简报授权会永久结束。需要分享的研究和项目请重新逐条确认。
          </p>
        )}
        <div className="device-list">
          {categories.map(({ key, name, icon: Icon, note }) => (
            <label key={key} className="device-option">
              <Icon size={21} aria-hidden />
              <span>
                <strong>{name}</strong>
                <small>{note}</small>
              </span>
              <input
                type="checkbox"
                role="switch"
                checked={next[key]}
                aria-label={name}
                onChange={(e) => set({ ...next, [key]: e.target.checked })}
                disabled={
                  action.disabled ||
                  legacy ||
                  (changed && scope[key] === next[key])
                }
              />
            </label>
          ))}
        </div>
        {removed.length > 0 && (
          <div className="device-warning">
            <p>
              确认后将撤下以下 {removed.length}{" "}
              条内容。重新开启也不会恢复，电脑原件会保留。
            </p>
            <ul>
              {removed.map((row) => (
                <li key={row.id}>
                  {"summary" in row ? row.summary : row.progress.alias}
                </li>
              ))}
            </ul>
          </div>
        )}
        {off && (
          <p className="device-hint">
            三个类别都将关闭，配对仍保留。已经看到的内容无法远程抹去。
          </p>
        )}
        <ActionError error={action.error} recheck={refresh} />
        <div className="work-actions end">
          <button
            className="outline-action"
            disabled={action.busy}
            onClick={back}
          >
            取消
          </button>
          <button
            className={"work-button" + (off || removed.length ? " danger" : "")}
            disabled={action.disabled || !changed}
            onClick={() =>
              action.submit(
                () => saveOptions(scope, next),
                () =>
                  saved(
                    off ? "已关闭全部分享，保留配对。" : "可见范围已更新。",
                  ),
              )
            }
          >
            {action.busy
              ? "正在保存…"
              : off
                ? "确认全部关闭"
                : legacy
                  ? "确认切换"
                  : removed.length
                    ? "确认更改并撤下"
                    : "确认更改"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

function Remove({
  scope,
  label,
  item,
  back,
  close,
  refresh,
  saved,
}: StateProps & { item: Shared }) {
  const action = useAction();
  return (
    <Modal
      title="撤下这条内容？"
      variant="work-dialog device-modal"
      onClose={() => {
        if (!action.busy) close();
      }}
    >
      <div className="device-stack">
        <p>
          「{label}
          」下次读取时将看不到这条内容。电脑原件和其他设备的授权均保留。
        </p>
        <div className="device-preview" data-private="true">
          <SavedContent item={item} />
        </div>
        <ActionError error={action.error} recheck={refresh} />
        <div className="work-actions end">
          <button
            className="outline-action"
            onClick={back}
            disabled={action.busy}
          >
            取消
          </button>
          <button
            className="work-button danger"
            disabled={action.disabled}
            onClick={() =>
              action.submit(
                () => withdraw(scope, item.id),
                () => saved("已从这台手机撤下。"),
              )
            }
          >
            {action.busy ? "正在撤下…" : "确认撤下"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

function Manage({
  scope,
  label,
  close,
  refresh,
  saved,
  message,
}: Omit<StateProps, "back"> & { message: string }) {
  const [screen, go] = useState<Screen>({ page: "home" });
  // Recheck the device after returning from another tab. Never discard an open
  // draft or refresh its approval token behind the user's back.
  useEffect(() => {
    if (screen.page !== "home") return;
    const resume = () => {
      if (!document.hidden) refresh();
    };
    document.addEventListener("visibilitychange", resume);
    return () => document.removeEventListener("visibilitychange", resume);
  }, [screen.page, refresh]);
  const props = {
    scope,
    label,
    close,
    refresh,
    saved,
    back: () => go({ page: "home" }),
  };
  if (screen.page === "scope")
    return <RangeEditor {...props} clear={screen.clear} />;
  if (screen.page === "withdraw")
    return <Remove {...props} item={screen.item} />;
  if (screen.page === "editor")
    return (
      <DeviceEditor {...props} mode={screen.mode} existing={screen.existing} />
    );
  const count = scope.items.length + scope.summaries.length;
  const edit = (mode: ShareMode, existing?: Shared) =>
    go({ page: "editor", mode, existing });
  return (
    <Modal
      title="手机可见内容"
      variant="work-dialog device-modal"
      onClose={close}
    >
      <div className="device-stack">
        <div className="device-split">
          <div className="device-name">
            <DeviceMobile size={22} aria-hidden />
            <strong>{label}</strong>
          </div>
          <button className="text-link" onClick={refresh}>
            <ArrowsClockwise aria-hidden size={17} />
            重新读取
          </button>
        </div>
        <Result>{message}</Result>
        {scope.legacy ? (
          <div className="device-warning">
            <h3>旧版授权仍在生效</h3>
            <p>
              这台手机仍可以阅读原来授权的整份简报。切换后，你可以分别选择资讯、研究和项目。关闭此窗口会保留旧授权。
            </p>
            <button
              className="outline-action"
              onClick={() => go({ page: "scope" })}
            >
              切换到逐条授权
            </button>
          </div>
        ) : (
          <>
            <div className="device-split">
              <p className="device-hint">
                已分享 {count} / 20 条研究或项目内容
              </p>
              <button
                className="outline-action"
                onClick={() => go({ page: "scope" })}
              >
                调整可见范围
              </button>
            </div>
            {count === 20 && (
              <p className="device-warning">
                这台手机已分享 20
                条内容。可以修改已分享的内容，添加新条目前请先撤下一条。
              </p>
            )}
            <div className="device-list" data-private="true">
              {categories.map(({ name, key, icon: Icon, note }) => {
                const rows = entries(scope, key);
                return (
                  <section
                    key={key}
                    className="device-section"
                    aria-label={name}
                  >
                    <div className="device-split">
                      <h3>
                        <Icon size={21} aria-hidden />
                        {name}
                      </h3>
                      <span
                        className={"work-badge" + (scope[key] ? "" : " plain")}
                      >
                        {scope[key] ? "已开启" : "已关闭"}
                      </span>
                    </div>
                    <p className="device-hint">{note}</p>
                    {scope[key] && key !== "public_news" && (
                      <>
                        {rows.map((item) => (
                          <article className="device-saved" key={item.id}>
                            <SavedContent item={item} />
                            <div className="work-actions end">
                              <button
                                className="text-link"
                                onClick={() =>
                                  edit(
                                    "progress" in item ? "progress" : item.kind,
                                    item,
                                  )
                                }
                              >
                                修改
                              </button>
                              <button
                                className="text-link device-alert"
                                onClick={() => go({ page: "withdraw", item })}
                              >
                                撤下
                              </button>
                            </div>
                          </article>
                        ))}
                        <div className="work-actions device-add">
                          {key === "research" ? (
                            <button
                              className="outline-action"
                              onClick={() => edit("research")}
                            >
                              添加研究摘要
                            </button>
                          ) : (
                            <>
                              <button
                                className="outline-action"
                                onClick={() => edit("projects")}
                              >
                                添加项目摘要
                              </button>
                              <button
                                className="outline-action"
                                onClick={() => edit("progress")}
                              >
                                添加项目进度
                              </button>
                            </>
                          )}
                        </div>
                      </>
                    )}
                  </section>
                );
              })}
            </div>
            <p className="device-hint">
              资料或项目更新后，相关内容会停止显示。需要继续分享时，请按新版本重新核对。
            </p>
          </>
        )}
        <div className="device-split">
          {(scope.legacy ||
            categories.filter(({ key }) => scope[key]).length === 1) && (
            <button
              className="text-link device-alert"
              onClick={() => go({ page: "scope", clear: true })}
            >
              全部关闭并撤下
            </button>
          )}
          <button className="outline-action" onClick={close}>
            完成
          </button>
        </div>
      </div>
    </Modal>
  );
}

export function DeviceAccess({
  device,
  close,
  refreshDevices,
}: {
  device: Device;
  refreshDevices: () => void;
  close: () => void;
}) {
  const { data, error, reload } = useRead(device.id, (s) =>
    getDeviceScope(device.id, s),
  );
  const [message, show] = useState("");
  function refresh(msg = "") {
    show(msg);
    reload();
  }
  if (!data)
    return (
      <Modal
        title="手机可见内容"
        variant="work-dialog device-modal"
        onClose={close}
      >
        {error && [404, 409].includes(error.status) ? (
          <div role="alert" className="device-warning">
            <p>
              这台手机的配对可能已撤销或过期。请刷新设备列表，核对当前状态。
            </p>
            <button className="outline-action" onClick={refreshDevices}>
              刷新设备列表
            </button>
          </div>
        ) : (
          <ReadState error={error} reload={reload} />
        )}
      </Modal>
    );
  return (
    <Manage
      key={device.id}
      scope={data}
      label={device.label}
      message={message}
      close={close}
      saved={refresh}
      refresh={() => refresh()}
    />
  );
}

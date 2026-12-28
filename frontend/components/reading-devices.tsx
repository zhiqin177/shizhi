"use client";

import Link from "next/link";
import { useState } from "react";
import { stamp } from "@/lib/calendar";
import type { Device } from "@/lib/journal";
import { readDevices, readScope, type DeviceView } from "@/lib/reading-access";
import { useRead } from "./use-work";
import { ManageDevice } from "./device-policy";
import {
  GrantMark,
  InspectionModal,
  InspectionState,
  useInspectionVisibility,
} from "./reading-access";
import s from "./reading-access.module.css";

const labels = {
  active: "已配对 · 只读",
  revoked: "已撤销",
  expired: "已过期",
};
const reviewNames = {
  all: "手机可见内容",
  research: "逐条核对研究摘要",
  projects: "逐条核对项目摘要",
};
type Review = keyof typeof reviewNames;

function Approved({ view, scope }: { view: Review; scope: DeviceView }) {
  if (scope.legacy)
    return (
      <p className={s.warning}>
        旧版设备仅保留原简报阅读范围，不会自动获得新版连续阅读或项目历程权限。原简报可能含资讯摘录和项目行动项。
      </p>
    );
  return (
    <>
      {view === "all" && (
        <div className={s.note}>
          <strong>公开资讯</strong>
          <p>
            {scope.publicNews
              ? "仅显示已授权的公开资讯标题、摘录和可用出处，不会自动获取全文。超出摘录的正文须另行逐条核准，可在「管理授权」中查看与撤下。"
              : "未允许阅读公开资讯。"}
          </p>
        </div>
      )}
      {(["research", "projects"] as const).map((kind) => {
        if (view !== "all" && view !== kind) return null;
        const name = kind === "research" ? "研究摘要" : "项目摘要";
        const items = scope.summaries.filter((r) => r.kind === kind);
        const cards = kind === "projects" ? scope.progress : [];
        if (!items.length && !cards.length)
          return (
            <p key={kind} className={s.help}>
              <i className={s.emptyIcon} aria-hidden />
              {name} · {scope[kind] ? "当前没有可展示的核准内容" : "未允许"}
            </p>
          );
        return (
          <section key={kind} aria-label={name}>
            {items.map((item) => (
              <article key={item.id} className={s.note}>
                <strong>{name}</strong>
                <p>{item.summary}</p>
              </article>
            ))}
            {cards.map((c) => (
              <article key={c.alias} className={s.note}>
                <strong>{c.alias}</strong>
                {c.stage && <p>{c.stage}</p>}
                <p>{c.latest}</p>
                {c.next && <p>下一步 · {c.next}</p>}
                <p>截止日 · {c.due || "未提供"}</p>
                {c.updated && <p>更新时间 · {c.updated.replace("T", " ")}</p>}
                {!!c.history.length && (
                  <details>
                    <summary>项目历程 · {c.history.length}</summary>
                    {c.history.map(([day, line], i) => (
                      <p key={i}>
                        {day} · {line}
                      </p>
                    ))}
                  </details>
                )}
              </article>
            ))}
          </section>
        );
      })}
      {view !== "all" && (
        <div className={s.warning}>
          <i aria-hidden className={s.alert} />
          <div>
            <strong>请逐字核对</strong>
            <p>
              这里只列出已核准的内容。关闭窗口不会新增、撤下或修改任何一条摘要。
            </p>
          </div>
        </div>
      )}
      <p className={s.help}>
        逐项核对摘要和进度。个人来源的路径和账号不作为独立字段发送。
      </p>
    </>
  );
}

function Inspection({
  phone,
  view,
  close,
}: {
  phone: Device;
  view: Review;
  close: () => void;
}) {
  // Re-read when the preview opens. Counts from a previous visit cannot authorize a preview.
  const { data, error, reload } = useRead(
    "devices:preview:" + phone.id,
    (signal) => readScope(phone.id, signal),
  );
  return (
    <InspectionModal title={reviewNames[view]} close={close} device>
      <p>{phone.label} · 仅在电脑核对已保存的授权，不会连接手机。</p>
      {data ? (
        <Approved view={view} scope={data} />
      ) : (
        <InspectionState error={error} reload={reload} />
      )}
    </InspectionModal>
  );
}

function Scope({
  phone,
  closed,
  recheck,
}: {
  phone: Device;
  closed: boolean;
  recheck: () => void;
}) {
  const { data, error, reload } = useRead(
    "devices:scope:" + phone.id,
    (signal) => readScope(phone.id, signal),
  );
  const [view, inspect] = useState<Review>();
  if (!data) return <InspectionState error={error} reload={reload} />;
  const manage = (
    <ManageDevice phone={phone} closed={closed} recheck={recheck} />
  );
  if (data.legacy)
    return (
      <>
        <Approved view="all" scope={data} />
        {manage}
      </>
    );
  function row(kind: "research" | "projects", title: string) {
    if (!data) return null;
    const enabled = data[kind];
    const count =
      data.summaries.filter((entry) => entry.kind === kind).length +
      (kind === "projects" ? data.progress.length : 0);
    return (
      <div className={s.row}>
        <div className={s.copy}>
          <strong>{title}</strong>
          <p>
            {enabled ? "已核准 " + count + " 条。" : "未允许读取。"}
            只有逐条核准的内容可以在手机显示。
          </p>
        </div>
        {enabled && (
          <button
            type="button"
            className={s.link}
            aria-label={"核对" + title}
            onClick={() => inspect(kind)}
          >
            核对摘要
            <i aria-hidden className={s.detail} />
          </button>
        )}
        <GrantMark value={enabled} />
      </div>
    );
  }
  return (
    <>
      <div className={s.row}>
        <div className={s.copy}>
          <strong>公开资讯</strong>
          <p>
            授权后显示标题、摘录和可用出处，不会自动获取全文。超出摘录的正文须在「管理授权」中逐条核准。
          </p>
        </div>
        <GrantMark value={data.publicNews} />
      </div>
      {row("research", "脱敏研究资料")}
      {row("projects", "脱敏项目摘要")}
      <div className={s.actions}>
        {manage}
        <button
          type="button"
          className={s.action}
          onClick={() => inspect("all")}
        >
          <i className={s.small} aria-hidden />
          核对手机可见内容
        </button>
      </div>
      {view && (
        <Inspection
          phone={phone}
          view={view}
          close={() => {
            inspect(undefined);
            reload();
          }}
        />
      )}
    </>
  );
}

function Devices({
  devices,
  mode,
  reload,
  selected,
  choose,
}: Awaited<ReturnType<typeof readDevices>> & {
  reload: () => void;
  selected?: string;
  choose: (id: string) => void;
}) {
  const [pair, show] = useState(false);
  const selectedPhone = selected
    ? devices.find((d) => d.id === selected)
    : (devices.find((d) => d.state === "active") ?? devices[0]);
  const status = (d: Device) =>
    d.state === "active" && mode === "disabled"
      ? "已配对 · 入口未开启"
      : labels[d.state];
  return (
    <>
      <header className={s.header}>
        <div className={s.title}>
          <h1>手机与设备</h1>
          <button
            type="button"
            className={s.primary}
            onClick={() => show(true)}
          >
            <i className={s.plus} aria-hidden />
            管理配对
          </button>
        </div>
        <p>
          {mode === "disabled"
            ? "当前只开启了电脑端。真机配对前，需先单独配置并开启可信的 HTTPS 阅读入口。"
            : "手机只读已授权的内容。"}
          选择一台设备，核对或管理它的阅读范围。不会自动建立连接。
        </p>
      </header>
      <h2>已配对设备</h2>
      {devices.length ? (
        devices.map((d) => (
          <button
            key={d.id}
            type="button"
            className={s.device}
            aria-pressed={selectedPhone?.id === d.id}
            onClick={() => {
              if (d.id === selectedPhone?.id) show(true);
              else choose(d.id);
            }}
          >
            <span className={s.circle}>
              <i aria-hidden className={s.phone} />
            </span>
            <span className={s.copy}>
              <strong>{d.label}</strong>
              <span>配对时间 · {stamp(d.created_at)}</span>
            </span>
            <span className={s.status}>
              {status(d)}
              <i aria-hidden className={s.more} />
            </span>
          </button>
        ))
      ) : (
        <p className={s.empty}>暂无配对设备，没有可以核对的手机摘要。</p>
      )}
      {selectedPhone && (
        <>
          <h2>
            {mode === "disabled" ? "已保存的范围" : "可阅读的内容"} ·{" "}
            {selectedPhone.label}
          </h2>
          {selectedPhone.state === "active" ? (
            <Scope
              key={selectedPhone.id}
              phone={selectedPhone}
              closed={mode === "disabled"}
              recheck={reload}
            />
          ) : (
            <p className={s.empty}>
              设备{labels[selectedPhone.state]}，不再展示摘要或进度。
            </p>
          )}
        </>
      )}
      <div className={s.info}>
        <i aria-hidden className={s.phoneInfo} />
        <div>
          <strong>始终受限</strong>
          <p>手机不能修改个人库、采集和模型设置，也不能派发任务。</p>
        </div>
      </div>
      <button className={s.link} type="button" onClick={reload}>
        刷新设备状态
      </button>
      {pair && (
        <InspectionModal
          title="手机配对"
          close={() => show(false)}
          device
          action={
            <Link prefetch={false} href="/devices?manage=1" className={s.action}>
              打开设备管理
            </Link>
          }
        >
          <div className={s.info}>
            <i className={s.phoneInfo} aria-hidden />
            <div>
              <strong>
                {selectedPhone
                  ? selectedPhone.label + " · " + status(selectedPhone)
                  : "暂无配对设备"}
              </strong>
              {selectedPhone && (
                <p>
                  {selectedPhone.revoked_at
                    ? "撤销时间 · " + stamp(selectedPhone.revoked_at)
                    : "到期时间 · " + stamp(selectedPhone.expires_at)}
                </p>
              )}
              <p>
                {mode === "disabled"
                  ? "手机阅读入口未开启。"
                  : "仅可查看已授权的内容。"}
              </p>
            </div>
          </div>
          <p>
            这里不会生成配对码或撤销设备。配对管理仍在原设备页，需本人操作。
          </p>
        </InspectionModal>
      )}
    </>
  );
}

export function ReadingDevices() {
  const { data, error, reload } = useRead("devices:inspection", readDevices);
  // Keep the explicitly chosen device across the post-decision refresh.
  const [selected, choose] = useState<string>();
  const visible = useInspectionVisibility(reload);
  return (
    <section className={s.panel} aria-label="手机与设备">
      {!visible ? (
        <p className={s.empty} role="status">
          旧内容已隐藏，返回页面并恢复连接后会重新核对。
        </p>
      ) : data ? (
        <Devices
          {...data}
          reload={reload}
          selected={selected}
          choose={choose}
        />
      ) : (
        <InspectionState error={error} reload={reload} />
      )}
    </section>
  );
}

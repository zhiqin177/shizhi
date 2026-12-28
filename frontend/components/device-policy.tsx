"use client";

import { useEffect, useState } from "react";
import { stamp } from "@/lib/calendar";
import {
  changeSetting,
  readPolicy,
  withdraw,
  type CopyTarget,
  type Mode,
  type Setting,
  type Slot,
} from "@/lib/device-policy";
import type { Device } from "@/lib/journal";
import {
  AddGrant,
  OriginalReview,
  ProgressDetails,
  StepHeading,
  grantNames,
  type Editor,
} from "./device-grants";
import { Modal } from "./dialog";
import { InspectionState } from "./reading-access";
import { useAction, useRead } from "./use-work";
import s from "./reading-access.module.css";
import d from "./device-policy.module.css";

const sections = {
  public_news: {
    name: "公开资讯",
    modes: ["public_news"],
    opens: "允许显示公开标题、摘录和可用出处。正文超出摘录的部分仍需逐条核准。",
    closes:
      "关闭后，这台设备会失去公开资讯访问权，已核准的单条原文也将全部撤下。",
  },
  research: {
    name: "研究摘要",
    modes: ["research"],
    opens: "开启后须另选资料，逐条核准你改写的摘要。不会开放资料库或研究原文。",
    closes: "这台设备的所有研究摘要都将撤下。",
  },
  projects: {
    name: "项目摘要与进度",
    modes: ["projects", "progress"],
    opens: "开启后须逐项核准摘要或进度。项目原名、进度和日期不会自动分享。",
    closes: "这台设备的项目摘要和进度卡将全部撤下，包括日期和历程。",
  },
} as const;
type Switch = Setting | "upgrade";
type View =
  | { kind: "add"; mode: Mode }
  | { kind: "inspect"; item: CopyTarget }
  | { kind: "setting"; setting: Switch }
  | { kind: "remove"; slot: Slot };

function Details({ slot }: { slot: Slot }) {
  if ("article_id" in slot)
    return (
      <>
        <strong>资讯原文</strong>
        <p>{slot.title ?? "原文已变化或不可用，旧授权已失效。"}</p>
      </>
    );
  if ("progress" in slot) return <ProgressDetails value={slot.progress} />;
  return (
    <>
      <strong>{grantNames[slot.kind]}</strong>
      <p className={d.text}>{slot.summary}</p>
    </>
  );
}

function Controls({ scope, save, refresh }: Editor) {
  const [view, show] = useState<View>();
  const editor = { scope, save, refresh };
  if (view) {
    let body;
    if (view.kind === "add") body = <AddGrant {...editor} mode={view.mode} />;
    if (view.kind === "inspect")
      body = <OriginalReview {...editor} item={view.item} />;
    if (view.kind === "setting") {
      const setting = view.setting;
      const upgrade = setting === "upgrade";
      const closing = upgrade || scope[setting];
      const verb = upgrade
        ? "切换到逐项授权"
        : (closing ? "关闭" : "开启") + sections[setting].name;
      body = (
        <>
          <StepHeading title={verb + "？"} />
          <p className={closing ? s.warning : s.note}>
            {upgrade
              ? "将永久停止这台设备原有的整份简报访问。新范围全部关闭，此后需分别开启并核准内容。"
              : closing
                ? sections[setting].closes + " 以后重新开启也不会恢复旧授权。"
                : sections[setting].opens}
          </p>
          <p>只改变这台设备的范围。其他设备和电脑上的资料保持原样。</p>
          <div className={d.bar}>
            <button
              type="button"
              className={s.primary}
              onClick={() =>
                save(
                  () => changeSetting(scope, setting),
                  upgrade
                    ? "已切换到逐项授权，所有类别均已关闭。"
                    : "已" + verb + "。",
                )
              }
            >
              {upgrade ? "确认切换并关闭全部范围" : "确认" + verb}
            </button>
          </div>
        </>
      );
    }
    if (view.kind === "remove") {
      const slot = view.slot;
      body = (
        <>
          <StepHeading title="撤下这一项？" />
          <article className={s.note}>
            <Details slot={slot} />
          </article>
          <p>
            仅撤下这台设备的这一项授权。
            {"article_id" in slot && "公开标题和摘录仍按公开资讯开关显示。"}
            已显示的内容要等手机联网核对后才会更新。
          </p>
          <div className={d.bar}>
            <button
              type="button"
              className={s.primary}
              onClick={() =>
                save(() => withdraw(scope, slot), "已从这台设备撤下该项授权。")
              }
            >
              确认撤下
            </button>
          </div>
        </>
      );
    }
    return (
      <>
        {body}
        <footer className={s.footer}>
          <button type="button" className={s.action} onClick={refresh}>
            返回授权列表
          </button>
        </footer>
      </>
    );
  }
  if (scope.legacy)
    return (
      <>
        <p className={s.warning}>
          这台旧版设备保留原简报，可能包含资讯摘录和项目行动项。切换前无法新增逐项授权。
        </p>
        <button
          className={s.action}
          type="button"
          onClick={() => show({ kind: "setting", setting: "upgrade" })}
        >
          了解并切换到逐项授权
        </button>
      </>
    );
  return (
    <>
      <p>
        每次只变更本机选中的这一台。摘要和进度合计最多 20 项，资讯原文另计 20
        条。
      </p>
      {(["public_news", "research", "projects"] as const).map((key) => {
        const section = sections[key];
        const slots: Slot[] =
          key === "public_news"
            ? scope.copies
            : [
                ...scope.summaries.filter((i) => i.kind === key),
                ...(key === "projects" ? scope.progress : []),
              ];
        return (
          <section key={key} className={d.section} aria-label={section.name}>
            <div className={d.bar}>
              <div className={s.copy}>
                <strong>{section.name}</strong>
                <span>{scope[key] ? "已开启" : "已关闭"}</span>
              </div>
              <button
                className={s.action}
                type="button"
                aria-label={(scope[key] ? "关闭" : "开启") + section.name}
                onClick={() => show({ kind: "setting", setting: key })}
              >
                {scope[key] ? "关闭" : "开启"}
              </button>
            </div>
            <p>{section.opens}</p>
            {scope[key] && (
              <>
                <div className={d.bar}>
                  {section.modes.map((mode) => (
                    <button
                      className={s.action}
                      key={mode}
                      type="button"
                      onClick={() => show({ kind: "add", mode })}
                    >
                      {mode === "public_news"
                        ? "选择资讯原文"
                        : "填写" + grantNames[mode]}
                    </button>
                  ))}
                </div>
                {slots.length === 0 && <p>暂无逐项授权。</p>}
                {slots.map((slot, index) => {
                  const item =
                    "article_id" in slot && slot.title !== null
                      ? {
                          id: slot.article_id,
                          version: slot.article_version,
                          title: slot.title,
                        }
                      : null;
                  return (
                    <article
                      key={"article_id" in slot ? slot.article_id : slot.id}
                      className={s.note}
                    >
                      <Details slot={slot} />
                      <div className={d.bar}>
                        {item && (
                          <button
                            type="button"
                            className={s.link}
                            onClick={() => show({ kind: "inspect", item })}
                          >
                            查看原文
                          </button>
                        )}
                        <button
                          type="button"
                          className={d.remove}
                          aria-label={
                            "撤下" + section.name + "第" + (index + 1) + "项"
                          }
                          onClick={() => show({ kind: "remove", slot })}
                        >
                          撤下
                        </button>
                      </div>
                    </article>
                  );
                })}
              </>
            )}
          </section>
        );
      })}
      <footer className={s.footer}>
        <button className={s.action} type="button" onClick={refresh}>
          重新核对授权
        </button>
      </footer>
    </>
  );
}

function PolicyWindow({
  phone,
  closed,
  close,
}: {
  phone: Device;
  closed: boolean;
  close: () => void;
}) {
  const { data, error, reload } = useRead(
    "devices:policy:" + phone.id,
    (signal) => readPolicy(phone.id, signal),
  );
  const action = useAction();
  const [message, notice] = useState("");
  useEffect(() => {
    const hide = () => {
      if (document.hidden) close();
    };
    window.addEventListener("pagehide", close);
    window.addEventListener("offline", close);
    document.addEventListener("visibilitychange", hide);
    return () => {
      window.removeEventListener("pagehide", close);
      window.removeEventListener("offline", close);
      document.removeEventListener("visibilitychange", hide);
    };
  }, [close]);
  const refresh = () => {
    action.clear();
    notice("");
    reload();
  };
  const save: Editor["save"] = (run, message) => {
    void action.submit(run, () => {
      notice(message);
      reload();
    });
  };
  return (
    <div className={s.panel}>
      <Modal
        title={"管理授权 · " + phone.label}
        variant={s.dialog + " " + s.phoneDialog + " " + d.dialog}
        onClose={() => {
          if (!action.busy) close();
        }}
      >
        <div className={d.body} data-private="true">
          <p className={d.context}>
            配对于 {stamp(phone.created_at)}
            {closed && " · 阅读入口关闭中，仅管理已保存的范围。"}
          </p>
          {action.busy ? (
            <p role="status">正在核对并保存…</p>
          ) : action.error ? (
            <div className={s.notice} role="alert">
              <p>本次操作结果请重新核对。{action.error.message}</p>
              <button className={s.action} type="button" onClick={refresh}>
                重新核对授权
              </button>
            </div>
          ) : data ? (
            <>
              {message && (
                <p role="status" className={d.success}>
                  {message}
                </p>
              )}
              <Controls scope={data} save={save} refresh={refresh} />
            </>
          ) : (
            <InspectionState error={error} reload={refresh} />
          )}
        </div>
      </Modal>
    </div>
  );
}

export function ManageDevice({
  phone,
  closed,
  recheck,
  desk = false,
}: {
  phone: Device;
  closed: boolean;
  recheck: () => void;
  desk?: boolean;
}) {
  const [open, show] = useState(false);
  if (phone.state !== "active") return null;
  return (
    <>
      <button
        type="button"
        className={desk ? "outline-action" : s.action}
        aria-label={"管理授权 · " + phone.label}
        onClick={() => show(true)}
      >
        管理授权
      </button>
      {open && (
        <PolicyWindow
          key={phone.id}
          phone={phone}
          closed={closed}
          close={() => {
            show(false);
            if (!document.hidden && navigator.onLine) recheck();
          }}
        />
      )}
    </>
  );
}

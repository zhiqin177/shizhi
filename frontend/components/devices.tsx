"use client";

import Image from "next/image";
import Link from "next/link";
import { Steps } from "./steps";
import { DeviceAccess } from "./device-access";
import "@/app/device-access.css";
import { useState } from "react";
import { stamp, hm } from "@/lib/calendar";
import { journal, type Device, type Devices } from "@/lib/journal";
import { useRead, useAction, usePolling } from "./use-work";
import {
  Workspace,
  Heading,
  Result,
  ReadState,
  Confirm,
  PollNotice,
  ActionError,
} from "./work";
import {
  DeviceMobile,
  ShieldCheck,
  QrCode,
  Clock,
  ArrowsClockwise,
  CaretRight,
  Laptop,
  LinkBreak,
} from "./icons";

const modes = {
  disabled: "入口已关闭",
  preview: "本机双窗体验",
  relay: "临时中继 · 虚构体验",
  trusted: "独立阅读入口",
};
const status = { active: "可阅读", expired: "已过期", revoked: "已撤销" };

function Access({
  device,
  close,
  done,
}: {
  device: Device;
  close: () => void;
  done: () => void;
}) {
  const action = useAction();
  return (
    <Confirm
      title="撤销手机访问？"
      danger
      action="确认撤销"
      close={close}
      busy={action.busy}
      blocked={action.blocked}
      error={action.error}
      submit={() => action.submit(() => journal.revoke(device.id), done)}
    >
      <p>
        撤销「{device.label}
        」后，这台设备无法再读取简报。已显示的内容会在联网核对时清空。重新连接需要再次扫码。
      </p>
    </Confirm>
  );
}
function Pairing({
  data,
  done,
  reload,
}: {
  data: Devices;
  done: (msg: string) => void;
  reload: () => void;
}) {
  const grant = data.grant;
  const [name, label] = useState("我的手机");
  const [digits, input] = useState("");
  const [broken, fail] = useState(false);
  const action = useAction();
  const canIssue = name.trim().length > 0 && !/[\p{Cc}/\\]/u.test(name);
  const preview = data.mode === "preview";
  if (data.mode === "disabled")
    return (
      <section className="work-panel pairing">
        <h2>
          <LinkBreak aria-hidden size={21} />
          手机阅读入口未开启
        </h2>
        <p>
          当前只有电脑端。在项目目录运行{" "}
          <code>backend/.venv/bin/python scripts/demo_journal.py</code>
          ，即可在本机用虚构资料体验配对和阅读。
        </p>
        <p>
          真机阅读需要单独开启本人信任的 HTTPS
          阅读入口。这里只管理设备，不会自动开通中继。
        </p>
      </section>
    );
  return (
    <section className="work-panel pairing">
      <div className="work-line">
        <span className="work-badge">{modes[data.mode]}</span>
        {grant && (
          <span className="work-meta">有效至 {hm(grant.expires_at)}</span>
        )}
      </div>
      <Steps
        steps={["生成二维码", preview ? "打开预览" : "手机扫码", "电脑确认"]}
        label="手机配对步骤"
        current={!grant ? 0 : grant.requested ? 2 : 1}
      />
      {!grant ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (canIssue)
              void action.submit(
                () => journal.issue(name.trim()),
                () => done(""),
              );
          }}
        >
          <h2>连接一台手机</h2>
          <p>
            {preview
              ? "体验只在这台电脑上运行。生成后点「打开手机预览」，在新窗口看核对数字。"
              : "用系统相机扫描二维码，在手机浏览器打开拾知。核对数字只在这台电脑填写。"}
          </p>
          <label className="work-field">
            设备名称
            <input
              maxLength={30}
              value={name}
              onChange={(e) => label(e.target.value)}
              autoComplete="off"
              disabled={action.busy}
              required
            />
          </label>
          {!canIssue && (
            <p className="error-line" role="status">
              请填写设备名，不要使用斜杠或换行。
            </p>
          )}
          <button
            className="work-button"
            disabled={!canIssue || action.disabled}
          >
            <QrCode aria-hidden size={19} />
            {action.busy ? "正在生成…" : "生成配对二维码"}
          </button>
        </form>
      ) : (
        <>
          <h2>
            {grant.requested ? "在电脑上完成核对" : "等待扫码"} · {grant.label}
          </h2>
          {grant.requested ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (digits.length !== 6) return;
                void action.submit(
                  () => journal.approve(grant.id, digits),
                  () =>
                    done("已配对。默认只看公开资讯，可在下方调整可见内容。"),
                );
                input("");
              }}
            >
              <p role="status">
                请确认这是你正在使用的手机。填入手机上显示的六位数字，确认后这台手机可阅读
                30 天。
              </p>
              <label className="work-field">
                手机上的六位数字
                <input
                  type="password"
                  data-private="true"
                  className="verify-digits"
                  inputMode="numeric"
                  autoComplete="off"
                  maxLength={6}
                  required
                  value={digits}
                  disabled={action.disabled}
                  onChange={(e) =>
                    input(e.target.value.replace(/\D/g, "").slice(0, 6))
                  }
                />
              </label>
              {digits.length > 0 && digits.length < 6 && (
                <p className="quiet" role="status">
                  还差 {6 - digits.length} 位
                </p>
              )}
              <button
                className="work-button"
                disabled={digits.length !== 6 || action.disabled}
              >
                {action.busy ? "正在处理…" : "确认配对"}
              </button>
            </form>
          ) : (
            <div className="pair-offer">
              <div className="qr-area" data-private="true">
                {broken ? (
                  <button className="text-link" onClick={reload}>
                    重新读取二维码
                  </button>
                ) : (
                  <Image
                    unoptimized
                    priority
                    src={journal.qr(grant.id)}
                    alt="一次性配对二维码"
                    width={248}
                    height={248}
                    onError={() => fail(true)}
                  />
                )}
              </div>
              <div>
                {preview && grant.url ? (
                  <>
                    <p>请在本机打开预览。这个码指向本机，其他设备无法访问。</p>
                    <a
                      href={grant.url}
                      rel="noreferrer noopener"
                      target="_blank"
                      className="work-button"
                    >
                      打开手机预览 <CaretRight aria-hidden />
                    </a>
                  </>
                ) : (
                  <>
                    <h3>用手机相机扫码</h3>
                    <p>
                      在浏览器打开阅读页，让手机显示核对数字。请勿分享二维码或数字。
                    </p>
                  </>
                )}
                <p className="quiet">五分钟内有效，只能配对一次。</p>
              </div>
            </div>
          )}
          <button
            type="button"
            className="text-link"
            disabled={action.disabled}
            onClick={() =>
              action.submit(
                () => journal.cancel(grant.id),
                () => done("已取消，原配对已失效。"),
              )
            }
          >
            取消本次配对
          </button>
        </>
      )}
      <ActionError error={action.error} recheck={reload} />
    </section>
  );
}
function Manager() {
  const { data, install, error, reload } = useRead("devices", journal.devices);
  const [selected, select] = useState<Device>();
  const [sharing, manage] = useState<Device>();
  const [message, notice] = useState("");
  const grant = data?.grant;
  const poll = usePolling(grant?.id ?? null, journal.devices, (fresh) => {
    if (!fresh.grant || fresh.grant.id !== grant?.id)
      notice("上次配对已结束，请核对下方的设备列表。");
    install(fresh);
    return !!fresh.grant && fresh.grant.id === grant?.id;
  });
  function done(msg: string) {
    select(undefined);
    manage(undefined);
    notice(msg);
    reload();
  }
  if (!data) return <ReadState error={error} reload={reload} />;
  return (
    <>
      <Heading
        title="手机访问"
        subtitle="扫码后在电脑上确认。每台手机都可以单独设置可见内容。"
      >
        <button className="outline-action" onClick={() => done("")}>
          <ArrowsClockwise size={18} aria-hidden />
          刷新状态
        </button>
      </Heading>
      <Result>{message}</Result>
      <PollNotice poll={poll} />
      <div className="work-cols">
        <div className="work-stack">
          <Pairing
            key={grant?.id ?? "empty"}
            data={data}
            done={done}
            reload={reload}
          />
          <section className="work-stack">
            <h2>我的设备</h2>
            {data.devices.length ? (
              <div className="work-list">
                {data.devices.map((device) => (
                  <div
                    className="work-row device-row device-managed"
                    key={device.id}
                  >
                    <span className="work-symbol">
                      <DeviceMobile aria-hidden size={21} />
                    </span>
                    <div className="row-text">
                      <div className="work-line">
                        <strong>{device.label}</strong>
                        <span
                          className={
                            "work-badge" +
                            (device.state === "active" ? "" : " plain")
                          }
                        >
                          {status[device.state]}
                        </span>
                      </div>
                      <div className="work-meta">
                        {stamp(device.created_at)} 配对
                      </div>
                      <div className="work-meta">
                        {device.revoked_at
                          ? stamp(device.revoked_at) + " 撤销"
                          : stamp(device.expires_at) + " 到期"}
                      </div>
                    </div>
                    {device.state === "active" && (
                      <div className="work-actions device-tools">
                        <button
                          type="button"
                          className="outline-action"
                          onClick={() => manage(device)}
                        >
                          可见内容
                        </button>
                        <button
                          type="button"
                          className="outline-action"
                          onClick={() => select(device)}
                        >
                          撤销
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <div className="empty-box">还没有已配对的设备。</div>
            )}
          </section>
        </div>
        <aside className="work-stack" aria-label="手机阅读说明">
          <section className="work-panel">
            <h2>配对之后</h2>
            <div className="source-guide">
              <DeviceMobile size={19} />
              <p>
                <strong>随身阅读</strong>
                新配对的手机默认只看公开资讯。研究和项目要先开启，再逐条确认。
              </p>
              <Laptop size={19} />
              <p>
                <strong>电脑保持运行</strong>
                电脑休眠或网络断开时，手机暂时读不到新内容。
              </p>
              <ShieldCheck size={19} />
              <p>
                <strong>只有阅读权限</strong>
                刷新只读取结果，无法改项目、授权来源或调用模型。
              </p>
              <Clock size={19} />
              <p>
                <strong>随时撤销</strong>
                手机联网核对后清空当前内容。丢失设备时请立即撤销。
              </p>
            </div>
            <Link prefetch={false} className="desk-cta" href="/briefs">
              查看每日简报 <CaretRight aria-hidden />
            </Link>
          </section>
        </aside>
      </div>
      {sharing &&
        data.devices.some(
          (d) => d.id === sharing.id && d.state === "active",
        ) && (
          <DeviceAccess
            key={sharing.id}
            device={sharing}
            refreshDevices={() => done("")}
            close={() => manage(undefined)}
          />
        )}
      {selected && (
        <Access
          device={selected}
          close={() => select(undefined)}
          done={() => done("已撤销该设备的阅读权限。")}
        />
      )}
    </>
  );
}
export function DevicesPage() {
  return (
    <Workspace section="devices">
      <Manager />
    </Workspace>
  );
}

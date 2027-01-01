"use client";
import { useState } from "react";
import { type DiscoveryView, type ScanLocation } from "@/lib/operations";
import { changeMetered } from "@/lib/billing";
import { places } from "@/lib/first-use";
import { sameLocations } from "@/lib/scan-locations";
import {
  discoverySettings,
  updateDiscovery,
  type ScopeDecision,
} from "@/lib/settings-discovery";
import { inputChange } from "@/lib/voice-input";
import { readVoice } from "@/lib/voice";
import { readDevices, readScope } from "@/lib/reading-access";
import { stamp } from "@/lib/calendar";
import type { Device } from "@/lib/journal";
import { useAction, useRead, useWorkspace } from "../use-work";
import { ActionNotice } from "../read-ui";
import { useInspectionVisibility } from "../reading-access";
import { VoiceSettings } from "../voice-settings";
import { MeteredCopy } from "../model-accounts";
import { ManageDevice } from "../device-policy";
import type { Services } from "./services";
import { Group, Icon, Pending, Pop, Row } from "./controls";
import s from "./settings.module.css";

type Notify = { report: (message: string) => void };
type Controls = Notify & { manage: () => void; services: Services };

function Locations({
  view,
  save,
  close,
  action,
  retry,
}: {
  view: DiscoveryView;
  save: (selected: ScanLocation[], operation: ScopeDecision) => void;
  close: () => void;
  action: ReturnType<typeof useAction>;
  retry: () => void;
}) {
  const [chosen, change] = useState<ScanLocation[]>(view.scan_locations);
  const dirty = !sameLocations(chosen, view.scan_locations);
  const enabled = view.scan_enabled;
  const disabled = action.disabled || !chosen.length;
  return (
    <div className={s.stack}>
      <h3>应用发现范围</h3>
      <p className={s.muted}>
        只检查所选位置的应用名称、图标和工具是否可用。读取应用中的资料需要另外确认。
      </p>
      {places.map((p) => (
        <label key={p.key}>
          <input
            type="checkbox"
            checked={chosen.includes(p.key)}
            disabled={action.disabled}
            onChange={(e) =>
              change(
                e.target.checked
                  ? [...chosen, p.key]
                  : chosen.filter((t) => t !== p.key),
              )
            }
          />
          {p.title}
        </label>
      ))}
      {enabled ? (
        <p>
          已开启启动时检查。
          {dirty
            ? "确认后立即按新范围检查。"
            : "关闭检查会保留已有来源和资料。"}
        </p>
      ) : (
        <p>
          目前未开启。只保存位置不会扫描。
          {dirty &&
            !!view.scanned_at &&
            "保存新范围会清除旧的发现清单，保留已接入的来源。"}
          开启后会立即检查，以后打开拾知时也会检查。
        </p>
      )}
      {!chosen.length && (
        <p role="alert">
          请至少选择一个位置。{enabled && "如需暂停，先还原选择再关闭检查。"}
        </p>
      )}
      <ActionNotice error={action.error} retry={retry} />
      <div className={s.footer}>
        <button
          type="button"
          className={s.link}
          onClick={close}
          disabled={action.busy}
        >
          取消
        </button>
        {enabled && (
          <button
            type="button"
            className={s.btn}
            disabled={action.disabled}
            onClick={() =>
              dirty ? change(view.scan_locations) : save(chosen, "stop")
            }
          >
            {dirty ? "还原选择" : "关闭检查"}
          </button>
        )}
        {!enabled && (
          <button
            type="button"
            className={s.btn}
            disabled={disabled || !dirty}
            onClick={() => save(chosen, "save")}
          >
            只保存位置
          </button>
        )}
        <button
          type="button"
          className={s.primary}
          disabled={disabled}
          onClick={() => save(chosen, "scan")}
        >
          {action.busy
            ? "请稍候…"
            : enabled
              ? dirty
                ? "应用并检查"
                : "重新检查"
              : "开启并检查"}
        </button>
      </div>
    </div>
  );
}

function LocationRow({ report }: Notify) {
  const inventory = useRead("settings:discovery", discoverySettings);
  const action = useAction();
  const [show, set] = useState(false);
  const cur = inventory.data;
  if (!cur) return <Pending error={inventory.error} retry={inventory.reload} />;
  function save(chosen: ScanLocation[], operation: ScopeDecision) {
    if (cur)
      void action.submit(
        () => updateDiscovery(cur, chosen, operation),
        (next) => {
          inventory.install(next);
          set(false);
          report(
            operation === "stop"
              ? "启动时检查已关闭。"
              : operation === "save"
                ? "已保存位置，检查仍关闭。"
                : (next.partial ? "部分位置未能检查，" : "") +
                  "发现 " +
                  next.apps.length +
                  " 个应用。未新增读取授权。",
          );
        },
      );
  }
  function toggle(open: boolean) {
    if (!action.busy) {
      if (!action.blocked) action.clear();
      set(open);
    }
  }
  const count = cur.scan_locations.length;
  return (
    <Row
      icon="laptop"
      title="应用发现范围"
      detail={
        cur.scan_enabled
          ? "仅识别所选位置的应用名称和图标。"
          : "启动时检查已关闭，已有来源保持不变。"
      }
      onClick={() => toggle(true)}
    >
      <Pop
        label="应用发现范围"
        value={count ? count + " 个位置" : "选择位置"}
        wide
        expanded={show}
        onExpanded={toggle}
      >
        {(close) => (
          <Locations
            view={cur}
            save={save}
            action={action}
            close={close}
            retry={() => {
              set(false);
              action.clear();
              inventory.reload();
            }}
          />
        )}
      </Pop>
    </Row>
  );
}

function BillingRow({
  services,
  report,
}: Pick<Controls, "services" | "report">) {
  const op = useAction();
  const [open, set] = useState(false);
  const config = services.cfg;
  const c = config.data;
  if (!c) return <Pending error={config.error} retry={config.reload} />;
  function show(v: boolean) {
    if (!op.busy) {
      if (!op.blocked) op.clear();
      set(v);
    }
  }
  return (
    <Row
      icon="shield"
      title="按量调用"
      detail="每次单独确认费用，不会自动充值。"
      onClick={() => show(true)}
    >
      <Pop
        label="按量调用授权"
        value={c.metered_allowed ? "逐次确认" : "未允许"}
        wide
        expanded={open}
        onExpanded={show}
      >
        {(close) => (
          <div className={s.stack}>
            <h3>
              {c.metered_allowed
                ? "撤销按量调用授权？"
                : "允许逐次确认按量调用？"}
            </h3>
            <MeteredCopy cfg={c} />
            <ActionNotice
              error={op.error}
              retry={() => {
                set(false);
                op.clear();
                services.refresh();
              }}
            />
            <div className={s.footer}>
              <button
                type="button"
                disabled={op.busy}
                className={s.btn}
                onClick={close}
              >
                取消
              </button>
              <button
                type="button"
                disabled={op.disabled}
                className={s.primary}
                onClick={() =>
                  void op.submit(
                    () => changeMetered(c),
                    (saved) => {
                      set(false);
                      config.install(saved);
                      services.models.reload();
                      services.qwen.reload();
                      services.input.reload();
                      window.dispatchEvent(new Event(inputChange));
                      report(
                        saved.metered_allowed
                          ? "已允许逐次确认，未发起调用。"
                          : "已撤销按量调用授权。",
                      );
                    },
                  )
                }
              >
                {op.busy
                  ? "正在保存…"
                  : c.metered_allowed
                    ? "确认撤销授权"
                    : "允许逐次确认"}
              </button>
            </div>
          </div>
        )}
      </Pop>
    </Row>
  );
}

export function PermissionGroup({ report, manage, services }: Controls) {
  const { discovery, demo } = useWorkspace();
  const voice = useRead("settings:voice", readVoice);
  const [record, show] = useState(false);
  const [saving, busy] = useState(false);
  return (
    <Group
      id="permissions"
      title="权限管理"
      tools={
        <button type="button" className={s.link} onClick={manage}>
          应用与工具授权 <Icon name="right" />
        </button>
      }
    >
      {discovery && !demo ? (
        <LocationRow report={report} />
      ) : (
        <Row
          title="应用发现范围"
          icon="laptop"
          detail="本次运行环境未开放应用检查。"
        >
          <span className={s.secondary}>不可用</span>
        </Row>
      )}
      {!voice.data ? (
        <Pending error={voice.error} retry={voice.reload} />
      ) : (
        <Row
          title="麦克风"
          icon="voice"
          detail="只在你主动开始语音输入时使用。"
          onClick={() => show(true)}
        >
          <Pop
            label="麦克风与语音输入"
            value={voice.data.enabled ? "拾知已允许" : "未允许"}
            wide
            expanded={record}
            onExpanded={(next) => {
              if (!saving) show(next);
            }}
          >
            {(close) => (
              <div className={s.stack}>
                <h3>麦克风与语音输入</h3>
                <VoiceSettings
                  inline
                  saving={busy}
                  close={close}
                  changed={(message) => {
                    show(false);
                    busy(false);
                    voice.reload();
                    services.refresh();
                    report(message);
                  }}
                />
              </div>
            )}
          </Pop>
        </Row>
      )}
      <Row
        title="外发伴读内容"
        icon="lock"
        detail="本机查找不发送问题、选文或历史。"
      >
        <Pop label="外发伴读内容的规则" value="不自动发送" tone="quiet" wide>
          {(close) => (
            <div className={s.stack}>
              <h3>外发前由你决定</h3>
              <p>
                默认在本机查找。选择外部模型后，点击发送或按回车即提交这次问题和显示的材料。语音转写在「模型与服务」中单独选择。
              </p>
              <button type="button" className={s.btn} onClick={close}>
                知道了
              </button>
            </div>
          )}
        </Pop>
      </Row>
      {!demo && <BillingRow services={services} report={report} />}
      <Row icon="folder" title="写回项目进度" detail="建议不会自动覆盖原记录。">
        <Pop label="写回项目进度的规则" value="逐项确认" wide tone="quiet">
          {(close) => (
            <div className={s.stack}>
              <h3>逐项确认</h3>
              <p>
                在项目详情里核对依据和原值后再采纳。进度与截止日分开确认，可以忽略建议。手机只读。
              </p>
              <button type="button" className={s.btn} onClick={close}>
                知道了
              </button>
            </div>
          )}
        </Pop>
      </Row>
    </Group>
  );
}

function DeviceScope({
  phone,
  closed,
  recheck,
}: {
  phone: Device;
  closed: boolean;
  recheck: () => void;
}) {
  const scope = useRead("settings:device:" + phone.id, (signal) =>
    readScope(phone.id, signal),
  );
  const data = scope.data;
  if (!data) return <Pending error={scope.error} retry={recheck} />;
  return (
    <div className={s.stack}>
      <h3>{phone.label} · 只读</h3>
      {closed && <p>当前手机入口未开启，以下为保存的授权。</p>}
      {data.legacy ? (
        <p>
          旧版授权。请在管理授权中核对原有摘要与进度范围。新版项目卡片为空不代表旧摘要中没有项目内容。
        </p>
      ) : (
        <>
          <p>公开资讯 · {data.publicNews ? "已允许" : "未允许"}</p>
          <p>
            研究摘要 ·{" "}
            {data.research
              ? "已核准 " +
                data.summaries.filter((i) => i.kind === "research").length +
                " 条"
              : "未允许"}
          </p>
          <p>
            项目资料 ·{" "}
            {data.projects
              ? "已核准 " +
                data.summaries.filter((i) => i.kind === "projects").length +
                " 条摘要、" +
                data.progress.length +
                " 项进度"
              : "未允许"}
          </p>
        </>
      )}
      <ManageDevice phone={phone} closed={closed} recheck={recheck} />
    </div>
  );
}

export function DeviceGroup({
  manage,
  pair,
}: {
  manage: () => void;
  pair: () => void;
}) {
  const { data, error, reload } = useRead("settings:devices", readDevices);
  const visible = useInspectionVisibility(reload);
  const disabled = data?.mode === "disabled";
  const { demo } = useWorkspace();
  return (
    <Group
      id="devices"
      title="手机与设备"
      tools={
        <button type="button" className={s.link} onClick={manage}>
          查看授权范围 <Icon name="right" />
        </button>
      }
    >
      {!visible ? (
        <div className={s.pending}>回到窗口时会重新核对设备。</div>
      ) : !data ? (
        <Pending error={error} retry={reload} />
      ) : (
        <>
          {data.devices.map((phone) => (
            <Row
              key={phone.id}
              icon="phone"
              title={phone.label}
              detail={
                "配对于 " +
                stamp(phone.created_at) +
                (phone.state === "active"
                  ? disabled
                    ? " · 入口未开启"
                    : " · 只读"
                  : "")
              }
            >
              {phone.state === "active" ? (
                <Pop label={phone.label + "可见范围"} value="可见范围" wide>
                  {() => (
                    <DeviceScope
                      phone={phone}
                      closed={!!disabled}
                      recheck={reload}
                    />
                  )}
                </Pop>
              ) : (
                <span className={s.secondary}>
                  {phone.state === "revoked" ? "已撤销" : "已过期"}
                </span>
              )}
            </Row>
          ))}
          <Row
            title="配对新设备"
            icon="plus"
            detail={
              disabled
                ? "手机入口未开启。配对前需先配置可信的 HTTPS 阅读入口。"
                : "配对前先核对设备和可见内容。"
            }
          >
            <button
              type="button"
              className={s.btn}
              disabled={demo}
              onClick={pair}
            >
              {disabled ? "查看条件" : "管理配对"}
            </button>
          </Row>
        </>
      )}
    </Group>
  );
}

"use client";

import { useState } from "react";
import { explain } from "@/lib/client";
import { endpoint } from "@/lib/settings-connection";
import {
  directoryDraft,
  editingService,
  newServiceId,
  serviceLimit,
  serviceName,
  matches,
  manualModels,
  matchesStored,
  readDirectory,
  storeService,
  type Connection,
  type HubService,
  type Manual,
  type ModelCatalog,
  type ModelHub,
  type ServiceId,
} from "@/lib/model-hub";
import { Modal } from "../dialog";
import { useAction, useDirty } from "../use-work";
import { Icon, Row, Toggle } from "./controls";
import { ManualEditor, ModelDirectory } from "./model-catalog";
import { LegacyQwen } from "./legacy-qwen";
import { taskCopy } from "./model-labels";
import s from "./settings.module.css";
import v from "./services.module.css";

type Props = {
  hub: ModelHub;
  initial?: ServiceId | "qwen";
  legacyVoice?: boolean;
  close: () => void;
  models: () => void;
  install: (next: ModelHub, message: string) => void;
  reload: () => void;
};

export function ApiDialog({
  hub,
  initial,
  legacyVoice = hub.services.some((item) => !item.id.startsWith("s_")),
  close,
  models,
  install,
  reload,
}: Props) {
  const [id, edit] = useState(initial);
  const [status, say] = useState("");
  const [filter, find] = useState("");
  if (id) {
    const back = () => (initial ? close() : edit(undefined));
    const done = (next: ModelHub, message: string) => {
      install(next, message);
      say(message);
      find("");
      back();
    };
    if (id === "qwen")
      return <LegacyQwen hub={hub} close={back} done={done} reload={reload} />;
    return (
      <ServiceEditor
        key={id}
        hub={hub}
        service={editingService(hub, id)}
        another={() => edit(newServiceId())}
        close={back}
        reload={reload}
        done={done}
      />
    );
  }
  const full = hub.services.length >= serviceLimit;
  const rows = hub.services.filter((item) =>
    matches(filter, serviceName(hub, item.id), item.base_url),
  );
  return (
    <Modal title="API 配置" variant={v.modal + " " + v.api} onClose={close}>
      <div className={v.lead}>
        <span>支持 OpenAI 兼容接口。每个地址和账号可单独配置。</span>
        {hub.services.length > 1 && (
          <span className={v.total}>
            已启用 {hub.services.filter((s) => s.enabled).length} 项
          </span>
        )}
      </div>
      {hub.services.length > 5 && (
        <label className={v.search}>
          <Icon name="search" />
          <input
            type="search"
            aria-label="搜索接口"
            maxLength={160}
            autoComplete="off"
            placeholder="搜索名称或接口地址"
            value={filter}
            onChange={(e) => find(e.target.value)}
          />
        </label>
      )}
      <div className={s.card + " " + v.providers}>
        {!hub.services.length ? (
          <div className={v.empty}>还没有添加接口</div>
        ) : !rows.length ? (
          <div className={v.empty}>没有匹配的接口。</div>
        ) : (
          rows.map((item) => {
            const name = serviceName(hub, item.id);
            return (
              <Row
                key={item.id}
                icon="link"
                title={
                  <span className={v.alias} title={name}>
                    {name}
                  </span>
                }
                detail={
                  <span className={v.alias} title={item.base_url}>
                    {item.base_url.replace(/^https:\/\//i, "")}&#x3000;·&#x3000;
                    {item.models.length
                      ? item.models.length + " 个模型"
                      : "尚未读取目录"}
                  </span>
                }
                onClick={() => edit(item.id)}
              >
                <span className={v.serviceState} data-enabled={item.enabled}>
                  {item.enabled ? "已启用" : "已停用"}
                </span>
                <button
                  type="button"
                  className={s.btn}
                  onClick={() => edit(item.id)}
                  aria-label={"管理" + name}
                >
                  管理
                </button>
              </Row>
            );
          })
        )}
        <button
          type="button"
          disabled={full}
          aria-label="添加 OpenAI 兼容接口"
          className={v.addConnection}
          onClick={() => edit(newServiceId())}
        >
          <Icon name="plus" />
          <span>
            {full ? "最多保存 " + serviceLimit + " 个接口" : "添加接口"}
            <small>
              {full ? "可先移除不用的接口" : "填写 API 地址和 API Key"}
            </small>
          </span>
          <Icon name="right" />
        </button>
      </div>
      <div className={v.note}>
        <span role="status">
          {status || "密钥仅保存在本机。停用接口只影响使用它的模型。"}
        </span>
        {legacyVoice && (
          <button type="button" className={s.link} onClick={() => edit("qwen")}>
            管理原千问语音
          </button>
        )}
      </div>
      <div className={s.footer + " " + v.footer}>
        <button type="button" className={s.link} onClick={models}>
          按用途选择模型
        </button>
        <button type="button" className={s.primary} onClick={close}>
          完成
        </button>
      </div>
    </Modal>
  );
}

// Edits and catalog tickets belong to one connection only and disappear on cancel.
function ServiceEditor({
  hub,
  another,
  service,
  close,
  done,
  reload,
}: {
  hub: ModelHub;
  service: HubService;
  another: () => void;
  close: () => void;
  done: (next: ModelHub, message: string) => void;
  reload: () => void;
}) {
  const { id } = service;
  const existing = hub.services.some((item) => item.id === id);
  const name = existing ? serviceName(hub, id) : "OpenAI 兼容接口";
  const initialName =
    service.name.length <= 48 &&
    service.name !==
      (service.base_url && URL.canParse(service.base_url)
        ? new URL(service.base_url).hostname
        : "")
      ? service.name
      : "";
  const [draft, set] = useState<Connection>({
    name: initialName,
    base_url: service.base_url,
    api_key: "",
    enabled: service.enabled,
  });
  const [listing, update] = useState<ModelCatalog>();
  const [manual, replace] = useState<Manual[]>(() => manualModels(service));
  const [editing, add] = useState(false);
  const [onlyVoice, filterVoice] = useState(false);
  const [view, inspect] = useState(false);
  const [clearing, remove] = useState(false);
  const [reason, say] = useState("");
  const reading = useAction();
  const saving = useAction();
  const busy = reading.busy || saving.busy;
  const stale = saving.blocked || reading.blocked;
  const locked = busy || stale || clearing;
  const matching = matchesStored(service, draft);
  const fresh = !!draft.api_key || !matching;
  const permission = matching || !!draft.api_key;
  const changed =
    endpoint(draft.base_url) !== service.base_url || !!draft.api_key;
  const manualChanged =
    JSON.stringify(manual) !== JSON.stringify(manualModels(service));
  const dirty =
    changed ||
    draft.name !== initialName ||
    draft.enabled !== service.enabled ||
    !!listing ||
    manualChanged;
  const canLeave = useDirty(dirty || busy);
  const unchanged = existing && !dirty && !clearing && !busy && !stale;
  const original = fresh ? [] : service.models;
  const records = listing?.models ?? original;
  const entries = directoryDraft(records, manual, original);
  const visible = [...entries.values()].filter(
    (m) =>
      !onlyVoice ||
      m.tasks.some((t) => t === "voice_input" || t === "voice_output"),
  );
  const impacted = hub.tasks
    .filter((row) => row.service === id)
    .map((row) => taskCopy[row.task].label);
  const alert = saving.error?.message || reading.error?.message || reason;
  const clearNotice = () => {
    if (!stale) {
      saving.clear();
      reading.clear();
    }
    say("");
  };
  function change(values: Partial<Connection>) {
    clearNotice();
    if (values.name !== undefined && listing) {
      update(undefined);
      say("接口名称已改变，请重新读取模型。");
    }
    if (values.base_url !== undefined || values.api_key !== undefined) {
      update(undefined);
      add(false);
      filterVoice(false);
      if (values.base_url !== undefined) {
        values.api_key = "";
        replace([]);
      }
    }
    set({ ...draft, ...values });
  }
  function load() {
    if (locked) return;
    clearNotice();
    void reading.submit(
      async () => {
        try {
          return await readDirectory(hub, id, draft);
        } catch (error) {
          // A failed directory read is safe to retry explicitly. It never invokes a
          // model or modifies the saved service. Session and stale errors still block.
          const failure = explain(error);
          if (
            failure.unauthorized ||
            ["stale", "stale_version", "stale_preview"].includes(failure.code)
          )
            throw failure;
          return failure.message;
        }
      },
      (result) => {
        if (typeof result === "string") say(result);
        else {
          update(result);
          add(false);
          filterVoice(false);
          say("");
        }
      },
    );
  }
  function save() {
    if (busy || stale) return;
    clearNotice();
    if (
      !clearing &&
      (fresh ||
        (!service.enabled && draft.enabled && !service.models.length)) &&
      !listing &&
      !manual.length
    ) {
      say(
        !permission
          ? "请填写 API 地址和对应的 API Key。"
          : "请先读取模型，或手动补录一个模型 ID。",
      );
      return;
    }
    void saving.submit(
      () =>
        storeService(hub, {
          id,
          draft,
          listing,
          clear: clearing,
          manual: manualChanged || !!listing || fresh ? manual : undefined,
        }),
      (next) => {
        const reverted =
          impacted.length &&
          next.tasks.some(
            (t) =>
              t.service === "local" &&
              hub.tasks.some(
                (prior) => prior.task === t.task && prior.service === id,
              ),
          );
        done(
          next,
          (clearing ? name : serviceName(next, id)) +
            (clearing
              ? "的配置已移除。"
              : draft.enabled
                ? "已启用。"
                : "已停用。") +
            (reverted ? "受影响的任务已切回本机。" : ""),
        );
      },
    );
  }
  if (view)
    return (
      <ModelDirectory
        name={name}
        models={[...entries.values()]}
        back={() => inspect(false)}
      />
    );
  const dismiss = () => {
    if (!busy) {
      if (clearing) remove(false);
      else close();
    }
  };
  return (
    <Modal
      title={name}
      variant={v.modal + " " + v.api + " " + v.editor}
      onClose={dismiss}
    >
      <div className={v.lead}>填写服务提供的地址和密钥，无需选择厂商。</div>
      <div className={v.field}>
        <label htmlFor="connection-address">
          API 地址 <small>填写 HTTPS 基础地址，保留 /v1 等路径</small>
        </label>
        <div className={v.fieldBox}>
          <input
            id="connection-address"
            data-initial=""
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={384}
            type="url"
            disabled={locked}
            placeholder="https://你的接口地址/v1"
            value={draft.base_url}
            onChange={(e) => change({ base_url: e.target.value })}
          />
        </div>
      </div>
      <div className={v.field}>
        <label htmlFor="connection-secret">API Key</label>
        <div className={v.fieldBox}>
          <input
            id="connection-secret"
            type="password"
            disabled={locked}
            maxLength={1024}
            autoCapitalize="none"
            autoComplete="new-password"
            spellCheck={false}
            value={draft.api_key}
            placeholder={
              matching
                ? "已保存 · 更换地址需重新填写"
                : "填入这个接口的 API Key"
            }
            onChange={(e) => change({ api_key: e.target.value.trim() })}
          />
        </div>
      </div>
      <div className={v.field}>
        <label htmlFor="connection-name">
          接口名称&#x3000;<small>选填</small>
        </label>
        <div className={v.fieldBox}>
          <input
            id="connection-name"
            autoComplete="off"
            spellCheck={false}
            disabled={locked}
            maxLength={48}
            placeholder="留空时显示域名"
            value={draft.name}
            onChange={(e) => change({ name: e.target.value })}
          />
        </div>
      </div>
      <div className={v.catalogActions}>
        <button
          type="button"
          className={s.primary}
          onClick={load}
          disabled={locked || !draft.base_url.trim() || !permission}
        >
          {reading.busy
            ? "正在读取…"
            : entries.size || reason
              ? "重新读取"
              : "读取模型"}
        </button>
        <button
          type="button"
          className={s.link}
          disabled={locked}
          aria-expanded={editing}
          title="手动添加模型 ID 和适用用途"
          onClick={() => add(!editing)}
        >
          {editing ? "收起补录" : "手动补录"}
        </button>
        {!!entries.size && (
          <button
            type="button"
            className={s.link}
            disabled={locked}
            onClick={() => inspect(true)}
          >
            查看目录
          </button>
        )}
      </div>
      <div className={v.catalogBox}>
        {!editing &&
          (alert && !saving.error ? (
            <div role="alert" className={v.unsuccessful}>
              <strong>{alert}</strong>
              <small>已有配置未改变。</small>
            </div>
          ) : entries.size ? (
            <>
              <div className={v.catalogActions}>
                <strong role="status">
                  {onlyVoice
                    ? "语音候选 " + visible.length + " 个"
                    : "共 " + entries.size + " 个模型"}
                </strong>
                <button
                  type="button"
                  className={s.link}
                  aria-pressed={onlyVoice}
                  onClick={() => filterVoice(!onlyVoice)}
                >
                  {onlyVoice ? "显示全部" : "筛选语音"}
                </button>
              </div>
              <small className={v.catalogPreview}>
                {visible.length
                  ? visible
                      .slice(0, 8)
                      .map((m) => m.id)
                      .join("　·　") + (visible.length > 8 ? "　…" : "")
                  : "暂未识别语音用途，可根据接口文档手动补录。"}
              </small>
            </>
          ) : (
            <>
              <strong>只向你填写的地址读取模型列表。</strong>
              <small>
                不会发送问题、文件或历史记录。没有目录时可手动添加模型。
              </small>
            </>
          ))}
        {editing && (
          <ManualEditor
            manual={manual}
            disabled={locked}
            validate={({ id, task }) => {
              if (
                (draft.api_key && id.includes(draft.api_key)) ||
                /^sk-[a-z0-9_-]{8,}/i.test(id)
              )
                return "密钥只能填写在上方的密码框。";
              const existing = entries.get(id);
              if (existing?.tasks.includes(task)) return "已包含该模型和用途。";
              return "";
            }}
            update={(items) => {
              clearNotice();
              replace(items);
            }}
          />
        )}
      </div>
      <div className={v.enable}>
        <div>
          <strong>启用此接口</strong>
          <small>
            {service.enabled
              ? "停用后，使用它的任务会回到本机。"
              : "启用后可以验证模型。保存接口不会自动切换偏好。"}
          </small>
        </div>
        <Toggle
          label="启用此接口"
          disabled={locked}
          on={draft.enabled}
          change={() => change({ enabled: !draft.enabled })}
        />
      </div>
      {(saving.error ||
        stale ||
        clearing ||
        (editing && alert) ||
        (impacted.length > 0 && (changed || !draft.enabled))) && (
        <div
          className={v.notice}
          data-error={!!alert || clearing}
          role={alert ? "alert" : "status"}
        >
          <Icon name={alert || clearing ? "alert" : "shield"} />
          <span>
            {alert ||
              (clearing
                ? "移除后会清除本机保存的密钥、目录和相关模型选择。"
                : "请重新核对受影响的用途 · " + impacted.join("、"))}
          </span>
          {stale && (
            <button
              type="button"
              className={s.link}
              onClick={() => {
                if (canLeave()) reload();
              }}
            >
              重新载入
            </button>
          )}
        </div>
      )}
      <div className={s.footer + " " + v.footer}>
        {!clearing &&
          (existing ? (
            <button
              type="button"
              className={v.remove}
              disabled={locked}
              onClick={() => {
                clearNotice();
                remove(true);
              }}
            >
              移除接口
            </button>
          ) : (
            <small>仅保存在本机</small>
          ))}
        {unchanged ? (
          <>
            {hub.services.length < serviceLimit && (
              <button type="button" className={s.link} onClick={another}>
                添加另一个接口
              </button>
            )}
            <button type="button" className={s.primary} onClick={dismiss}>
              完成
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              className={s.btn}
              disabled={busy}
              onClick={dismiss}
            >
              {clearing ? "保留接口" : "取消"}
            </button>
            <button
              type="button"
              className={s.primary}
              data-danger={clearing}
              disabled={
                busy ||
                stale ||
                (!clearing &&
                  (!dirty ||
                    !permission ||
                    !draft.base_url.trim() ||
                    (fresh && !listing && !manual.length)))
              }
              onClick={save}
            >
              {saving.busy ? "正在保存…" : clearing ? "确认移除" : "保存接口"}
            </button>
          </>
        )}
      </div>
    </Modal>
  );
}

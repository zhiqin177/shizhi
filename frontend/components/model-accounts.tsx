import { useRef, useState } from "react";
import { type Account, type Settings, settings, write } from "@/lib/operations";
import { providers } from "@/lib/model";
import { stamp } from "@/lib/today";
import { Modal } from "./dialog";
import { Confirm, ActionError } from "./work";
import { useAction, useDirty, useWorkspace } from "./use-work";
import { Key, NotePencil } from "./icons";

const states = {
  available: "可用",
  exhausted: "额度用尽",
  metered: "按量余额",
  missing: "未安装",
  signed_out: "未登录",
  unknown: "未能核实",
  other_auth: "其他登录方式",
};
function interval(minutes: number) {
  if (minutes % 1440 === 0) return minutes / 1440 + " 天";
  return minutes % 60 === 0 ? minutes / 60 + " 小时" : minutes + " 分钟";
}
export function AccountInfo({ account }: { account: Account & { provider: "chatgpt" | "deepseek" } }) {
  const { state, windows, wallets, provider } = account;
  const verified = state === "available" || state === "metered";
  return (
    <div className="account-result">
      <div className="work-line">
        <strong>{providers[provider]}</strong>
        <span className={"work-badge" + (verified ? "" : " warm")}>{states[state]}</span>
        {account.plan && (
          <span className="quiet">{account.plan === "prepaid" ? "预付余额" : account.plan}</span>
        )}
      </div>
      <p>{account.detail}</p>
      <div className="work-meta">
        <span>{account.installed ? "已安装" : "未安装"}</span>
        <span>
          {account.authenticated === null
            ? "登录状态未知"
            : account.authenticated
              ? "已登录"
              : "未登录"}
        </span>
        {account.version && <span>{account.version}</span>}
        {account.model && <span>{account.model}</span>}
      </div>
      {windows.map((w, i) => (
        <div className="quota" key={i}>
          <div>
            {interval(w.minutes)}窗口 · 已用 {w.used_percent}%
          </div>
          <progress value={w.used_percent} max={100} aria-label={interval(w.minutes) + "用量"} />
          <small>{w.resets_at ? stamp(w.resets_at * 1000) + " 重置" : "重置时间未提供"}</small>
        </div>
      ))}
      {wallets.map((w, i) => (
        <div className="work-meta" key={i}>
          {w.kind === "bonus" ? "赠送" : "充值"}余额 · {w.currency} {w.balance}
        </div>
      ))}
      <div className="work-proof">核对于 {stamp(Date.parse(account.checked_at))}</div>
    </div>
  );
}

type SettingsProps = { cfg: Settings; done: (data: Settings, message: string) => void };
function ApiEdit({ cfg, done, close }: SettingsProps & { close: () => void }) {
  const [url, address] = useState(cfg.base_url);
  const [model, name] = useState(cfg.model);
  const [provided, set] = useState(false);
  const [enabled, change] = useState(cfg.enabled);
  const key = useRef<HTMLInputElement>(null);
  const op = useAction();
  const different = url.trim() !== cfg.base_url;
  const required = different || !cfg.has_key;
  const badAddress = !!url && (!url.startsWith("https://") || /[\s@?#%\\]/.test(url));
  const badName = !!model && !/^[a-zA-Z0-9][a-zA-Z0-9._:/@+-]{0,127}$/.test(model);
  const dirty = different || model.trim() !== cfg.model || provided || enabled !== cfg.enabled;
  const discard = useDirty(dirty && !op.busy);
  function resetKey() {
    if (key.current) key.current.value = "";
    set(false);
  }
  function cancel() {
    if (!op.busy && discard()) {
      resetKey();
      close();
    }
  }
  function save() {
    if (badAddress || badName || !dirty || op.disabled || !key.current) return;
    const entered = key.current.value;
    resetKey();
    void op.submit(
      () =>
        write("settings/api", settings, "PUT", {
          revision: cfg.revision,
          base_url: url.trim(),
          model: model.trim(),
          enabled,
          ...(entered && { api_key: entered }),
        }),
      (s) => done(s, s.enabled ? "已保存并启用接口。尚未发送测试或材料。" : "已保存，接口保持关闭。"),
    );
  }
  return (
    <Modal title="配置自填 API" onClose={cancel} variant="work-dialog">
      <form
        autoComplete="off"
        className="work-stack"
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
      >
        <label className="work-field">
          接口基础地址
          <input
            disabled={op.busy}
            type="url"
            data-initial
            required
            autoComplete="off"
            spellCheck={false}
            placeholder="https://api.example.com/v1"
            value={url}
            maxLength={384}
            onChange={(e) => {
              address(e.target.value);
              resetKey();
            }}
          />
          {badAddress && (
            <span className="error-line" role="alert">
              请填写完整的 HTTPS 地址，去掉账号、空格和查询参数。
            </span>
          )}
          <small>
            填写 OpenAI 兼容服务的公开 HTTPS 地址，拾知会追加 /chat/completions。换址须重新输入密钥。
          </small>
        </label>
        <label className="work-field">
          模型名称
          <input
            disabled={op.busy}
            type="text"
            required
            spellCheck={false}
            autoComplete="off"
            value={model}
            maxLength={128}
            placeholder="填写服务商提供的模型名"
            onChange={(e) => name(e.target.value)}
          />
          <small>最多 128 个字符，以英文字母或数字开头。</small>
          {badName && (
            <span className="error-line" role="alert">
              请核对模型标识，去掉空格及不支持的字符。
            </span>
          )}
        </label>
        <label className="work-field">
          API 密钥
          <input
            disabled={op.busy}
            ref={key}
            type="password"
            autoComplete="new-password"
            spellCheck={false}
            required={required}
            minLength={5}
            maxLength={1024}
            placeholder={required ? "输入新的密钥" : "已有密钥，留空沿用"}
            onChange={(e) => set(!!e.target.value)}
          />
          <small>5 至 1024 个字符，仅保存在本机服务。提交后清空输入框，不会从服务取回密钥。</small>
        </label>
        <label className="work-check">
          <input
            disabled={op.busy}
            type="checkbox"
            checked={enabled}
            onChange={(e) => change(e.target.checked)}
          />
          <span>
            启用此接口<small>保存不会发起连接测试。按量调用需要单独授权。</small>
          </span>
        </label>
        <ActionError error={op.error} />
        <div className="work-actions end">
          <button type="button" className="outline-action" disabled={op.busy} onClick={cancel}>
            取消
          </button>
          <button
            className="work-button"
            type="submit"
            disabled={
              op.disabled ||
              badAddress ||
              badName ||
              !dirty ||
              (required && !provided) ||
              !url.trim() ||
              !model.trim()
            }
          >
            {op.busy ? "正在保存…" : enabled ? "保存并启用" : "保存配置"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function ApiSettings({ cfg, done }: SettingsProps) {
  const { demo } = useWorkspace();
  const [dialog, show] = useState<"edit" | "clear">();
  const op = useAction();
  function finish(s: Settings, msg: string) {
    show(undefined);
    done(s, msg);
  }
  return (
    <section className="work-panel api-settings">
      <h2>
        <Key size={19} />
        自填 API
      </h2>
      <p>可以独立配置自己的 OpenAI 兼容接口。仅保存配置不会调用模型。</p>
      <dl className="model-facts">
        <div>
          <dt>状态</dt>
          <dd>{cfg.enabled ? "已启用" : "未启用"}</dd>
        </div>
        {cfg.base_url && (
          <div>
            <dt>地址</dt>
            <dd>{cfg.base_url}</dd>
          </div>
        )}
        {cfg.model && (
          <div>
            <dt>模型</dt>
            <dd>{cfg.model}</dd>
          </div>
        )}
        <div>
          <dt>密钥</dt>
          <dd>{cfg.has_key ? "已保存" : "未设置"}</dd>
        </div>
        <div>
          <dt>按量费用</dt>
          <dd>{cfg.metered_allowed ? "逐次确认" : "未授权"}</dd>
        </div>
      </dl>
      {!demo && (
        <div className="work-actions">
          <button className="outline-action" onClick={() => show("edit")}>
            <NotePencil size={17} />
            {cfg.has_key ? "编辑接口" : "配置接口"}
          </button>
          {(cfg.has_key || cfg.base_url || cfg.model) && (
            <button className="text-link danger-link" onClick={() => show("clear")}>
              清空配置
            </button>
          )}
        </div>
      )}
      {dialog === "edit" && <ApiEdit cfg={cfg} done={finish} close={() => show(undefined)} />}
      {dialog === "clear" && (
        <Confirm
          title="清空自填 API"
          action="确认清空"
          danger
          {...op}
          close={() => show(undefined)}
          submit={() =>
            void op.submit(
              () =>
                write("settings/api", settings, "DELETE", { revision: cfg.revision, confirm: true }),
              (s) => finish(s, "已清空地址、模型和本机保存的密钥。"),
            )
          }
        >
          <p>
            将删除拾知保存的地址、模型和密钥，之前的待发送预览会失效。已发送的请求无法撤回，也不会取消服务商账户。
          </p>
        </Confirm>
      )}
    </section>
  );
}

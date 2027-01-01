"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import {
  accounts,
  byId,
  examples,
  isMetered,
  pending,
  read,
  settings,
  task,
  tasks,
  write,
  type Category,
  type Settings,
  type Task,
} from "@/lib/operations";
import {
  categories,
  categoryNames,
  descriptions,
  preview,
  providers,
  sameSet,
  serviceState,
  useExpiredPreview,
} from "@/lib/model";
import { stamp } from "@/lib/today";
import { useAction, usePolling, useRead, useWorkspace } from "./use-work";
import {
  ActionError,
  Heading,
  PollNotice,
  ReadState,
  Result,
  Workspace,
} from "./work";
import { Steps, modelSteps } from "./steps";
import { AccountInfo, ApiSettings } from "./model-accounts";
import { TextModelPreference } from "./model-preference";
import {
  ArrowRight,
  CaretRight,
  ClockCounterClockwise,
  Laptop,
  ShieldCheck,
} from "./icons";

const tabs = {
  materials: "选择材料",
  accounts: "账号与接口",
  history: "近期任务",
};
type Tab = keyof typeof tabs;
type Provider = Task["provider"];
function JobRow({ initial }: { initial: Task }) {
  const [job, set] = useState(initial);
  const expired = useExpiredPreview(job);
  const poll = usePolling(
    pending(job.state) ? job.id : null,
    (s) => byId("jobs", job.id, task, s),
    (next) => {
      set(next);
      return pending(next.state);
    },
  );
  return (
    <div className="model-row">
      <Link
        prefetch={false}
        className="work-row"
        href={"/models/jobs/" + job.id}
      >
        <span className="work-symbol">
          <ClockCounterClockwise size={20} aria-hidden />
        </span>
        <div className="row-text">
          <strong>{job.label}</strong>
          <div className="work-meta">
            {providers[job.provider]} · {stamp(job.created_at)} ·{" "}
            {job.materials.length} 条材料
          </div>
        </div>
        <span
          className={
            "work-badge" +
            (expired || job.error || job.usage.structure === "omissions"
              ? " warm"
              : "")
          }
        >
          {expired ? "预览已失效" : serviceState(job)}
        </span>
        <CaretRight size={16} aria-hidden />
      </Link>
      <PollNotice poll={poll} />
    </div>
  );
}
export function ModelTasks({ embedded = false }: { embedded?: boolean } = {}) {
  const [localTab, setLocalTab] = useState<Tab>("accounts");
  const params = useSearchParams();
  const tab = embedded
    ? localTab
    : params.get("tab") === "accounts"
      ? "accounts"
      : params.get("tab") === "history"
        ? "history"
        : "materials";
  const { demo } = useWorkspace();
  const { data, error, reload, install } = useRead("models", (s) =>
    Promise.all([
      read("settings", settings, s),
      read("materials", examples, s),
      read("jobs", tasks, s),
    ]),
  );
  const [selected, select] = useState<Category[]>([]);
  const [provider, choose] = useState<Provider>("local");
  const [chosenPreference, bindPreference] = useState<number>();
  function selectProvider(value: Provider, version?: number) {
    choose(value);
    bindPreference(version);
  }
  const [service, connection] = useState<Exclude<Provider, "local">>("chatgpt");
  const [info, saveInfo] = useState<ReturnType<typeof accounts.parse>>();
  const [message, notify] = useState("");
  const [opening, go] = useState(false);
  const probe = useAction(),
    op = useAction();
  if (!data) return <ReadState error={error} reload={reload} />;
  const [cfg, items, list] = data;
  const meter = isMetered(provider);
  const choices = categories.filter((c) => selected.includes(c));
  const stored = list.jobs.find(
    (j) =>
      j.state === "local" &&
      j.provider === "local" &&
      j.label.endsWith("本机预览") &&
      sameSet(j.categories, choices),
  );
  const locked = op.busy || opening || probe.busy;
  function change(value: Tab) {
    if (locked) return;
    notify("");
    if (!op.blocked) op.clear();
    if (embedded) return setLocalTab(value);
    history.replaceState(null, "", "/models?tab=" + value);
  }
  function open(id: string) {
    go(true);
    location.assign("/models/jobs/" + id);
  }
  function create(target: Provider, purpose: Task["purpose"]) {
    if (locked) return;
    if (demo) {
      if (stored && purpose === "summary") open(stored.id);
      return;
    }
    const kinds = purpose === "summary" ? choices : [];
    if (purpose === "summary" && !kinds.length) return;
    void op.submit(
      () =>
        preview(
          target,
          kinds,
          purpose,
          purpose === "summary" ? chosenPreference : undefined,
        ),
      (job) => open(job.id),
    );
  }
  function saved(next: Settings, msg: string) {
    if (
      next.revision !== cfg.revision &&
      list.jobs.some((j) => j.state === "waiting")
    )
      reload();
    else install([next, items, list]);
    notify(msg);
  }
  const check = (
    <>
      <button
        className="outline-action"
        disabled={locked || probe.blocked}
        onClick={() =>
          void probe.submit(
            () => write("providers/check", accounts, "POST", {}),
            (r) => saveInfo(r),
          )
        }
      >
        {probe.busy ? "正在核对…" : info ? "重新检查本机账号" : "检查本机账号"}
      </button>
      <ActionError error={probe.error} />
    </>
  );
  return (
    <>
      <Heading
        title="模型任务与账号"
        subtitle={
          demo
            ? "虚构体验只读预先保存的本机摘录，不检查账号、不发送材料。"
            : "日常整理在本机完成。这里仅用预置的虚构样例核对发送范围，不读取你的私人资料。"
        }
      />
      <div
        className="work-tabs model-tabs"
        role="group"
        aria-label="模型与授权页面"
      >
        {(Object.keys(tabs) as Tab[]).map((k) => (
          <button
            key={k}
            onClick={() => change(k)}
            aria-pressed={tab === k}
            disabled={locked}
          >
            {tabs[k]}
            {k === "history" && <small>{list.jobs.length}</small>}
          </button>
        ))}
      </div>
      <Result>{message}</Result>
      <ActionError error={op.error} />
      {tab === "materials" && (
        <div className="work-cols">
          <section className="material-choice">
            <Steps
              steps={
                provider === "local" ? ["选材料", "看本机摘录"] : modelSteps
              }
              current={0}
              label="本次处理步骤"
            />
            <h2>这次允许使用哪些材料？</h2>
            <p className="work-description">
              三类独立选择。全部关闭时，材料不会离开本机。
            </p>
            <div className="work-list category-choices">
              {categories.map((key) => {
                const chosen = selected.includes(key);
                return (
                  <label className="work-check" key={key}>
                    <input
                      type="checkbox"
                      checked={chosen}
                      aria-label={categoryNames[key]}
                      disabled={locked}
                      onChange={(e) =>
                        select(
                          e.target.checked
                            ? [...selected, key]
                            : selected.filter((k) => k !== key),
                        )
                      }
                    />
                    <span>
                      {categoryNames[key]}
                      <small>{descriptions[key]}</small>
                    </span>
                    <span className={"work-badge" + (chosen ? "" : " plain")}>
                      {chosen ? "已选择" : "不使用"}
                    </span>
                  </label>
                );
              })}
            </div>
            <div className="material-selection">
              <span>
                {provider === "local"
                  ? "留在本机"
                  : "预览目标 · " + providers[provider]}
              </span>
              {!!choices.length && (
                <button
                  type="button"
                  className="text-link"
                  disabled={locked}
                  onClick={() => select([])}
                >
                  清空选择
                </button>
              )}
            </div>
            <div className="work-actions">
              <button
                className="work-button"
                disabled={
                  locked || op.blocked || !choices.length || (demo && !stored)
                }
                onClick={() => create(provider, "summary")}
              >
                {locked
                  ? "请稍候…"
                  : provider === "local"
                    ? "查看本机摘录"
                    : "核对发送内容"}
                <ArrowRight size={17} aria-hidden />
              </button>
              {provider !== "local" && (
                <button
                  className="outline-action"
                  disabled={locked || op.blocked || !choices.length}
                  onClick={() => create("local", "summary")}
                >
                  只看本机摘录
                </button>
              )}
            </div>
            <div className="work-line quiet material-info" role="status">
              <ShieldCheck size={17} />
              {choices.length
                ? demo && !stored
                  ? "这个组合没有预存摘录。体验版只能打开已有结果，可在近期任务中查看。"
                  : "已选 " +
                    choices.length +
                    " 类，" +
                    (provider === "local"
                      ? "只在本机查看。"
                      : "下一步先预览，不会立即发送。")
                : "未选择材料，当前不会发起任何调用。"}
            </div>
            <details className="examples">
              <summary>查看 {items.length} 条虚构样例的范围</summary>
              {items.map((item) => (
                <div key={item.id}>
                  <strong>
                    {item.id} · {item.title}
                  </strong>
                  <small>
                    {categoryNames[item.category]} · {item.note}
                  </small>
                </div>
              ))}
            </details>
          </section>
          <aside className="work-stack" aria-label="授权范围">
            <section className="work-panel">
              <h2>授权范围</h2>
              {demo ? (
                <div className="work-line local-only">
                  <Laptop size={18} />
                  仅本机
                </div>
              ) : (
                <label className="work-field model-select">
                  本次处理方式
                  <select
                    value={provider}
                    disabled={locked}
                    onChange={(e) => selectProvider(e.target.value as Provider)}
                  >
                    <option value="local">仅本机</option>
                    <option value="chatgpt">ChatGPT · 已有订阅</option>
                    <option value="deepseek">DeepSeek · 按量</option>
                    <option value="api">自填 API · 按量</option>
                  </select>
                </label>
              )}
              {!demo && (
                <TextModelPreference
                  cfg={cfg}
                  provider={provider}
                  choose={selectProvider}
                  applied={chosenPreference}
                  locked={locked || op.blocked}
                />
              )}
              <dl className="model-facts">
                <div>
                  <dt>费用</dt>
                  <dd>
                    {provider === "local"
                      ? "无模型费用"
                      : meter
                        ? cfg.metered_allowed
                          ? "按量，逐次确认"
                          : "按量未授权"
                        : "仅已有订阅额度"}
                  </dd>
                </div>
                <div>
                  <dt>有效期</dt>
                  <dd>{provider === "local" ? "不外发" : "仅本次，30 分钟"}</dd>
                </div>
              </dl>
              {provider === "api" && (
                <p>
                  {cfg.enabled
                    ? cfg.base_url + " · " + cfg.model
                    : "自填 API 尚未启用。"}
                </p>
              )}
              {provider === "chatgpt" && (
                <p>
                  {info?.chatgpt.state === "available"
                    ? "已核对可用额度。"
                    : "请先在账号与接口中检查现有订阅和额度。"}
                </p>
              )}
              {meter && !cfg.metered_allowed && (
                <p>可以查看预览。当前无法确认按量发送。</p>
              )}
              <button className="desk-cta" onClick={() => change("accounts")}>
                查看账号与接口 <CaretRight />
              </button>
            </section>
            <div className="work-aside">
              <strong>始终留在本机</strong>
              <p>
                完整对话、原始文件、项目原名、待核对的变化和个人偏好。无法可靠脱敏的材料会跳过。
              </p>
            </div>
          </aside>
        </div>
      )}
      {tab === "accounts" && (
        <div className="work-cols">
          <div className="work-stack">
            <section className="work-panel account-check">
              <h2>本机账号</h2>
              <p>
                优先核对 ChatGPT 现有订阅，再看 DeepSeek
                按量余额。检查会通过本机客户端查询账号，不发送业务材料。
              </p>
              {!demo && <div className="work-actions">{check}</div>}
              {info ? (
                <>
                  <AccountInfo account={info.chatgpt} />
                  <AccountInfo account={info.deepseek} />
                </>
              ) : (
                <p className="quiet">尚未核对，无法确认的额度不会用于发送。</p>
              )}
            </section>
            {!demo && (
              <section className="work-panel">
                <h2>连接测试</h2>
                <p>
                  只使用一条固定测试句，不含你的资料。先核对目标，再单独确认本次测试。
                </p>
                <label className="work-field model-select">
                  测试目标
                  <select
                    value={service}
                    disabled={locked}
                    onChange={(e) =>
                      connection(e.target.value as typeof service)
                    }
                  >
                    <option value="chatgpt">ChatGPT</option>
                    <option value="deepseek">DeepSeek · 按量</option>
                    <option value="api">自填 API · 按量</option>
                  </select>
                </label>
                <div className="work-actions">
                  <button
                    className="outline-action"
                    disabled={locked || op.blocked}
                    onClick={() => create(service, "connection")}
                  >
                    预览连接测试
                  </button>
                </div>
              </section>
            )}
          </div>
          <aside className="work-stack" aria-label="兼容接口">
            <ApiSettings cfg={cfg} done={saved} />
            <div className="work-aside">
              不会自动切换服务。额度不明或连接失败时，保留本机摘录。
            </div>
          </aside>
        </div>
      )}
      {tab === "history" && (
        <section>
          <h2>最近的任务</h2>
          <p className="work-description">
            显示最近 15 条。打开已保存的预览或结果，不会重发。
          </p>
          {list.jobs.length ? (
            <div className="work-list task-list">
              {list.jobs.map((j) => (
                <JobRow initial={j} key={j.id} />
              ))}
            </div>
          ) : (
            <div className="empty-box">
              还没有任务。选择材料后，可以先看一份本机摘录。
              <div>
                <button
                  className="text-link"
                  onClick={() => change("materials")}
                >
                  选择材料
                </button>
              </div>
            </div>
          )}
        </section>
      )}
    </>
  );
}
export function ModelsPage() {
  return (
    <Workspace section="models">
      <ModelTasks />
    </Workspace>
  );
}

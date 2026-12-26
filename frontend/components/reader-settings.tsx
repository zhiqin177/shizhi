"use client";
import type { z } from "zod";
import { useState } from "react";
import { get, send, post, removed } from "@/lib/reader-data";
import * as types from "@/lib/read-preferences";
import { useAction, useRead, useWorkspace } from "./use-work";
import { ReadState } from "./work";
import { ActionNotice } from "./read-ui";
const prefPath = "reading/space/settings";
const skillsPath = "settings/skills";
type Pref = z.infer<typeof types.settings>;
type Catalog = z.infer<typeof types.catalog>;
type Stored = z.infer<typeof types.saved>;
type Draft = z.infer<typeof types.draft>;

function Appearance({ value, refresh }: { value: Pref; refresh: () => void }) {
  const [options, edit] = useState(value.preferences);
  const [style, preview] = useState(value);
  const action = useAction();
  const stale = JSON.stringify(options) !== JSON.stringify(style.preferences);
  function change(p: Partial<types.Preferences>) {
    edit({ ...options, ...p });
  }
  return (
    <section className="rd-box">
      <h2>阅读排版</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void action.submit(
            () =>
              post(prefPath + "/preview", types.settings, {
                preferences: options,
              }),
            preview,
          );
        }}
      >
        <fieldset className="rd-form" disabled={action.disabled}>
          <label>
            字体
            <select
              value={options.font}
              onChange={(e) =>
                change({ font: e.target.value as types.Preferences["font"] })
              }
            >
              <option value="system">系统字体</option>
              <option value="serif">宋体</option>
              <option value="sans">黑体</option>
              <option value="mono">等宽</option>
            </select>
          </label>
          <label>
            字号 · {options.font_size} px
            <input
              type="range"
              min="12"
              max="36"
              step="1"
              value={options.font_size}
              onChange={(e) => change({ font_size: e.target.valueAsNumber })}
            />
          </label>
          <label>
            行距 · {options.line_height}
            <input
              type="range"
              min="1.2"
              max="2.6"
              step="0.1"
              value={options.line_height}
              onChange={(e) => change({ line_height: e.target.valueAsNumber })}
            />
          </label>
          <label>
            纸色
            <select
              value={options.paper}
              onChange={(e) =>
                change({ paper: e.target.value as types.Preferences["paper"] })
              }
            >
              <option value="white">白色</option>
              <option value="ivory">象牙白</option>
              <option value="sage">浅绿</option>
              <option value="gray">浅灰</option>
              <option value="custom">自选</option>
            </select>
          </label>
          {options.paper === "custom" && (
            <label>
              自选纸色
              <input
                type="color"
                value={options.custom_color}
                onChange={(e) => change({ custom_color: e.target.value })}
              />
            </label>
          )}
          <label className="rd-tick">
            <input
              type="checkbox"
              checked={options.theme === "dark"}
              onChange={(e) =>
                change({ theme: e.target.checked ? "dark" : "light" })
              }
            />
            正文夜间模式
          </label>
        </fieldset>
        <p style={types.typography(style)} className="rd-example">
          {style.preview.text}
        </p>
        <div className="rd-actions">
          <button disabled={action.disabled}>预览排版</button>
          <button
            disabled={action.disabled || stale}
            type="button"
            className="rd-primary"
            onClick={() =>
              void action.submit(
                () =>
                  send(
                    prefPath,
                    types.settings,
                    {
                      preferences: style.preferences,
                      version: value.version,
                      confirm: true,
                    },
                    "PUT",
                  ),
                refresh,
              )
            }
          >
            保存排版
          </button>
          <button
            type="button"
            disabled={action.disabled}
            onClick={() => {
              if (confirm("恢复本机默认排版？"))
                void action.submit(
                  () =>
                    post(prefPath + "/reset", types.settings, {
                      version: value.version,
                      confirm: true,
                    }),
                  refresh,
                );
            }}
          >
            恢复默认
          </button>
        </div>
        {stale && (
          <p role="status" className="rd-help">
            先预览本次改动，再保存。
          </p>
        )}
        <ActionNotice error={action.error} retry={refresh} />
      </form>
    </section>
  );
}

function Permissions() {
  const list = useRead("permissions", (s) =>
    get("reading/space/permissions", types.permissions, s),
  );
  const permissions = list.data;
  if (!permissions)
    return <ReadState error={list.error} reload={list.reload} />;
  return (
    <section className="rd-box">
      <h2>权限总览</h2>
      <p className="rd-help">
        按最近一次读取的本机授权显示。要修改范围，请打开对应设置。
      </p>
      <div className="rd-links">
        <a href="/sources">资料来源 ↗</a>
        <a href="/devices">手机访问 ↗</a>
        <a href="/models">模型与授权 ↗</a>
      </div>
      {(["allowed", "blocked"] as const).map((k) => (
        <section className="rd-group" key={k}>
          <h3>
            {k === "allowed" ? "已允许" : "未允许"} · {permissions[k].length}
          </h3>
          {permissions[k].map((v) => (
            <article className="rd-card" key={v.key}>
              <strong>{v.label}</strong>
              <p>{v.scope}</p>
            </article>
          ))}
        </section>
      ))}
      <button onClick={list.reload}>刷新权限</button>
    </section>
  );
}
function ModelRow({
  model,
  refresh,
}: {
  model: z.infer<typeof types.choice>;
  refresh: () => void;
}) {
  const [pick, choose] = useState<string>(model.selected);
  const option = model.options.find((o) => o.key === pick);
  const action = useAction();
  return (
    <section className="rd-card">
      <h3>{model.title}</h3>
      <select
        aria-label={model.title + "偏好"}
        disabled={action.disabled}
        value={pick}
        onChange={(e) => choose(e.target.value)}
      >
        {model.options.map((o) => (
          <option value={o.key} key={o.key} disabled={!o.selectable}>
            {o.label}
            {o.model ? " · " + o.model : ""}
          </option>
        ))}
      </select>
      {model.needs_confirmation && (
        <p className="rd-warn">当前条件已变化，请重新核对选择。</p>
      )}
      <p className="rd-help">{option?.reason}</p>
      <button
        disabled={!option?.selectable || action.disabled}
        onClick={() =>
          void action.submit(
            () =>
              send(
                "settings/models/" + model.task,
                types.choice,
                { choice: pick, version: model.version, confirm: true },
                "PUT",
              ),
            refresh,
          )
        }
      >
        保存{model.title}偏好
      </button>
      <ActionNotice error={action.error} retry={refresh} />
    </section>
  );
}
function Models() {
  const list = useRead("models", (s) =>
    get("settings/models", types.models, s),
  );
  return (
    <section className="rd-box">
      <h2>模型偏好</h2>
      <p className="rd-help">
        这里只保存各项偏好。不会启动模型、产生费用或新增授权。
      </p>
      {!list.data ? (
        <ReadState error={list.error} reload={list.reload} />
      ) : (
        list.data.items.map((m) => (
          <ModelRow
            key={m.task + "-" + m.version}
            model={m}
            refresh={list.reload}
          />
        ))
      )}
    </section>
  );
}

const fields = [
  ["name", "名称", 60],
  ["description", "用途", 200],
  ["question", "要查的问题", 360],
  ["constraints", "限制条件", 360],
  ["report_format", "结果格式", 360],
] as const;
function Editor({
  index,
  item,
  close,
  refresh,
}: {
  index: Catalog;
  item?: Stored;
  close: () => void;
  refresh: () => void;
}) {
  const [draft, edit] = useState<Draft>(() =>
    item
      ? types.draft.parse(item)
      : {
          name: "",
          description: "",
          skill: index.builtin[0]?.skill ?? "",
          question: "",
          constraints: "",
          report_format: "",
        },
  );
  const action = useAction();
  const current = index.builtin.find((b) => b.skill === draft.skill);
  const valid = fields.every(
    ([k]) => draft[k].trim() && !/[<>\p{Cc}\u2028\u2029]/u.test(draft[k]),
  );
  return (
    <form
      className="rd-group"
      onSubmit={(e) => {
        e.preventDefault();
        if (!valid || !current || action.disabled) return;
        void action.submit(
          () =>
            send(
              skillsPath + (item ? "/" + item.id : ""),
              types.saved,
              { ...draft, confirm: true, version: item?.version },
              item ? "PUT" : "POST",
            ),
          refresh,
        );
      }}
    >
      <h3>{item ? "修改技能" : "自建技能"}</h3>
      <fieldset className="rd-form" disabled={action.disabled}>
        <label>
          依托的内置技能
          <select
            value={draft.skill}
            onChange={(e) => edit({ ...draft, skill: e.target.value })}
          >
            {index.builtin.map((b) => (
              <option key={b.skill} value={b.skill}>
                {b.title}
              </option>
            ))}
          </select>
        </label>
        {fields.map(([k, title, max]) => (
          <label key={k}>
            {title}
            <input
              maxLength={max}
              value={draft[k]}
              onChange={(e) => edit({ ...draft, [k]: e.target.value })}
              required
            />
          </label>
        ))}
      </fieldset>
      {current && (
        <p className="rd-help">
          {current.scope} · {current.limits}
        </p>
      )}
      <p className="rd-help">
        内容只保存在本机，保存后默认停用。可先填用途，用模板补全其他字段。
      </p>
      <div className="rd-actions">
        <button
          type="button"
          disabled={!draft.description.trim() || action.disabled}
          onClick={() => {
            if (
              (draft.name ||
                draft.question ||
                draft.constraints ||
                draft.report_format) &&
              !confirm("使用本机模板替换当前未保存的内容？")
            )
              return;
            void action.submit(
              () =>
                post(skillsPath + "/assist", types.proposal, {
                  skill: draft.skill,
                  mode: "template",
                  brief: draft.description,
                  confirm: true,
                }),
              (response) => edit(response.draft),
            );
          }}
        >
          用本机模板补全
        </button>
        <button
          className="rd-primary"
          type="submit"
          disabled={!current || !valid || action.disabled}
        >
          确认保存
        </button>
        <button type="button" disabled={action.busy} onClick={close}>
          取消
        </button>
      </div>
      <ActionNotice error={action.error} retry={refresh} />
    </form>
  );
}
function Skills() {
  const [offset, move] = useState(0);
  const index = useRead("skills-" + offset, (s) =>
    get(skillsPath + "?offset=" + offset + "&limit=12", types.catalog, s),
  );
  const [editor, show] = useState<Stored | null | "new">(null);
  const [sample, inspect] = useState<z.infer<typeof types.sample>>();
  const action = useAction();
  const d = index.data;
  function refresh() {
    action.clear();
    show(null);
    inspect(undefined);
    index.reload();
  }
  if (!d) return <ReadState error={index.error} reload={refresh} />;
  return (
    <section className="rd-box">
      <div className="rd-actions">
        <h2>技能库</h2>
        <button
          disabled={action.disabled || !!editor}
          onClick={() => show("new")}
        >
          新建技能
        </button>
      </div>
      <p className="rd-help">
        按用途启停。预览只生成文字，不会执行或派发任务。
      </p>
      <ActionNotice error={action.error} retry={refresh} />
      {editor && (
        <Editor
          index={d}
          item={editor === "new" ? undefined : editor}
          close={() => show(null)}
          refresh={refresh}
        />
      )}
      {d.builtin.map((b) => (
        <article className="rd-card" key={b.skill}>
          <div className="rd-actions">
            <h3>{b.title}</h3>
            <button
              type="button"
              disabled={!!editor || action.disabled}
              onClick={() => {
                if (
                  confirm(
                    (b.enabled ? "停用" : "启用") +
                      "「" +
                      b.title +
                      "」？" +
                      (b.enabled
                        ? "依赖该项的自建技能也会停止。"
                        : "这一步不会派发任务。"),
                  )
                )
                  void action.submit(
                    () =>
                      send(
                        "skills/" + b.skill,
                        types.skill,
                        {
                          enabled: !b.enabled,
                          version: b.version,
                          confirm: true,
                        },
                        "PUT",
                      ),
                    refresh,
                  );
              }}
            >
              {b.enabled ? "停用" : "启用"}
            </button>
          </div>
          <p>{b.description}</p>
          <small>
            {b.scope} · {b.limits}
          </small>
        </article>
      ))}
      <h3>自建技能 · {d.total}</h3>
      {d.items.map((i) => {
        const path = skillsPath + "/" + i.id;
        const confirmBody = { version: i.version, confirm: true };
        const busy = action.disabled || !!editor;
        return (
          <article className="rd-card" key={i.id}>
            <h3>{i.name}</h3>
            <p>{i.description}</p>
            <p className="rd-help">
              {i.skill_enabled ? i.scope : "依托的内置技能已停用"}
            </p>
            <div className="rd-actions">
              <button disabled={busy} onClick={() => show(i)}>
                编辑
              </button>
              <button
                disabled={busy || (!i.skill_enabled && !i.enabled)}
                onClick={() => {
                  if (
                    confirm(
                      (i.enabled ? "停用" : "启用") + "「" + i.name + "」？",
                    )
                  )
                    void action.submit(
                      () =>
                        send(
                          path + "/enabled",
                          types.saved,
                          {
                            ...confirmBody,
                            enabled: !i.enabled,
                            skill_version: i.enabled
                              ? undefined
                              : i.skill_version,
                          },
                          "PUT",
                        ),
                      refresh,
                    );
                }}
              >
                {i.enabled ? "停用" : "启用"}
              </button>
              <button
                disabled={busy || !i.enabled}
                onClick={() =>
                  void action.submit(
                    () => post(path + "/preview", types.sample, confirmBody),
                    inspect,
                  )
                }
              >
                预览内容
              </button>
              <button
                disabled={busy}
                onClick={() => {
                  if (confirm("删除这项自建技能？此操作不可撤销。"))
                    void action.submit(
                      () => send(path, removed, confirmBody, "DELETE"),
                      refresh,
                    );
                }}
              >
                删除
              </button>
            </div>
            {sample?.id === i.id && (
              <p className="rd-example">{sample.instruction}</p>
            )}
          </article>
        );
      })}
      <div className="rd-actions">
        {offset > 0 && (
          <button
            disabled={!!editor || action.disabled}
            onClick={() => move(offset - 12)}
          >
            上一页
          </button>
        )}
        {offset + 12 < d.total && (
          <button
            disabled={!!editor || action.disabled}
            onClick={() => move(offset + 12)}
          >
            下一页
          </button>
        )}
      </div>
    </section>
  );
}

const panels = ["阅读排版", "权限总览", "模型偏好", "技能库"] as const;
export function ReaderSettings() {
  const [page, go] = useState<(typeof panels)[number]>("阅读排版");
  const style = useRead("style", (s) => get(prefPath, types.settings, s));
  const { demo } = useWorkspace();
  if (demo)
    return (
      <div className="rd-tip">
        虚构体验保留默认设置，正式本机资料库中可管理排版、授权与技能。
      </div>
    );
  return (
    <div className="rd-config">
      <nav className="rd-chips" aria-label="阅读设置">
        {panels.map((p) => (
          <button aria-pressed={page === p} key={p} onClick={() => go(p)}>
            {p}
          </button>
        ))}
      </nav>
      {page === "阅读排版" &&
        (style.data ? (
          <Appearance
            key={style.data.version}
            value={style.data}
            refresh={style.reload}
          />
        ) : (
          <ReadState error={style.error} reload={style.reload} />
        ))}
      {page === "权限总览" && <Permissions />}
      {page === "模型偏好" && <Models />}
      {page === "技能库" && <Skills />}
    </div>
  );
}

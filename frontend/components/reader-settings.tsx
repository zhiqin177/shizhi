"use client";
import type { z } from "zod";
import { useState } from "react";
import { get, send, removed } from "@/lib/reader-data";
import * as types from "@/lib/read-preferences";
import { useAction, useRead } from "./use-work";
import { ReadState } from "./work";
import { ActionNotice } from "./read-ui";
import { useLaunchAction } from "./tools";

import { BuiltinSkill } from "./skill-builtin";
import { supportedBuiltin, type Builtin } from "@/lib/skill-builtin";
import { SkillEditor, SkillPreview } from "./reading-settings-skill";
import { ModelSettings } from "./reading-settings-models";
import s from "./reading-settings.module.css";

const skillsPath = "settings/skills";
type Stored = z.infer<typeof types.saved>;
const icons = [
  "model-evaluation",
  "ai-products",
  "project-progress",
  "open-technology",
  "pm-practice",
  "research-recall",
];

function Skills() {
  const [offset, move] = useState(0);
  const index = useRead("skills-" + offset, (s) =>
    get(skillsPath + "?offset=" + offset + "&limit=12", types.catalog, s),
  );
  const [expanded, describe] = useState<string>();
  const assist = useLaunchAction("skill-assist");
  const [editor, show] = useState<Stored | null | "new" | "assist">(
    assist ? "assist" : null,
  );
  const [activeBuiltin, activate] = useState<Builtin>();
  const [sample, inspect] = useState<Stored>();
  const [message, notify] = useState("");
  const action = useAction();
  const d = index.data;
  function refresh() {
    action.clear();
    show(null);
    inspect(undefined);
    activate(undefined);
    index.reload();
  }
  if (!d) return <ReadState error={index.error} reload={refresh} />;
  return (
    <section className="rd-box">
      <div className="rd-actions">
        <h1>Skill 库</h1>
        <button
          disabled={action.disabled || !!editor || !d.builtin.length}
          aria-haspopup="dialog"
          onClick={() => show("new")}
        >
          ＋ 添加 Skill
        </button>
      </div>
      <p className="rd-help">
        管理拾知可以使用的技能。暂停后不再执行，原来收集的资料仍然保留。
      </p>
      <ActionNotice error={action.error} retry={refresh} />
      {message && (
        <p role="status" className="rd-help">
          {message}
        </p>
      )}
      {activeBuiltin && (
        <BuiltinSkill
          item={activeBuiltin}
          close={
            activeBuiltin.skill === "research-recall"
              ? refresh
              : () => activate(undefined)
          }
          refresh={refresh}
        />
      )}
      {sample && (
        <SkillPreview item={sample} close={() => inspect(undefined)} />
      )}
      {editor && !d.builtin.length && (
        <p className="rd-warn">暂未取得技能类别，无法开始编写。</p>
      )}
      {editor && !!d.builtin.length && (
        <SkillEditor
          index={d}
          item={typeof editor === "string" ? undefined : editor}
          startInAssist={editor === "assist"}
          close={() => show(null)}
          refresh={(message) => {
            if (message) {
              move(0);
              notify(message);
            }
            refresh();
          }}
        />
      )}
      {d.builtin.map((b) => (
        <article className={"rd-card builtin-skill " + s.skill} key={b.skill}>
          <div className="rd-actions">
            <span className="skill-icon">
              <i
                aria-hidden
                className={
                  "sz-art sz-skill-" + Math.max(0, icons.indexOf(b.skill))
                }
              />
            </span>
            <h3>{b.title}</h3>
            <button
              aria-label={(expanded === b.skill ? "收起" : "查看") + b.title}
              aria-expanded={expanded === b.skill}
              onClick={() =>
                describe(expanded === b.skill ? undefined : b.skill)
              }
            >
              {expanded === b.skill ? "收起" : "查看 ›"}
            </button>
            <button
              type="button"
              className="reading-switch"
              role="switch"
              aria-checked={b.enabled}
              aria-label={b.title}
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
          {expanded === b.skill && (
            <aside className={s.note}>
              <strong>
                {b.recipient} · {b.enabled ? "已启用" : "已暂停"}
              </strong>
              <p>{b.scope}</p>
              <p>{b.limits}</p>
              <p>使用 {b.uses} 次。启用后仍需本人核对，不会自动派发。</p>
              {supportedBuiltin(b.skill) &&
                (b.enabled ? (
                  <div className="rd-actions">
                    <button
                      type="button"
                      disabled={action.disabled}
                      aria-haspopup="dialog"
                      onClick={() => activate(b)}
                    >
                      {b.skill === "research-recall"
                        ? "在本机查证"
                        : b.skill === "project-progress"
                          ? "准备巡查指令"
                          : "准备公开调研指令"}
                    </button>
                  </div>
                ) : (
                  <p>请先开启此类别，再使用这项技能。</p>
                ))}
            </aside>
          )}
        </article>
      ))}
      {!!d.total && <h3>自建 Skill · {d.total}</h3>}
      {d.items.map((i) => {
        const path = skillsPath + "/" + i.id;
        const confirmBody = { version: i.version, confirm: true };
        const busy = action.disabled || !!editor;
        return (
          <article className="rd-card" key={i.id}>
            <h3>{i.name}</h3>
            <p>{i.description}</p>
            <p className="rd-help">
              {i.skill_enabled
                ? (i.enabled ? "已启用" : "已暂停") + " · " + i.scope
                : "所属类别已暂停。请先开启对应的内置技能。"}
            </p>
            <div className="rd-actions">
              <button
                disabled={busy}
                aria-haspopup="dialog"
                onClick={() => show(i)}
              >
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
                disabled={busy || !i.enabled || !i.skill_enabled}
                aria-haspopup="dialog"
                onClick={() => inspect(i)}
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

export function ReaderSettings({ page }: { page: "模型偏好" | "技能库" }) {
  if (page === "模型偏好") return <ModelSettings />;
  return (
    <div className="rd">
      <div className="rd-config">
        <Skills />
      </div>
    </div>
  );
}

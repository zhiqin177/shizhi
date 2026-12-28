"use client";
import { useState } from "react";
import type { z } from "zod";
import { ReadError } from "@/lib/client";
import { DeskLink } from "./desk-navigation";
import {
  PreparedInstruction,
  ProjectSelector,
  useSkillProjects,
} from "./skill-builtin";
import { post, send } from "@/lib/reader-data";
import * as types from "@/lib/read-preferences";
import { Handoff } from "./skill-delivery";
import { Modal } from "./dialog";
import { LocalSkillLookup } from "./skill-local-lookup";
import { SkillModelReview } from "./skill-model-review";
import { useAction, useDirty, useWorkspace } from "./use-work";
import { ActionNotice } from "./read-ui";
import s from "./reading-settings.module.css";

const path = "settings/skills";
type Catalog = z.infer<typeof types.catalog>;
type Stored = z.infer<typeof types.saved>;
type Draft = z.infer<typeof types.draft>;
type Proposal = z.infer<typeof types.proposal>;
type Screen = "choose" | "assist" | "edit" | "check";
const fields = [
  ["name", "名称", 60],
  ["description", "说明", 200],
  ["question", "任务问题", 360],
  ["constraints", "附加限制", 360],
  ["report_format", "回报格式", 360],
] as const;

function unsafe(input: string) {
  return /[<>\p{Cc}\u2028\u2029]|https?:\/\/|(?:api[ _-]?key|password|口令|密码|密钥|access[ _-]?token)\s*[:=：]\s*\S|(?:sk|ak)-[a-z\d_-]{12,}|bearer\s+\S+|-----BEGIN\s+\S+\s+KEY/iu.test(
    input.normalize("NFKC"),
  );
}

function invalidFields(draft: Draft) {
  return fields.some(
    ([key, , max]) =>
      !draft[key].trim() || unsafe(draft[key]) || [...draft[key]].length > max,
  );
}

function Limits({
  item,
}: {
  item: Pick<Stored, "recipient" | "scope" | "limits">;
}) {
  return (
    <aside className={s.note}>
      <strong>{item.recipient}</strong>
      <p>{item.scope}</p>
      <p>{item.limits}</p>
    </aside>
  );
}

export function SkillEditor({
  index,
  item,
  startInAssist = false,
  close,
  refresh,
}: {
  index: Catalog;
  item?: Stored;
  startInAssist?: boolean;
  close: () => void;
  refresh: (message?: string) => void;
}) {
  const [step, go] = useState<Screen>(
    item ? "edit" : startInAssist ? "assist" : "choose",
  );
  const [draft, edit] = useState<Draft>(() =>
    item
      ? types.draft.parse(item)
      : {
          name: "",
          description: "",
          question: "",
          constraints: "",
          report_format: "",
          skill:
            (
              index.builtin.find(
                (b) => b.skill === "research-recall" && b.enabled,
              ) ??
              index.builtin.find((b) => b.enabled) ??
              index.builtin[0]
            )?.skill ?? "",
        },
  );
  const [brief, write] = useState("");
  const [writing, lockWriting] = useState(false);
  const { demo } = useWorkspace();
  const remote = index.model_authoring?.state === "ready";
  const [suggestion, setSuggestion] = useState<
    Pick<Proposal, "source" | "notice"> & { requested: Proposal["source"] }
  >();
  const action = useAction();
  const current = index.builtin.find((b) => b.skill === draft.skill);
  const canLeave = useDirty(
    !!brief.trim() ||
      fields.some(([key]) => draft[key] !== (item?.[key] ?? "")),
  );
  const title =
    step === "choose"
      ? "添加 Skill"
      : step === "assist"
        ? "辅助编写"
        : step === "check"
          ? "检查 Skill"
          : item
            ? "编辑 Skill"
            : suggestion?.source === "assistant"
              ? "修改助写草稿"
              : suggestion
                ? "修改本机草稿"
                : "自己编写 Skill";
  const name = draft.name.trim();
  const duplicate =
    index.items.some((i) => i.id !== item?.id && i.name === name) ||
    index.builtin.some((b) => b.title === name);
  const invalid = invalidFields(draft);
  function leave(next: () => void) {
    if (!action.busy && canLeave()) next();
  }
  function review() {
    if (invalid || duplicate || !current || action.disabled) return;
    const copy = { ...draft };
    for (const [key] of fields) copy[key] = draft[key].trim();
    edit(copy);
    go("check");
  }
  function save() {
    if (step !== "check" || invalid || duplicate || !current || action.disabled)
      return;
    void action.submit(
      async () => {
        const accepted = await send(
          path + (item ? "/" + item.id : ""),
          types.saved,
          { ...draft, confirm: true, version: item?.version },
          item ? "PUT" : "POST",
        );
        if (
          accepted.enabled ||
          accepted.skill !== draft.skill ||
          (item && accepted.id !== item.id) ||
          fields.some(([key]) => accepted[key] !== draft[key])
        )
          throw new ReadError("stale", 409);
        return accepted;
      },
      () => refresh("已保存，默认关闭。启用前请再核对所属类别和范围。"),
    );
  }
  const canAssist =
    index.assistant_available === true && current?.enabled === true;
  const validIntent =
    !!brief.trim() &&
    [...brief].length <= 200 &&
    !unsafe(brief) &&
    current?.enabled;
  function suggest(mode: Proposal["source"]) {
    if (!validIntent || action.disabled || (mode === "assistant" && !canAssist))
      return;
    void action.submit(
      async () => {
        const proposal = await post(path + "/assist", types.proposal, {
          skill: draft.skill,
          mode,
          skill_version: mode === "assistant" ? current.version : undefined,
          brief: brief.trim(),
          confirm: true,
        });
        if (
          proposal.draft.skill !== draft.skill ||
          (mode === "template" && proposal.source !== "template") ||
          invalidFields(proposal.draft) ||
          unsafe(proposal.notice)
        )
          throw new ReadError("stale", 409);
        return proposal;
      },
      ({ draft: value, source, notice }) => {
        edit(value);
        setSuggestion({ requested: mode, source, notice });
        go("edit");
      },
    );
  }
  return (
    <Modal
      key={step}
      title={title}
      onClose={() => leave(close)}
      variant={s.dialog}
    >
      {step === "choose" && (
        <>
          <p>先选择写法。所属类别决定可用范围，编写指令不能扩大权限。</p>
          <button type="button" className={s.row} onClick={() => go("edit")}>
            <span>
              <strong>自己编写</strong>
              <span>填写名称、说明和任务指令。</span>
            </span>
            <span aria-hidden>›</span>
          </button>
          <button type="button" className={s.row} onClick={() => go("assist")}>
            <span>
              <strong>辅助编写</strong>
              <span>
                {remote && index.builtin.some((b) => b.enabled)
                  ? "使用本机模板，也可核对后交给已选的文本模型助写。"
                  : index.assistant_available &&
                      index.builtin.some((b) => b.enabled)
                    ? "描述需求，可选择本机模板或本机助写。"
                    : "描述需求，使用本机模板生成可编辑的草稿。"}
              </span>
            </span>
            <span aria-hidden>›</span>
          </button>
          <aside className={s.note}>
            <strong>保存后默认关闭</strong>
            <p>新增或编辑后都需要重新开启。不会自动派发任务。</p>
          </aside>
        </>
      )}
      {(step === "assist" || step === "edit") && (
        <fieldset className="rd-form" disabled={action.disabled || writing}>
          <label>
            所属类别
            <select
              value={draft.skill}
              disabled={!!item}
              onChange={(e) => edit({ ...draft, skill: e.target.value })}
            >
              {index.builtin.map((b) => (
                <option key={b.skill} value={b.skill}>
                  {b.title}
                  {b.enabled ? "" : " · 已暂停"}
                </option>
              ))}
            </select>
          </label>
          {current && <Limits item={current} />}
          {step === "assist" ? (
            <>
              <label>
                想让拾知做什么？
                <input
                  maxLength={200}
                  value={brief}
                  onChange={(e) => write(e.target.value)}
                  autoComplete="off"
                  placeholder="写下想完成的任务"
                />
              </label>
              <p className="rd-help">
                {canAssist
                  ? "本机模板不调用模型。点「同意本机助写」后，助写程序只使用所选类别和这次填写的需求。助写失败会改用模板。两种方式都不会自动保存或发送任务。"
                  : (index.model_authoring?.message ??
                    "只使用本机模板。不会调用模型、保存草稿或发送任务。")}
              </p>
              {index.model_authoring &&
                ["off", "stale", "check"].includes(
                  index.model_authoring.state,
                ) &&
                (index.model_authoring.state === "check" ? (
                  <DeskLink href="/models?tab=accounts">
                    检查本机账号和服务 ›
                  </DeskLink>
                ) : (
                  <DeskLink href="/today?view=settings&panel=models">
                    设置助写用的文本模型 ›
                  </DeskLink>
                ))}
              {!demo && index.model_authoring?.state === "blocked" && (
                <aside className={s.note}>
                  <DeskLink href="/today?view=settings&panel=permissions">
                    核对按量调用权限 ›
                  </DeskLink>
                  <p>
                    如果你使用自选
                    API，调整按量许可后请到「模型偏好」重新确认文本模型。发送前仍会单独预览。
                  </p>
                </aside>
              )}
              {!current?.enabled && (
                <p className="rd-warn">
                  {index.builtin.some((b) => b.enabled)
                    ? "这个类别已暂停。请选择已启用的类别，或改用手写。"
                    : "内置类别都已暂停。请先回到 Skill 库，启用一个需要的类别，再添加 Skill。"}
                </p>
              )}
              {unsafe(brief) && (
                <p className="rd-warn" role="alert">
                  请去掉凭据、网址和脚本。
                </p>
              )}
            </>
          ) : (
            <>
              {suggestion && (
                <p className="rd-help" role="status">
                  {suggestion.requested === "template"
                    ? "已使用本机模板，请逐项核对草稿。未调用模型。"
                    : suggestion.notice}
                </p>
              )}
              {fields.map(([key, label, max]) => (
                <label key={key}>
                  {label}
                  <input
                    autoComplete="off"
                    required
                    value={draft[key]}
                    maxLength={max}
                    aria-invalid={
                      unsafe(draft[key]) || (key === "name" && duplicate)
                    }
                    onChange={(e) => edit({ ...draft, [key]: e.target.value })}
                  />
                </label>
              ))}
              <p className="rd-help">
                每项必填。请勿输入凭据、网址、脚本或个人资料。
              </p>
              {duplicate && (
                <p className="rd-warn" role="alert">
                  已经有同名 Skill，请更换名称。
                </p>
              )}
              {fields.some(([key]) => unsafe(draft[key])) && (
                <p className="rd-warn" role="alert">
                  请去掉凭据、网址和脚本。
                </p>
              )}
            </>
          )}
        </fieldset>
      )}
      {step === "assist" && current?.enabled && remote && (
        <SkillModelReview
          key={JSON.stringify([draft.skill, current.version, brief])}
          intent={{
            skill: draft.skill,
            skill_version: current.version,
            brief: brief.trim(),
          }}
          title={current.title}
          valid={!!validIntent && !action.disabled}
          locked={writing}
          lock={lockWriting}
          accept={(value) => {
            if (invalidFields(value.draft) || unsafe(value.notice))
              throw new ReadError("invalid_input");
            edit(value.draft);
            setSuggestion({
              source: value.source,
              notice: value.notice,
              requested: "assistant",
            });
            go("edit");
          }}
        />
      )}
      {step === "check" && current && (
        <>
          <h3>{draft.name}</h3>
          <p>{draft.description}</p>
          {fields.slice(2).map(([key, label]) => (
            <div className={s.detail} key={key}>
              <strong>{label}</strong>
              <p>{draft[key]}</p>
            </div>
          ))}
          <Limits item={current} />
          <p className="rd-help">
            保存后默认关闭。只保存本机草稿，不会派发任务。
          </p>
        </>
      )}
      <ActionNotice error={action.error} retry={() => leave(() => refresh())} />
      {step !== "choose" && (
        <div className={s.footer}>
          {step === "assist" && !writing && (
            <>
              <button
                type="button"
                disabled={action.disabled}
                onClick={() => {
                  edit({ ...draft, description: brief });
                  go("edit");
                }}
              >
                换成手写
              </button>
              <button
                type="button"
                className={s.primary}
                disabled={action.disabled || !validIntent}
                onClick={() => suggest("template")}
              >
                生成本机草稿
              </button>
              {canAssist && (
                <button
                  type="button"
                  disabled={action.disabled || !validIntent}
                  onClick={() => suggest("assistant")}
                >
                  同意本机助写
                </button>
              )}
            </>
          )}
          {step === "edit" && (
            <>
              <button
                type="button"
                disabled={action.busy}
                onClick={() => leave(close)}
              >
                取消
              </button>
              <button
                type="button"
                className={s.primary}
                disabled={action.disabled || invalid || duplicate || !current}
                onClick={review}
              >
                检查内容
              </button>
            </>
          )}
          {step === "check" && (
            <>
              <button
                type="button"
                disabled={action.disabled}
                onClick={() => go("edit")}
              >
                继续修改
              </button>
              <button
                type="button"
                className={s.primary}
                disabled={action.disabled}
                onClick={save}
              >
                保存到 Skill 库
              </button>
            </>
          )}
        </div>
      )}
    </Modal>
  );
}

export function SkillPreview({
  item,
  close,
}: {
  item: Stored;
  close: () => void;
}) {
  const needsProject = item.skill === "project-progress";
  const [projectId, choose] = useState("");
  const [sample, show] = useState<z.infer<typeof types.sample>>();
  const action = useAction();
  const list = useSkillProjects(item.id, needsProject);
  const project = list.data?.find((p) => p.id === projectId);
  function request() {
    if (
      !item.enabled ||
      !item.skill_enabled ||
      (needsProject && !project) ||
      action.disabled
    )
      return;
    show(undefined);
    void action.submit(async () => {
      const preview = await post(
        path + "/" + item.id + "/preview",
        types.sample,
        {
          confirm: true,
          version: item.version,
          project_id: project?.id,
          project_version: project?.version,
        },
      );
      if (
        preview.id !== item.id ||
        preview.version !== item.version ||
        preview.recipient !== item.recipient
      )
        throw new ReadError("stale", 409);
      return preview;
    }, show);
  }
  return (
    <Modal title={item.name} onClose={close} variant={s.dialog}>
      <p>{item.description}</p>
      <Limits item={item} />
      {fields.slice(2).map(([key, label]) => (
        <div className={s.detail} key={key}>
          <strong>{label}</strong>
          <p>{item[key]}</p>
        </div>
      ))}
      {needsProject && (
        <ProjectSelector
          list={list}
          disabled={action.disabled}
          projectId={projectId}
          choose={(value) => {
            show(undefined);
            choose(value);
          }}
        />
      )}
      {sample && (
        <aside className={s.note}>
          <strong>指令预览 · 未发送</strong>
          <PreparedInstruction text={sample.instruction} />
          {item.enabled &&
            item.skill_enabled &&
            item.skill !== "research-recall" && (
              <Handoff
                scope={{
                  skill: item.skill,
                  version: item.skill_version,
                  custom: { id: item.id, version: item.version },
                  project,
                }}
              />
            )}
          {item.skill === "research-recall" &&
            item.enabled &&
            item.skill_enabled && (
              <LocalSkillLookup
                key={item.id + "." + item.version + "." + item.skill_version}
                item={item}
              />
            )}
        </aside>
      )}
      <ActionNotice error={action.error} retry={close} />
      <div className={s.footer}>
        <button type="button" onClick={close}>
          返回 Skill 库
        </button>
        <button
          type="button"
          className={s.primary}
          disabled={action.disabled || (needsProject && !project)}
          onClick={request}
        >
          预览指令
        </button>
      </div>
    </Modal>
  );
}

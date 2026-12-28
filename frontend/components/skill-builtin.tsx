"use client";

import { useRef, useState } from "react";
import { projects, read } from "@/lib/operations";
import {
  findEvidence,
  makeInstruction,
  type Builtin,
  type ProjectChoice,
} from "@/lib/skill-builtin";
import { validQuestion, type Lookup } from "./companion-rail/contracts";
import { Handoff } from "./skill-delivery";
import { Modal } from "./dialog";
import { ActionNotice } from "./read-ui";
import { SkillEvidence } from "./skill-local-lookup";
import { useAction, useRead } from "./use-work";
import { ReadState } from "./work";
import s from "./reading-settings.module.css";

export function PreparedInstruction({ text }: { text: string }) {
  const paragraph = useRef<HTMLParagraphElement>(null);
  return (
    <>
      <p ref={paragraph} className={s.body}>
        {text}
      </p>
      <button
        type="button"
        onClick={() => {
          const target = paragraph.current;
          const selection = window.getSelection();
          if (target && selection) {
            const range = document.createRange();
            range.selectNodeContents(target);
            selection.removeAllRanges();
            selection.addRange(range);
          }
        }}
      >
        选中指令全文
      </button>
    </>
  );
}

export function useSkillProjects(key: string, needsProject: boolean) {
  return useRead("preview:projects:" + key, (signal) =>
    needsProject
      ? read("projects", projects, signal).then((response) =>
          response.projects
            .filter((p) => p.state === "active")
            .map(({ id, name, version }) => ({ id, name, version })),
        )
      : Promise.resolve([]),
  );
}

export function ProjectSelector({
  list,
  projectId,
  disabled,
  choose,
}: {
  list: ReturnType<typeof useSkillProjects>;
  projectId: string;
  disabled: boolean;
  choose: (id: string) => void;
}) {
  if (!list.data) return <ReadState error={list.error} reload={list.reload} />;
  if (!list.data.length)
    return <p className="rd-help">暂无在研项目，请先在项目中选择跟进。</p>;
  return (
    <label className="rd-form">
      指定在研项目
      <select
        value={projectId}
        disabled={disabled}
        onChange={(e) => choose(e.target.value)}
      >
        <option value="">请选择在研项目</option>
        {list.data.map((p) => (
          <option value={p.id} key={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </label>
  );
}

export function BuiltinSkill({
  item,
  close,
  refresh,
}: {
  item: Builtin;
  close: () => void;
  refresh: () => void;
}) {
  const recall = item.skill === "research-recall";
  const projectOnly = item.skill === "project-progress";
  const [value, change] = useState("");
  const [publicOnly, attest] = useState(false);
  const [result, show] = useState<Lookup | string>();
  const action = useAction();
  const list = useSkillProjects(item.skill, projectOnly);
  const project: ProjectChoice | undefined = list.data?.find(
    (p) => p.id === value,
  );
  const ready =
    item.enabled &&
    (projectOnly ? !!project : validQuestion(value) && (recall || publicOnly));
  function edit(next: string) {
    change(next);
    attest(false);
    show(undefined);
    action.clear();
  }
  function run() {
    if (!ready || action.disabled) return;
    show(undefined);
    if (recall) void action.submit(() => findEvidence(item, value), show);
    else
      void action.submit(
        () =>
          makeInstruction(
            item,
            project ? { project } : { subject: value, publicOnly },
          ),
        show,
      );
  }
  return (
    <Modal title={item.title} onClose={close} variant={s.dialog}>
      <p>{item.description}</p>
      <aside className={s.note}>
        <strong>
          {item.recipient} · {item.scope}
        </strong>
        <p>{item.limits}</p>
        <p>
          {recall
            ? "在本机搜索原句与出处，不向外部模型发送问题。"
            : "先在本机核对指令。可手动传递，或逐次确认交给已安装的指定收件端。"}
        </p>
      </aside>
      {projectOnly ? (
        <ProjectSelector
          list={list}
          disabled={action.disabled}
          projectId={value}
          choose={edit}
        />
      ) : (
        <label className="rd-form">
          {recall ? "想在本机资料里查什么？" : "公开调研主题"}
          <input
            data-initial
            autoComplete="off"
            value={value}
            disabled={action.disabled}
            onChange={(e) => edit(e.target.value)}
            placeholder={
              recall
                ? "例如，上次访谈里提到哪些限制？"
                : "请填公开主题，不要填链接或个人资料"
            }
          />
          <span className="rd-help">{[...value].length} / 140 字</span>
          {value && !validQuestion(value) && (
            <span role="alert">请填写 140 字以内的有效文字。</span>
          )}
        </label>
      )}
      {!recall && !projectOnly && (
        <label className={s.attest}>
          <input
            type="checkbox"
            checked={publicOnly}
            disabled={action.disabled}
            onChange={(e) => {
              attest(e.target.checked);
              show(undefined);
            }}
          />
          我确认以上只有公开主题，不含私人信息或凭据
        </label>
      )}
      <ActionNotice
        error={action.error}
        retry={action.blocked ? refresh : undefined}
      />
      <div className={s.footer}>
        <button type="button" onClick={close}>
          关闭窗口
        </button>
        <button
          type="button"
          className={s.primary}
          disabled={action.disabled || !ready}
          onClick={run}
        >
          {action.busy ? "处理中…" : recall ? "确认在本机查证" : "生成指令预览"}
        </button>
      </div>
      {typeof result === "string" ? (
        <aside className={s.note} aria-live="polite">
          <strong>指令预览 · 未发送</strong>
          <PreparedInstruction text={result} />
          <Handoff
            scope={{
              skill: item.skill,
              version: item.version,
              project,
              subject: project ? undefined : value.trim(),
            }}
          />
        </aside>
      ) : (
        result && <SkillEvidence answer={result} />
      )}
    </Modal>
  );
}

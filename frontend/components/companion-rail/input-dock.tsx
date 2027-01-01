import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { XIcon } from "@phosphor-icons/react/dist/csr/X";
import { AtIcon } from "@phosphor-icons/react/dist/csr/At";
import { CaretDown } from "../icons";
import { DeskLink } from "../desk-navigation";
import { useRead } from "../use-work";
import { route } from "@/lib/reading-navigation";
import { explain, type ReadError } from "@/lib/client";
import { routeName } from "@/lib/voice-input";
import { Icon } from "./panels";
import { validQuestion } from "./contracts";
import type { useCompanion } from "./use-companion";
import {
  attachFile,
  canMention,
  currentOrder,
  type OrderPermit,
  readInputs,
  prepare,
  releaseFile,
  sendDraft,
  type Draft,
  type InputFile,
  type InputSkill,
  type InputItem,
  type InputModel,
  type InputPreview,
} from "./composer-client";
import { InputMenu, Tag, type Menu } from "./input-menu";
import { useInputVoice } from "./use-input-voice";
import s from "./input.module.css";

type Rail = ReturnType<typeof useCompanion>;
type Review = { key: string; offer?: InputPreview; error?: ReadError };

function useOffer(
  draft: Draft | undefined,
  model: InputModel | undefined,
  needed: boolean,
  submitting: boolean,
) {
  const key = needed && draft && model ? JSON.stringify([draft, model]) : "";
  const [current, set] = useState<Review>();
  const [run, retry] = useState(0);
  useEffect(() => {
    if (!key || submitting) return;
    const task = new AbortController();
    const [question, choice] = JSON.parse(key) as [Draft, InputModel];
    let renew: number | undefined;
    const start = window.setTimeout(() => {
      void prepare(question, choice, task.signal).then(
        (offer) => {
          if (task.signal.aborted) return;
          set({ key, offer });
          renew = window.setTimeout(() => {
            set(undefined);
            retry((n) => n + 1);
          }, 270000);
        },
        (e) => {
          if (!task.signal.aborted) set({ key, error: explain(e) });
        },
      );
    }, 135);
    return () => {
      task.abort();
      window.clearTimeout(start);
      window.clearTimeout(renew);
    };
  }, [key, run, submitting]);
  return {
    current: current?.key === key ? current : undefined,
    reset() {
      set(undefined);
      retry((n) => n + 1);
    },
  };
}
function Recording({ voice }: { voice: ReturnType<typeof useInputVoice> }) {
  const now = voice.record!;
  return (
    <div className={s.hearing}>
      <div aria-live="polite" className={s.phase}>
        <span className={s.dot} />
        {now.phase === "opening" ? (
          "准备录音…"
        ) : now.phase === "working" ? (
          "正在转写…"
        ) : now.phase === "stopped" ? (
          "已录满 20 秒，点右侧方块转写"
        ) : (
          <>
            <span className={s.engine} title={routeName(now.route)}>
              {routeName(now.route)}
            </span>
            <time aria-live="off">
              00:{String(voice.seconds).padStart(2, "0")}
            </time>
          </>
        )}
      </div>
      {now.phase === "live" && (
        <svg
          aria-hidden
          className={s.levels}
          viewBox="0 0 156 30"
          preserveAspectRatio="none"
        >
          {voice.levels.map((n, i) => (
            <rect
              key={i}
              rx={1.5}
              width={3}
              x={i * 6}
              y={13 - n * 11}
              height={4 + 22 * n}
              opacity={0.45 + n * 0.5}
            />
          ))}
        </svg>
      )}
      <button data-cancel-audio type="button" onClick={voice.cancel}>
        取消
      </button>
    </div>
  );
}

const ref = (item?: InputItem | null) =>
  item ? { id: item.id, version: item.version } : undefined;
export function InputDock({ state }: { state: Rail }) {
  const { question, canType, busy, protectedDraft } = state;
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const transfer = useRef<AbortController | null>(null);
  const [menu, show] = useState<Menu>();
  const [info, notice] = useState("");
  const [file, setFile] = useState<InputFile>();
  const [order, setOrder] = useState<OrderPermit>();
  const [skill, setSkill] = useState<InputSkill>();
  const [project, setProject] = useState<InputItem>();
  const [chosen, choose] = useState<{ model: InputModel; revision: string }>();
  const [attaching, uploading] = useState(false);
  const id = useId();
  const catalog = useRead("companion:inputs", readInputs);
  const { data } = catalog;
  const voice = useInputVoice(
    state.voiceKey,
    state.acceptVoice,
    notice,
    state.onModelAccessLost,
  );
  const recording = voice.record;
  const current =
    state.target?.kind === "pin"
      ? state.target.pin
      : state.target?.kind === "dialogue" && state.dialogue
        ? {
            id: state.dialogue.pin.id,
            version: state.dialogue.pin.version,
            label: state.dialogue.pin.span.quote,
          }
        : null;
  const model = chosen?.model ?? data?.models[0];
  const external = !!chosen;
  const hasConflict = skill?.route === "orca" && !!(current || file);
  const [expiredFile, markExpired] = useState<string>();
  useEffect(() => {
    if (!file) return;
    const id = window.setTimeout(
      () => markExpired(file.id),
      Math.max(0, file.expires_at - Date.now()),
    );
    return () => window.clearTimeout(id);
  }, [file]);
  const fileInvalid = !!file && file.id === expiredFile;
  const fixed = skill?.fixed_question;
  const needsQuestion = !!fixed && fixed !== question.trim();
  const stale = !!chosen && chosen.revision !== data?.revision;
  const invalid = !!question && !validQuestion(question);
  const locked = busy || !state.ready || !!recording || attaching;
  const editable = !locked && canType;
  const extra = !protectedDraft && (external || !!file || !!skill);
  const projectMissing = skill?.route === "orca" && !project;
  const incompatible = external && !!skill && skill.route !== "specialist";
  const hasMaterials = !!(current || file || skill);
  const draft: Draft | undefined =
    extra &&
    data &&
    model &&
    !stale &&
    !incompatible &&
    !projectMissing &&
    !hasConflict &&
    !needsQuestion &&
    !fileInvalid &&
    validQuestion(question) &&
    !state.reviewPin &&
    !state.expired
      ? {
          revision: data.revision,
          provider: model.provider,
          question,
          pin: ref(current),
          attachment: file?.id,
          project: ref(project),
          skill: skill
            ? {
                skill: skill.skill,
                version: skill.version,
                draft_id: skill.draft_id,
                draft_version: skill.draft_version,
              }
            : undefined,
        }
      : undefined;
  // Resolve outgoing text and destination before dispatch. No external call is made by this preview.
  const staged = external && hasMaterials;
  const review = useOffer(draft, model, staged, busy);
  const plan = review.current?.offer;
  const staleOrder = !!order && !currentOrder(order, draft, plan);
  const canSubmit =
    !staleOrder &&
    state.canSend &&
    !locked &&
    (!extra || (!!draft && !review.current?.error));
  const discard = useRef<string | undefined>(undefined);
  const wasRecording = useRef(false);
  useLayoutEffect(() => {
    if (
      !recording &&
      wasRecording.current &&
      editable &&
      (box.current?.contains(document.activeElement) ||
        document.activeElement === document.body)
    )
      input.current?.focus({ preventScroll: true });
    wasRecording.current = !!recording;
  }, [recording, editable]);
  useEffect(() => {
    return () => {
      transfer.current?.abort();
      if (discard.current) void releaseFile(discard.current).catch(() => {});
    };
  }, []);
  function dropFile() {
    if (file) void releaseFile(file.id).catch(() => {});
    discard.current = undefined;
    setFile(undefined);
    setOrder(undefined);
    notice("");
  }
  function focus() {
    input.current?.focus({ preventScroll: true });
  }
  function close() {
    show(undefined);
    focus();
  }
  function popup(next: Menu) {
    if (!editable) return;
    notice("");
    if (next === "skills" || next === "models") catalog.reload();
    show(menu === next ? undefined : next);
  }
  useEffect(() => {
    if (!menu) return;
    const leave = (event: Event) => {
      if (!box.current?.contains(event.target as Node)) show(undefined);
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        show(undefined);
        input.current?.focus({ preventScroll: true });
      }
    };
    document.addEventListener("pointerdown", leave, true);
    document.addEventListener("focusin", leave, true);
    document.addEventListener("keydown", escape, true);
    return () => {
      document.removeEventListener("pointerdown", leave, true);
      document.removeEventListener("focusin", leave, true);
      document.removeEventListener("keydown", escape, true);
    };
  }, [menu]);
  useLayoutEffect(() => {
    const area = input.current;
    if (!area) return;
    area.style.height = "auto";
    area.style.height = Math.min(120, Math.max(41, area.scrollHeight)) + "px";
  }, [question, recording]);
  async function upload(file: File) {
    if (!editable || transfer.current) return;
    const action = new AbortController();
    transfer.current = action;
    notice("");
    uploading(true);
    try {
      const attachment = await attachFile(file, action.signal);
      if (action.signal.aborted) {
        void releaseFile(attachment.id).catch(() => {});
        return;
      }
      if (discard.current) void releaseFile(discard.current).catch(() => {});
      discard.current = attachment.id;
      setFile(attachment);
      setOrder(undefined);
    } catch (error) {
      if (!action.signal.aborted) {
        const fault = explain(error);
        if (fault.status === 401) state.onModelAccessLost(fault);
        else notice(fault.message);
      }
    } finally {
      if (transfer.current === action) {
        transfer.current = null;
        if (!action.signal.aborted) uploading(false);
      }
    }
  }
  function selectModel(m: InputModel) {
    if (!data || !m.ready) return;
    if (m.provider !== "local" && skill && skill.route !== "specialist") {
      notice("这项 Skill 只在本机运行。移除后可以切换提问模型。");
      close();
      return;
    }
    setOrder(undefined);
    choose(
      m.provider === "local"
        ? undefined
        : { model: m, revision: data.revision },
    );
    close();
  }
  function selectSkill(row: InputSkill) {
    if (!row.enabled) return;
    if (row.fixed_question && !validQuestion(row.fixed_question)) {
      close();
      notice("已保存的问题超过 140 字，请到 Skill 库精简后使用。");
      return;
    }
    setOrder(undefined);
    setSkill(row);
    setProject(undefined);
    if (row.fixed_question && !question.trim()) state.edit(row.fixed_question);
    if (row.route !== "specialist") {
      choose(undefined);
      notice("这项 Skill 只在本机运行。");
    } else if (!chosen) {
      notice("本机提供核查指引。选择提问模型可按这项 Skill 解读。");
    }
    if (row.route === "orca") show("projects");
    else close();
  }
  function selectItem(item: InputItem) {
    setOrder(undefined);
    if (menu === "pins") state.retarget({ ...item, scope: "selection" });
    if (menu === "projects") setProject(item);
    close();
  }
  function send() {
    if (!canSubmit || transfer.current) return;
    notice("");
    show(undefined);
    if (!extra) {
      state.send();
      return;
    }
    if (!model || !draft) return;
    state.directSend(
      external ? model.label : "本机",
      (signal) => sendDraft(draft, model, plan, signal, order),
      () => {
        dropFile();
        setSkill(undefined);
        setProject(undefined);
        choose(undefined);
        review.reset();
      },
      (error) => {
        setOrder(undefined);
        notice(error.message);
        review.reset();
        if (error.status === 409) catalog.reload();
      },
    );
  }
  const remote =
    voice.route && voice.route.effective !== "local" ? voice.route : null;
  const issue = state.expired
    ? "会话已变化，请清空草稿后重新提问。"
    : fileInvalid
      ? "附件已过期，请移除后重新选择。"
      : hasConflict
        ? "项目与进度只查所选项目，请先移除原文和附件。"
        : needsQuestion
          ? "这项 Skill 使用已保存的问题。"
          : stale && data
            ? "模型设置已变化，请重新选择。"
            : incompatible
              ? "这项 Skill 只支持本机，请改用本机检索。"
              : invalid
                ? "请使用单行问题，最多 140 字。"
                : review.current?.error?.message || info;
  const modelTitle =
    chosen?.model.provider === "api"
      ? chosen.model.model
      : (chosen?.model.label ?? "本机检索");
  return (
    <div ref={box} className={s.dock}>
      {state.reviewPin && (
        <div className={s.notice} role="status">
          已保留原草稿。
          <button type="button" onClick={state.keepDraft} disabled={locked}>
            保留原选段
          </button>
          <button
            type="button"
            disabled={locked}
            onClick={() => state.retarget(state.originalPin)}
          >
            换成新选段
          </button>
        </div>
      )}
      {state.protectedDraft && (
        <p className={s.notice}>已保存的草稿，可直接发送或新建会话。</p>
      )}
      {state.lockedElsewhere && !state.reviewPin && (
        <p className={s.notice}>仍引用开始输入时的原句。</p>
      )}
      {projectMissing && !menu && (
        <div className={s.notice}>
          <button
            type="button"
            disabled={!editable}
            onClick={() => popup("projects")}
          >
            选择要查的在研项目 ›
          </button>
        </div>
      )}
      {attaching && (
        <p role="status" className={s.notice}>
          正在本机提取文字…
        </p>
      )}
      {!!issue && !recording && (
        <div className={s.notice} role="status">
          {issue}
          {needsQuestion && !state.expired && !hasConflict && !fileInvalid && (
            <button
              type="button"
              disabled={!editable}
              onClick={() => {
                state.edit(fixed);
                notice("");
                focus();
              }}
            >
              换成保存的问题
            </button>
          )}
          {state.expired && (
            <button disabled={busy} type="button" onClick={state.clear}>
              清空草稿
            </button>
          )}
          {review.current?.error && (
            <button
              type="button"
              onClick={() => {
                catalog.reload();
                review.reset();
              }}
            >
              重新核对
            </button>
          )}
          {info.includes("权限") && (
            <DeskLink href={route("permissions")}>前往权限管理</DeskLink>
          )}
          {info.includes("Skill 库") && (
            <DeskLink href={route("skills")}>前往 Skill 库</DeskLink>
          )}
          {info.includes("语音") && (
            <DeskLink href={route("models")}>语音设置</DeskLink>
          )}
        </div>
      )}
      {external && !recording && (
        <details
          className={s.coverage}
          key={chosen.revision + chosen.model.provider}
        >
          <summary>
            <span title={chosen.model.model}>{chosen.model.model}</span> ·{" "}
            {chosen.model.metered ? "按量调用" : "使用订阅"} ·{" "}
            {staged
              ? plan
                ? "问题" +
                  (plan.quotes.length
                    ? "、" + plan.quotes.length + " 条原句"
                    : "") +
                  (skill ? "、Skill" : "")
                : review.current?.error
                  ? "核对失败"
                  : [
                      "问题",
                      current && "选段",
                      file && "文件节选",
                      skill && "Skill",
                    ]
                      .filter(Boolean)
                      .join("、")
              : "仅本次问题"}
          </summary>
          <div>
            发送到 {chosen.model.target}
            。请只提交可公开的内容。不会附带历史或文件名。
            {staged &&
              draft &&
              !plan &&
              !review.current?.error &&
              "正在本机核对发送范围。"}
            {plan?.partial && "文件较长，只选取下列节选。"}
            {plan?.instruction && <p>{plan.instruction}</p>}
            {plan?.quotes.map((q) => (
              <blockquote key={q.ref}>{q.text}</blockquote>
            ))}
          </div>
        </details>
      )}
      {order && !recording && (
        <div className={s.notice} role="status">
          {staleOrder
            ? "提问、节选或设置已变化，请重新核对排序。"
            : "另发问题和节选给 " +
              order.title +
              " · " +
              order.route.model +
              "，可能额外计费。"}
          <button
            type="button"
            disabled={!editable}
            onClick={() => {
              setOrder(undefined);
              notice("");
            }}
          >
            移除排序
          </button>
        </div>
      )}
      {remote && !recording && (
        <p className={s.route}>
          <span title={routeName(remote)}>{routeName(remote)}</span> ·
          停止时发送录音，可能计费
        </p>
      )}
      <div className={s.field}>
        {menu && editable && (
          <InputMenu
            id={id}
            active={menu}
            close={close}
            open={popup}
            data={data}
            provider={chosen?.model.provider ?? "local"}
            choose={selectItem}
            status={catalog.error?.message ?? ""}
            refresh={catalog.reload}
            attachment={
              file && !fileInvalid
                ? {
                    draft,
                    preview: plan,
                    permit: order,
                    error: review.current?.error?.message,
                    choose: (p) => {
                      setOrder(p);
                      close();
                    },
                    models: () => popup("models"),
                  }
                : undefined
            }
            selectModel={selectModel}
            selectSkill={selectSkill}
            upload={() => {
              show(undefined);
              picker.current?.click();
            }}
          />
        )}
        <input
          hidden
          type="file"
          ref={picker}
          accept=".pdf,.txt,.md,.markdown,.docx"
          aria-label="选择临时附件"
          onChange={(e) => {
            const f = e.currentTarget.files?.[0];
            e.currentTarget.value = "";
            if (f) void upload(f);
          }}
        />
        {hasMaterials && (
          <div className={s.tags}>
            {current && (
              <Tag
                kind="pin"
                text={current.label}
                disabled={locked || protectedDraft}
                remove={() => state.retarget(null)}
              />
            )}
            {file && (
              <div className={s.file}>
                <Tag
                  kind="file"
                  text={file.filename}
                  disabled={locked}
                  remove={dropFile}
                />
                <button
                  type="button"
                  aria-expanded={menu === "order"}
                  aria-label="查看文件节选与额外排序方式"
                  disabled={!editable || fileInvalid}
                  onClick={() => popup("order")}
                >
                  {order ? "查看排序" : "节选与排序"}
                  <CaretDown size={12} aria-hidden />
                </button>
              </div>
            )}
            {skill && (
              <Tag
                kind="skill"
                text={skill.name}
                disabled={locked}
                remove={() => {
                  setOrder(undefined);
                  setSkill(undefined);
                  setProject(undefined);
                  notice("");
                }}
              />
            )}
            {project && (
              <Tag
                kind="project"
                text={project.label}
                disabled={locked}
                remove={() => setProject(undefined)}
              />
            )}
          </div>
        )}
        {recording ? (
          <Recording voice={voice} />
        ) : (
          <div className={s.write}>
            <textarea
              rows={1}
              aria-label="输入问题"
              placeholder="选一段原文提问，或用 @ 调用 Skill"
              readOnly={!editable}
              autoComplete="off"
              spellCheck={false}
              autoCapitalize="off"
              ref={input}
              value={question}
              aria-invalid={invalid}
              onFocus={() => show(undefined)}
              onChange={(e) => {
                const next = e.currentTarget.value;
                const pos = e.currentTarget.selectionStart;
                if (!(e.nativeEvent as InputEvent).isComposing) {
                  if (
                    next.length === question.length + 1 &&
                    /[@＠]/u.test(next[pos - 1] ?? "") &&
                    canMention(next.slice(0, pos - 1))
                  ) {
                    popup("skills");
                    return;
                  }
                }
                setOrder(undefined);
                state.edit(next);
                notice("");
              }}
              onKeyDown={(e) => {
                if (e.nativeEvent.isComposing || e.keyCode === 229 || !editable)
                  return;
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  if (!e.repeat) send();
                }
                if (
                  e.key === "@" &&
                  canMention(question.slice(0, e.currentTarget.selectionStart))
                ) {
                  e.preventDefault();
                  if (!e.repeat) popup("skills");
                }
              }}
            />
            {state.hasDraft && (
              <button
                type="button"
                aria-label="清空草稿"
                title="清空草稿"
                onClick={() => {
                  setOrder(undefined);
                  state.clear();
                }}
                disabled={busy}
              >
                <XIcon aria-hidden size={13} />
              </button>
            )}
          </div>
        )}
        <div className={s.controls}>
          <button
            aria-controls={menu === "add" ? id : undefined}
            aria-label="添加内容"
            type="button"
            disabled={!editable}
            aria-expanded={menu === "add"}
            onClick={() => popup("add")}
            title="添加文件、引用原文或调用 Skill"
          >
            <Icon name="plus" />
          </button>
          <button
            aria-controls={menu === "skills" ? id : undefined}
            aria-label="调用 Skill"
            type="button"
            aria-expanded={menu === "skills"}
            onClick={() => popup("skills")}
            disabled={!editable}
            title="调用 Skill"
          >
            <AtIcon size={21} weight="bold" aria-hidden />
          </button>
          <span className={s.grow} />
          <button
            className={s.choose}
            type="button"
            disabled={!editable}
            aria-label={"选择提问模型，当前" + modelTitle}
            aria-controls={menu === "models" ? id : undefined}
            aria-expanded={menu === "models"}
            title={
              "本次提问 · " +
              (chosen
                ? chosen.model.label + " · " + chosen.model.model
                : modelTitle)
            }
            onClick={() => popup("models")}
          >
            <span>{modelTitle}</span>
            <i aria-hidden className={s.down} />
          </button>
          {recording ? (
            <button
              type="button"
              className={s.stop}
              aria-label={
                recording.phase === "stopped"
                  ? "转写这段录音"
                  : "停止录音并转写"
              }
              disabled={
                recording.phase === "opening" || recording.phase === "working"
              }
              onClick={voice.stop}
            >
              <i />
            </button>
          ) : (
            <button
              type="button"
              disabled={!editable}
              className={s.mic}
              title={"语音输入 · " + (remote ? routeName(remote) : "本机")}
              aria-label="开始语音输入"
              onClick={() => {
                show(undefined);
                void voice.start();
              }}
            >
              <Icon name="voice" />
            </button>
          )}
          <button
            className={s.send}
            type="button"
            onClick={send}
            aria-label="发送问题"
            disabled={!canSubmit}
            title={"发送 · " + modelTitle + "（回车）"}
          >
            <Icon name="send" />
          </button>
        </div>
      </div>
    </div>
  );
}

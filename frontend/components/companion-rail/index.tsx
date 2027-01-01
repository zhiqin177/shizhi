"use client";

import { useId, useLayoutEffect, useRef, useState } from "react";
import { HistoryPanel, Icon, Panel, VoiceExercise } from "./panels";
import { targetLabel, useCompanion, type RailOptions } from "./use-companion";
import { validQuestion, type Turn } from "./contracts";
import s from "./rail.module.css";
import { ModelAnswer } from "./model-answer";
import { AttachedFigure } from "./figures";
import { VoiceButton } from "./voice-input";
import { InputDock } from "./input-dock";
import { LocalReadout } from "../desktop-readout";

export { exactRange } from "./contracts";
export type { CompanionPin, CompanionLocation } from "./contracts";
export type CompanionRailProps = RailOptions & {
  /** Change on login/logout or permission changes. Never pass a credential. */
  sessionKey: string | number;
};
type Rail = ReturnType<typeof useCompanion>;

/** Keep the same instance across Today and reader views inside the signed-in desktop. */
export function CompanionRail({ sessionKey, ...options }: CompanionRailProps) {
  return (
    <RailView
      key={JSON.stringify([sessionKey, !!options.allowLibraryLookup])}
      {...options}
    />
  );
}

const verdict = {
  evidence: "相关原文",
  partial: "只有部分依据",
  conflict: "原文有冲突",
  empty: "没有找到依据",
  clarify: "请补充问题",
};

function ReplyLabel() {
  return (
    <div className={s.replyLabel}>
      <Icon name="spark1" />
      拾知伴读<span>本机查证</span>
    </div>
  );
}

function Message({ turn, state }: { turn: Turn; state: Rail }) {
  const warning = turn.status === "no_evidence" || turn.status === "clarify";
  return (
    <div className={s.exchange}>
      <p className={s.question}>{turn.question}</p>
      <div className={s.answer}>
        <ReplyLabel />
        <p data-warning={warning}>
          {warning && <Icon name="alert" />}
          {turn.message}
        </p>
        {turn.citation && (
          <>
            <blockquote>{turn.citation.quote}</blockquote>
            <button
              type="button"
              disabled={state.busy}
              className={s.link}
              onClick={() => state.locate(turn)}
            >
              <Icon name="link" />
              <span>
                {turn.origin_kind === "manual" ? "本人修订" : "查证原句"} ·{" "}
                {targetLabel(state.target).replace(/^会话 · /, "")}
              </span>
              <Icon name="right" />
            </button>
          </>
        )}
        {state.voiceInput &&
          !state.busy &&
          !state.problem &&
          !state.reviewPin && (
            <LocalReadout
              className={s.chip}
              scope={state.voiceKey}
              text={[turn.message, turn.citation?.quote]
                .filter(Boolean)
                .join("。")}
            />
          )}
        {state.modelReading && state.sessionVersion && state.dialogue && (
          <ModelAnswer
            key={state.voiceKey}
            scope={state.voiceKey}
            evidence={{
              kind: "turn",
              version: state.sessionVersion,
              dialogue: state.dialogue,
              turn,
            }}
            disabled={!state.ready}
            locate={state.locate}
            onAccessLost={state.onModelAccessLost}
          />
        )}
        {turn.sources.map((source, i) => (
          <small key={i} className={s.hint}>
            {source.locator}
          </small>
        ))}
      </div>
    </div>
  );
}

function Timeline({ state, page }: { state: Rail; page: RailOptions["page"] }) {
  const box = useRef<HTMLDivElement>(null);
  const { dialogue: d, result, offset, problem, busy, exchange } = state;
  const solo =
    state.direct &&
    state.target?.kind === "library" &&
    state.focus !== "library";
  useLayoutEffect(() => {
    const node = box.current;
    if (node) node.scrollTop = offset ? 0 : node.scrollHeight;
  }, [d?.id, d?.turn_count, result, offset, problem, exchange]);
  return (
    <div
      ref={box}
      className={s.log}
      tabIndex={0}
      role="region"
      aria-label="伴读消息"
    >
      {busy && (
        <p className={s.hint} role="status">
          {state.submitting
            ? "正在等待" + state.submitting + "的结果…"
            : "正在核对本机记录…"}
        </p>
      )}
      {problem && (
        <div className={s.feedback}>
          <p role="alert">
            <Icon name="alert" />
            {problem.message}
          </p>
          {problem.reload && (
            <button type="button" className={s.chip} onClick={state.reload}>
              重新读取
            </button>
          )}
        </div>
      )}
      {d?.more && (
        <button
          type="button"
          className={s.chip}
          disabled={busy}
          onClick={() => state.readPage(offset + 20)}
        >
          查看更早的对话
        </button>
      )}
      {!problem &&
        !busy &&
        d?.pin.figures.map((card, i) => (
          <AttachedFigure
            key={[
              d.id,
              d.pin.id,
              d.pin.version,
              d.pin.current_version,
              card.id,
              card.version,
            ].join(".")}
            pin={d.pin}
            card={card}
            number={i + 1}
          />
        ))}
      <div role="log" aria-label="问答记录" aria-relevant="additions">
        {d?.turns.map((turn) => (
          <Message key={turn.id} turn={turn} state={state} />
        ))}
        {exchange && (
          <div className={s.exchange}>
            <p className={s.question}>{exchange.question}</p>
            <div className={s.answer}>
              <div className={s.replyLabel}>
                <Icon name="spark1" />
                拾知伴读<span>{exchange.value.model || "仅本机"}</span>
              </div>
              <p
                data-warning={exchange.value.kind === "insufficient"}
                className={s.inputReply}
              >
                {exchange.value.answer}
              </p>
              {exchange.value.quotes.map((q) => (
                <blockquote key={q.ref}>{q.text}</blockquote>
              ))}
              {exchange.value.partial && (
                <small className={s.hint}>
                  只核对了所列文件节选，未覆盖整份文件。
                </small>
              )}
              {exchange.value.kind === "general" && (
                <small className={s.hint}>模型直接作答，未查本机资料。</small>
              )}
              {exchange.value.kind === "skill" && (
                <small className={s.hint}>
                  已在本机生成核查指引，未投递任务。
                </small>
              )}
              {!busy && (
                <LocalReadout
                  className={s.chip}
                  scope={state.voiceKey}
                  text={[
                    exchange.value.answer,
                    ...exchange.value.quotes.map((q) => q.text),
                  ].join("。")}
                />
              )}
              <small className={s.hint}>仅显示本次结果，不加入历史。</small>
            </div>
          </div>
        )}
        {result && (
          <div className={s.exchange}>
            <p className={s.question}>{result.question}</p>
            <div className={s.answer}>
              <ReplyLabel />
              <strong data-warning={result.answer.status !== "evidence"}>
                {verdict[result.answer.status]}
              </strong>
              <p>{result.answer.message}</p>
              {result.answer.items.map((item) => (
                <div key={[item.id, item.start, item.end].join(":")}>
                  <blockquote>{item.quote}</blockquote>
                  <button
                    type="button"
                    disabled={busy}
                    className={s.link}
                    data-warning={result.answer.status !== "evidence"}
                    onClick={() => state.locate(item)}
                  >
                    <Icon
                      name={
                        result.answer.status === "evidence" ? "link" : "alert"
                      }
                    />
                    <span>{item.title} · 核对原文</span>
                    <Icon
                      name={
                        result.answer.status === "evidence" ? "right" : "right1"
                      }
                    />
                  </button>
                </div>
              ))}
              {state.voiceInput && !busy && !problem && (
                <LocalReadout
                  className={s.chip}
                  scope={state.voiceKey}
                  text={[
                    result.answer.message,
                    ...result.answer.items.map((item) => item.quote),
                  ].join("。")}
                />
              )}
              {state.modelReading && (
                <ModelAnswer
                  key={state.voiceKey + ":" + state.lookupRun}
                  scope={state.voiceKey + ":" + state.lookupRun}
                  evidence={{ kind: "library", answer: result.answer }}
                  disabled={!state.ready}
                  locate={state.locate}
                  onAccessLost={state.onModelAccessLost}
                />
              )}
              <small className={s.hint}>只显示本次查证，不加入会话。</small>
            </div>
          </div>
        )}
      </div>
      {offset > 0 && (
        <button
          type="button"
          className={s.chip}
          disabled={busy}
          onClick={() => state.readPage(offset - 20)}
        >
          查看较新的对话
        </button>
      )}
      {!problem && !busy && !d?.turns.length && !result && !exchange && (
        <div className={s.empty}>
          {state.target && !solo ? <ReplyLabel /> : <h3>从一处原文开始</h3>}
          {state.focus === "library" ? (
            <p>
              输入要查的人、事或时间。我会从本机资料库找原句，列出各自的出处。每次只查一个问题。
            </p>
          ) : state.target && !solo ? (
            <p>
              可以问这段话的含义、依据或限制。提问后，问题和引用会保存在本机。
            </p>
          ) : (
            <p>
              {state.direct
                ? "选中原句提问，或查本机资料。用 ＋ 添加文件，输入 @ 调用 Skill。"
                : page === "today"
                  ? state.voiceInput
                    ? "选中原句来提问，或用语音查本机资料库。转写后可以修改，再决定是否提问。"
                    : "打开文章，选中想问的句子。也可以先用下方的示例试一遍语音提问。"
                  : "选中并确认一段原文，就可以带着出处提问。"}
            </p>
          )}
          {(!state.target || solo) &&
            state.canSwitch &&
            state.libraryAvailable && (
              <button
                type="button"
                className={s.link}
                onClick={() => state.change("library")}
              >
                查本机资料库
                <Icon name="next" />
              </button>
            )}
        </div>
      )}
      {state.invalidPin && (
        <p role="alert" className={s.warn}>
          选段信息不完整，请重新选择原文。
        </p>
      )}
    </div>
  );
}

function Composer({ state, onVoice }: { state: Rail; onVoice: () => void }) {
  const input = useRef<HTMLTextAreaElement>(null);
  const info = useId();
  const {
    target,
    ready,
    question,
    expired,
    protectedDraft,
    transcript,
    approved,
    hasDraft,
    busy,
  } = state;
  const invalid = !!question && !validQuestion(question);
  const label = targetLabel(target);
  const canType = state.canType;
  const example =
    target?.kind === "dialogue" ? "有什么局限？" : "这句话是什么意思？";
  const library = target?.kind === "library";
  function enter(text: string, mode: "text" | "transcript") {
    state.edit(text, mode);
    input.current?.focus({ preventScroll: true });
  }
  return (
    <div className={s.composer}>
      {state.canSwitch && (
        <div className={s.tools}>
          {!target && !state.invalidPin && !state.voiceInput && (
            <button type="button" className={s.chip} onClick={onVoice}>
              <span>示例</span>扫描件也能回查脚注吗？
              <Icon name="next" />
            </button>
          )}
          {state.differentPin && state.dialogue && (
            <button
              type="button"
              className={s.chip}
              onClick={() => state.change("new")}
            >
              改问当前选段
              <Icon name="next" />
            </button>
          )}
          {state.focus !== "current" && state.hasCurrent && (
            <button
              type="button"
              className={s.chip}
              onClick={() => state.change("current")}
            >
              回到会话
            </button>
          )}
          {state.libraryAvailable && target && !library && (
            <button
              type="button"
              className={s.chip}
              onClick={() => state.change("library")}
            >
              查本机资料库
              <Icon name="next" />
            </button>
          )}
          {library && (
            <button
              type="button"
              className={s.chip}
              onClick={() => state.change("new")}
            >
              退出查证
            </button>
          )}
          {target &&
            !library &&
            !protectedDraft &&
            !state.differentPin &&
            !state.libraryAvailable && (
              <button
                type="button"
                className={s.chip}
                onClick={() => enter(example, "text")}
              >
                {example}
                <Icon name="next" />
              </button>
            )}
        </div>
      )}
      {state.reviewPin && (
        <div className={s.feedback} role="status">
          <p>你选了另一段原文。原草稿已保留，尚未切换提问对象。</p>
          <button
            type="button"
            className={s.chip}
            onClick={state.keepDraft}
            disabled={busy}
          >
            保留原草稿继续
          </button>
          <button
            type="button"
            className={s.chip}
            onClick={state.clear}
            disabled={busy}
          >
            清空草稿并问新选段
          </button>
        </div>
      )}
      {!state.reviewPin && state.lookupPaused && (
        <p role="status" className={s.hint}>
          {hasDraft
            ? "查证草稿留在今日。回到今日继续，或清空草稿。"
            : "已打开原文。退出查证即可围绕选段提问。"}
        </p>
      )}
      {expired && (
        <p role="alert" className={s.warn}>
          原会话版本已变化。请核对记录，再清空旧草稿重新提问。
        </p>
      )}
      {!state.reviewPin && state.lockedElsewhere && ready && !expired && (
        <p className={s.warn} role="status">
          草稿仍关联开始输入时的选段。
        </p>
      )}
      {protectedDraft && (
        <p className={s.hint}>已保存的草稿。可以按原样提问，或新建会话。</p>
      )}
      <div className={s.field}>
        <div className={s.scope}>
          <Icon name="link1" />
          <span title={label}>{label}</span>
          {hasDraft ? (
            <button
              type="button"
              className={s.plain}
              onClick={state.clear}
              disabled={busy}
            >
              清空草稿
            </button>
          ) : (
            <small>
              {ready && !target && !state.voiceInput
                ? "示例 · 不录音"
                : "仅本机"}
            </small>
          )}
        </div>
        <textarea
          rows={1}
          ref={input}
          value={question}
          autoComplete="off"
          spellCheck={false}
          readOnly={!canType}
          aria-invalid={invalid}
          aria-describedby={info}
          aria-label={transcript ? "核对转写文字" : "输入问题"}
          placeholder={
            busy
              ? "正在核对本机记录…"
              : !ready
                ? "本机伴读暂不可用"
                : !target
                  ? state.voiceInput
                    ? state.libraryAvailable
                      ? "查本机资料，或选一段原文提问"
                      : "选中原句，点「用原句问伴读」"
                    : "先选原文，或试用语音示例"
                  : transcript
                    ? "粘贴已有转写，可先修改"
                    : library
                      ? "输入要核对的问题"
                      : "输入问题，或粘贴转写文字"
          }
          onChange={(e) => state.edit(e.currentTarget.value)}
          onKeyDown={(e) => {
            if (
              e.key !== "Enter" ||
              e.nativeEvent.isComposing ||
              e.keyCode === 229
            )
              return;
            e.preventDefault();
            if (
              !transcript &&
              !protectedDraft &&
              !e.repeat &&
              !e.shiftKey &&
              !e.ctrlKey &&
              !e.altKey &&
              !e.metaKey
            )
              state.send();
          }}
        />
        <div id={info} className={s.hints}>
          {invalid && (
            <p role="alert" className={s.warn}>
              {[...question].length > 140
                ? "问题最多 140 字。"
                : "请填写一行有效文字，去掉换行和控制字符。"}
            </p>
          )}
          {transcript && state.voiceInput && (
            <p role="status" className={s.hint}>
              请核对文字，可直接修改。勾选后再点发送。
            </p>
          )}
          {transcript && (
            <label className={s.check}>
              <input
                type="checkbox"
                checked={approved}
                disabled={!canType || !validQuestion(question)}
                onChange={(e) => state.approve(e.currentTarget.checked)}
              />
              已核对转写，按这段文字提问
            </label>
          )}
          {hasDraft && !invalid && !transcript && !expired && (
            <small>
              {[...question].length} / 140 ·{" "}
              {library ? "只读查证" : "提问后保存在本机"}
            </small>
          )}
        </div>
        <div className={s.controls}>
          {state.voiceInput ? (
            <VoiceButton
              key={state.voiceKey}
              scope={
                target
                  ? label
                  : state.libraryAvailable && !state.invalidPin
                    ? "本机资料库 · 单次查证"
                    : ""
              }
              hasText={!!question.trim()}
              disabled={
                !ready ||
                expired ||
                protectedDraft ||
                state.lookupPaused ||
                state.reviewPin
              }
              accept={state.acceptVoice}
            />
          ) : (
            <button
              type="button"
              className={s.voice}
              aria-label="语音示例，语音助手，不录音"
              title="试用语音示例，不录音"
              onClick={onVoice}
            >
              <span>
                <Icon name="voice" />
              </span>
              语音示例
            </button>
          )}
          {canType && (!library || (state.voiceInput && transcript)) && (
            <button
              type="button"
              className={s.plain}
              onClick={() =>
                enter(question, transcript ? "text" : "transcript")
              }
              disabled={transcript && !!question}
            >
              {transcript ? "改用文字" : "粘贴转写"}
            </button>
          )}
          <button
            type="button"
            className={s.send}
            disabled={!state.canSend}
            onClick={state.send}
            aria-label={
              library
                ? "查证问题"
                : transcript
                  ? "确认转写并提问"
                  : "向伴读提问"
            }
            title={library ? "查证问题" : "向伴读提问"}
          >
            <Icon name="send" />
          </button>
        </div>
      </div>
    </div>
  );
}

function RailView(options: RailOptions) {
  const state = useCompanion(options);
  const [exercise, show] = useState(false);
  const reason = state.hasDraft ? "请先发送或清空草稿" : undefined;
  return (
    <aside className={s.rail} aria-label="语音助手与伴读">
      <header className={s.heading}>
        <Icon name="spark" />
        <div>
          <small>
            {state.focus === "library"
              ? "语音助手 · 单次查证"
              : options.page === "today"
                ? "拾知伴读 · 今日"
                : "伴读 · 语音助手"}
          </small>
          <h2>
            {state.focus === "library"
              ? "跨资料查证"
              : options.page === "today"
                ? "语音助手"
                : "阅读中的问题"}
          </h2>
        </div>
        <button
          type="button"
          className={s.round}
          aria-label="切换会话"
          title={reason ?? "切换会话"}
          disabled={!state.canSwitch}
          onClick={state.list}
        >
          <Icon name="history" />
        </button>
        <button
          type="button"
          className={s.round}
          aria-label="新会话"
          title={reason ?? "新会话"}
          disabled={!state.canSwitch}
          onClick={() => (state.direct ? state.fresh() : state.change("new"))}
        >
          <Icon name="plus" />
        </button>
      </header>
      <Timeline state={state} page={options.page} />
      {state.direct ? (
        !state.problem?.denied && (
          <InputDock key={state.dockKey} state={state} />
        )
      ) : (
        <Composer state={state} onVoice={() => show(true)} />
      )}
      {exercise && <VoiceExercise onClose={() => show(false)} />}
      {state.history && (
        <HistoryPanel
          topics={state.history}
          busy={state.busy}
          onClose={state.closeHistory}
          onSelect={state.open}
          onNew={() => state.change("new")}
          onMore={state.list}
        />
      )}
      {state.source && (
        <Panel
          title="核对原句"
          icon="spark-3729"
          onClose={state.closeSource}
          footer={
            <button
              type="button"
              className={s.primary}
              onClick={state.closeSource}
            >
              回到阅读
            </button>
          }
        >
          <strong>{state.source.title}</strong>
          <p className={s.hint}>
            {state.source.origin === "manual" ? "本人修订" : "本机原文"} · 第{" "}
            {state.source.start + 1} 至 {state.source.end} 字
          </p>
          <blockquote>{state.source.quote}</blockquote>
        </Panel>
      )}
    </aside>
  );
}

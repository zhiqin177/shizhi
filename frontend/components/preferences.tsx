"use client";
import { libraryReading } from "@/lib/reading-navigation";
import { useState } from "react";
import Link from "next/link";
import { journal, type Choices, type PrefInput } from "@/lib/journal";
import {
  checkedPreferences,
  horizon,
  splitTopics,
  preferencesDraft,
  type Draft,
} from "@/lib/preferences";
import { stamp } from "@/lib/calendar";
import { useRead, useAction, useDirty } from "./use-work";
import { Confirm, Heading, ReadState, Result, Workspace } from "./work";
import { CaretRight, Pause, SlidersHorizontal, Trash, X } from "./icons";

import { PersonalOptions, TopicEditor } from "./reading-settings-personal";
import s from "./reading-settings.module.css";

const transitions = {
  save: {
    title: "确认保存并启用？",
    action: "确认保存",
    message: "已保存并启用阅读偏好。",
  },
  pause: {
    title: "暂停使用这些偏好？",
    action: "确认暂停",
    message: "已暂停。保存的偏好仍在，当前使用默认排序和临期范围。",
  },
  resume: {
    title: "恢复使用这些偏好？",
    action: "确认恢复",
    message: "已恢复使用保存的偏好。",
  },
  clear: {
    title: "清空偏好？",
    action: "确认清空",
    message: "已清空偏好。保留项目、研究、简报和收藏。",
  },
};
type Operation = keyof typeof transitions;
const states = { active: "正在使用", empty: "使用默认值", paused: "已暂停" };
function Summary({ choices, days }: { choices: PrefInput; days: number }) {
  return (
    <dl className="edition-facts choices-summary">
      <div>
        <dt>优先阅读</dt>
        <dd>{choices.prefer.join("、") || "未指定"}</dd>
      </div>
      <div>
        <dt>减少推荐</dt>
        <dd>{choices.reduce.join("、") || "未指定"}</dd>
      </div>
      <div>
        <dt>临期范围</dt>
        <dd>{horizon(choices.days, days)}</dd>
      </div>
    </dl>
  );
}
function Form({
  data,
  done,
  embedded,
}: {
  data: Choices;
  embedded: boolean;
  done: (value: Choices, msg: string) => void;
}) {
  const original = preferencesDraft(data);
  const [draft, edit] = useState<Draft>(original);
  const [plan, select] = useState<Operation>();
  const [adding, add] = useState(false);
  const dirty =
    draft.days !== original.days ||
    draft.prefer !== original.prefer ||
    draft.reduce !== original.reduce;
  useDirty(dirty);
  const action = useAction();
  const parsed = checkedPreferences(draft);
  const change =
    (name: keyof Draft) => (event: React.ChangeEvent<HTMLInputElement>) =>
      edit({ ...draft, [name]: event.target.value });
  function chips(name: "prefer" | "reduce") {
    const tags = splitTopics(draft[name]);
    if (!tags.length) return null;
    return (
      <div className="topic-tokens">
        {tags.map((tag, i) => (
          <button
            key={i}
            type="button"
            aria-label={"移除主题 " + tag}
            onClick={() => {
              edit({
                ...draft,
                [name]: tags.filter((_, n) => n !== i).join("，"),
              });
            }}
          >
            <span>{tag}</span>
            <X size={14} aria-hidden />
          </button>
        ))}
        <span>{tags.length} / 6</span>
      </div>
    );
  }
  const turn = plan ? transitions[plan] : null;
  function save() {
    if (!plan || !turn) return;
    const version = data.version;
    const finish = (value: Choices) => done(value, turn!.message);
    if (plan === "save") {
      if ("value" in parsed)
        void action.submit(() => journal.choose(version, parsed.value), finish);
    } else if (plan === "clear")
      void action.submit(() => journal.clear(version), finish);
    else
      void action.submit(
        () => journal.pause(version, plan === "pause"),
        finish,
      );
  }
  return (
    <>
      {embedded && (
        <Heading
          title="个人偏好"
          subtitle="只保存经你确认的主题和提醒设置。临时要求不会加入长期偏好。"
        >
          <button
            type="button"
            className="work-button"
            disabled={dirty || action.disabled}
            aria-haspopup="dialog"
            onClick={() => add(true)}
          >
            ＋ 添加偏好
          </button>
        </Heading>
      )}
      {adding && (
        <TopicEditor
          data={data}
          close={() => add(false)}
          apply={(next) => {
            edit(next);
            add(false);
            select("save");
          }}
        />
      )}
      <div className="work-cols">
        <form
          className="work-panel work-stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (dirty && "value" in parsed) select("save");
          }}
        >
          <div>
            <h2>
              <SlidersHorizontal aria-hidden size={21} />
              阅读偏好
            </h2>
            <p>每栏最多 6 个主题，用逗号分隔。减少推荐的内容仍可查到。</p>
          </div>
          <label className="work-field">
            优先阅读
            <input
              value={draft.prefer}
              autoComplete="off"
              placeholder="如 语音交互，模型评测"
              maxLength={230}
              onChange={change("prefer")}
            />
          </label>
          {chips("prefer")}
          <label className="work-field">
            减少推荐
            <input
              value={draft.reduce}
              autoComplete="off"
              placeholder="如 图像生成"
              maxLength={230}
              onChange={change("reduce")}
            />
          </label>
          {chips("reduce")}
          <label className="work-field">
            提前几天标为临期
            <input
              className="days-field"
              value={draft.days}
              inputMode="numeric"
              placeholder={"默认 " + data.default_days + " 天"}
              autoComplete="off"
              maxLength={3}
              onChange={change("days")}
            />
            <small>
              填 0 到 30
              的整数，留空使用默认值。这只影响提示，项目截止日保持不变。
            </small>
          </label>
          <div
            className="scope-choices reminder-presets"
            role="group"
            aria-label="常用临期范围"
          >
            {["", "0", "1", "3", "7"].map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={draft.days === value}
                onClick={() => edit({ ...draft, days: value })}
              >
                {value === "" ? "默认" : value === "0" ? "当天" : value + " 天"}
              </button>
            ))}
          </div>
          {dirty && "value" in parsed && (
            <p className="quiet" role="status">
              修改尚未保存 · {horizon(parsed.value.days, data.default_days)}
            </p>
          )}
          {dirty && "error" in parsed && (
            <div className="error-line" role="alert">
              {parsed.error}
            </div>
          )}
          <div className="work-actions">
            <button
              className="work-button"
              disabled={!dirty || "error" in parsed || action.busy}
            >
              核对并保存
            </button>
            {dirty && (
              <button
                type="button"
                className="outline-action"
                onClick={() => edit(original)}
              >
                放弃修改
              </button>
            )}
          </div>
        </form>
        <aside className="work-stack" aria-label="当前阅读偏好">
          <section className="work-panel">
            <h2>
              已确认的偏好{" "}
              <span
                className={
                  "work-badge" + (data.state === "active" ? "" : " plain")
                }
              >
                {states[data.state]}
              </span>
            </h2>
            <Summary choices={data} days={data.default_days} />
            {data.confirmed_at !== null ? (
              <>
                <p className="quiet">
                  {stamp(data.confirmed_at)} 确认。{data.basis}
                </p>
                {data.state === "paused" && (
                  <p>
                    暂停期间按默认顺序阅读，临期范围为 {data.default_days} 天。
                  </p>
                )}
                <div className="work-actions">
                  <button
                    className="outline-action"
                    disabled={dirty}
                    onClick={() =>
                      select(data.state === "paused" ? "resume" : "pause")
                    }
                  >
                    {data.state === "active" && <Pause aria-hidden />}
                    {data.state === "paused" ? "恢复使用" : "暂停使用"}
                  </button>
                  <button
                    className="text-link"
                    disabled={dirty}
                    onClick={() => select("clear")}
                  >
                    <Trash aria-hidden />
                    清空偏好
                  </button>
                </div>
                {dirty && <p className="quiet">请先保存或放弃本次修改。</p>}
              </>
            ) : (
              <p>只保存你填写并确认的设置，不根据阅读记录推断兴趣。</p>
            )}
          </section>
          <section className="work-aside">
            <strong>概念和问答</strong>
            <p>
              已授权的研究问答留在知识库，按问题回查原文。这里的偏好不影响明确搜索和往期简报。
            </p>
            <Link href={libraryReading} className="desk-cta" prefetch={false}>
              打开知识库 <CaretRight aria-hidden />
            </Link>
          </section>
        </aside>
      </div>
      {plan && turn && (
        <Confirm
          title={turn.title}
          danger={plan === "clear"}
          action={turn.action}
          submit={save}
          close={() => {
            action.clear();
            select(undefined);
          }}
          busy={action.busy}
          blocked={action.blocked}
          error={action.error}
        >
          <p>
            {plan === "clear"
              ? "将删除这些偏好，恢复默认排序和临期范围。项目、知识库和简报会保留。"
              : plan === "pause"
                ? "暂停后按默认顺序阅读，已有偏好留在本机，随时可恢复。"
                : embedded
                  ? "确认后启用整组偏好，用于推荐和临期提示。不会更改项目期限、已发布的简报或明确搜索的排序。"
                  : "这些设置将影响实时阅读、AI 观察和以后出刊的内容顺序与临期提示。明确搜索仍按原规则进行。"}
          </p>
          <Summary
            choices={plan === "save" && "value" in parsed ? parsed.value : data}
            days={data.default_days}
          />
        </Confirm>
      )}
    </>
  );
}
export function PreferenceSettings({
  embedded = false,
}: { embedded?: boolean } = {}) {
  const { data, error, install, reload } = useRead(
    "preferences",
    journal.preferences,
  );
  const [message, notice] = useState("");
  const content = !data ? (
    <ReadState error={error} reload={reload} />
  ) : (
    <>
      {!embedded && (
        <Heading
          title="偏好与记忆"
          subtitle="决定先读什么，随时查看、更正或清空你确认过的偏好。"
        />
      )}
      <Result>{message}</Result>
      <Form
        embedded={embedded}
        key={data.version}
        data={data}
        done={(value, msg) => {
          install(value);
          notice(msg);
        }}
      />
    </>
  );
  return embedded ? (
    <section className={s.personal}>
      {content}
      <PersonalOptions />
    </section>
  ) : (
    content
  );
}
export function PreferencesPage() {
  return (
    <Workspace section="preferences">
      <PreferenceSettings />
    </Workspace>
  );
}

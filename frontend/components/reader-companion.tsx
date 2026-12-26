"use client";
import { useState } from "react";
import { ReadState } from "./work";
import { useAction, useRead } from "./use-work";
import { ActionNotice, Blank } from "./read-ui";
import { ReadError } from "@/lib/client";
import * as api from "@/lib/reader-data";
import type { Active, Detail, Passage, Target, Cite } from "@/lib/reader-data";
import type { z } from "zod";

type Select = (target: Target) => void;
const verdict = {
  evidence: "找到依据",
  partial: "只有部分依据",
  conflict: "原文有冲突",
  empty: "缺少原文",
  clarify: "请补充问题",
};
export function LibraryQuestion({
  open,
  project,
}: {
  open: Select;
  project?: string;
}) {
  return <AskBox key={project || "all"} project={project} open={open} />;
}
function AskBox({ open, project }: { open: Select; project?: string }) {
  const [question, write] = useState("");
  const [result, show] = useState<z.infer<typeof api.answer>>();
  const action = useAction();
  function locate(c: Cite) {
    void action.submit(async () => {
      const src = await api.post("library/ask/reference", api.origin, c);
      if (
        src.id !== c.id ||
        src.edition_id !== c.edition_id ||
        src.start !== c.start ||
        src.end !== c.end ||
        src.version !== c.version ||
        src.quote !== c.quote ||
        !api.exact(src.body, c)
      )
        throw new ReadError("stale", 409);
      const key = "entry:" + c.id;
      return {
        scope: { section: "all", q: "" },
        anchor: key,
        link: { title: c.title, key, version: c.version },
        highlight: c,
      } satisfies Target;
    }, open);
  }
  return (
    <section className="rd-box">
      <h2>跨资料查证</h2>
      <p className="rd-help">
        仅检索{project ? "所选项目" : "本机资料库"}
        中的已授权原文。不会发送给外部模型。
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!question.trim() || action.disabled) return;
          show(undefined);
          void action.submit(
            () =>
              api.post("library/ask", api.answer, {
                q: question.trim(),
                project_id: project,
              }),
            show,
          );
        }}
      >
        <textarea
          value={question}
          maxLength={140}
          rows={3}
          aria-label="查证问题"
          disabled={action.busy}
          placeholder="不同报告对这件事怎么说？"
          onChange={(e) => {
            write(e.target.value);
            show(undefined);
            action.clear();
          }}
        />
        <button
          disabled={!question.trim() || action.disabled}
          className="rd-primary"
        >
          {action.busy ? "正在核对…" : "查找原句"}
        </button>
      </form>
      <ActionNotice
        error={action.error}
        retry={() => {
          show(undefined);
          action.clear();
        }}
      />
      {result && (
        <div className="rd-result" aria-live="polite">
          <h3>{verdict[result.status]}</h3>
          <p>{result.message}</p>
          {result.truncated && (
            <p className="rd-warn">本次只检查了部分材料，仍可能有遗漏。</p>
          )}
          {result.items.map((c, n) => (
            <button
              key={c.id + "-" + n}
              disabled={action.disabled}
              className="rd-quote"
              onClick={() => locate(c)}
            >
              {c.quote}
              <small>回到《{c.title}》原句 ↗</small>
            </button>
          ))}
        </div>
      )}
    </section>
  );
}

function Conversation({
  active,
  view,
}: {
  active: Active;
  view: (p: Passage) => void;
}) {
  const d = active.dialogue;
  if (!d) return null;
  return (
    <div className="rd-result" aria-live="polite">
      <small>{active.title}</small>
      {d.turns.map((t) => (
        <div className="rd-turn" key={t.id}>
          <h4>{t.question}</h4>
          <p>{t.message}</p>
          {t.citation && (
            <button
              type="button"
              className="rd-quote"
              onClick={() => view(t.citation!)}
            >
              {t.citation.quote}
              <small>查看原句 ↗</small>
            </button>
          )}
        </div>
      ))}
      {d.more && <p className="rd-help">这里只展示了部分对话。</p>}
    </div>
  );
}

function Prompt({
  active,
  update,
  newTarget,
  view,
  clear,
}: {
  active: Active;
  update: (x: Active) => void;
  newTarget?: () => Promise<{ pin_id: string; pin_version: number }>;
  view: (p: Passage) => void;
  clear: () => void;
}) {
  const [q, input] = useState("");
  const [transcript, changeMode] = useState(false);
  const [approved, approve] = useState(false);
  const action = useAction();
  const disabled =
    action.disabled ||
    !q.trim() ||
    (transcript && !approved) ||
    (!active.dialogue && !newTarget);
  function submit() {
    if (disabled) return;
    void action.submit(
      async () => {
        const d = active.dialogue;
        const target = newTarget
          ? await newTarget()
          : d
            ? { dialogue_id: d.id, dialogue_version: d.version }
            : null;
        if (!target) throw new ReadError("stale", 409);
        return api.post("reading/space/sessions/input", api.current, {
          ...target,
          request_id: api.requestId(),
          version: active.version,
          confirm: true,
          question: q.trim(),
          scope: newTarget ? "selection" : "follow_up",
          mode: transcript ? "transcript" : "text",
          transcript_confirmed: approved && transcript,
        });
      },
      (result) => {
        update(result);
        input("");
        approve(false);
      },
    );
  }
  return (
    <>
      {!newTarget && <Conversation active={active} view={view} />}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <label className="rd-stack">
          {newTarget ? "围绕选文提问" : "接着问"}
          <input
            aria-label={newTarget ? "围绕选文提问" : "接着问"}
            value={q}
            maxLength={140}
            disabled={action.busy}
            placeholder={
              transcript ? "粘贴已转写的问题" : "这句话的依据是什么？"
            }
            onChange={(e) => {
              input(e.target.value);
              approve(false);
            }}
          />
        </label>
        <label className="rd-tick">
          <input
            type="checkbox"
            disabled={action.busy}
            checked={transcript}
            onChange={(e) => {
              changeMode(e.target.checked);
              approve(false);
            }}
          />
          使用语音转写文字
        </label>
        {transcript && (
          <label className="rd-tick">
            <input
              type="checkbox"
              disabled={action.busy}
              checked={approved}
              onChange={(e) => approve(e.target.checked)}
            />
            已核对转写，按上面这句话提问
          </label>
        )}
        <button className="rd-primary" type="submit" disabled={disabled}>
          {action.busy ? "核对中…" : newTarget ? "确认选文并提问" : "确认追问"}
        </button>
        <p className="rd-help">
          只查本机原文。确认后会保存会话和引用，不启用麦克风。
        </p>
      </form>
      <ActionNotice
        error={action.error}
        retry={() => {
          clear();
          action.clear();
        }}
      />
    </>
  );
}

export function PassageTools({
  detail,
  passage,
  view,
  saveHere,
  updated,
}: {
  detail: Detail;
  passage: Passage;
  view: (p: Passage) => void;
  saveHere: () => Promise<unknown>;
  updated: () => void;
}) {
  const active = useRead("active", (s) =>
    api.get("reading/space/sessions/current", api.current, s),
  );
  const [inThread, setThread] = useState(false);
  const [memo, note] = useState("");
  const [saved, notice] = useState("");
  const action = useAction();
  return (
    <section className="rd-box">
      <h2>选中原句</h2>
      <blockquote>{passage.quote}</blockquote>
      <div className="rd-actions">
        <button
          type="button"
          disabled={action.disabled}
          onClick={() =>
            void action.submit(saveHere, () => {
              notice("已记住这句原文。");
              updated();
            })
          }
        >
          记住这句
        </button>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void action.submit(
            async () => {
              const p = await api.pinPassage(detail, passage);
              return api.post("reading/notes", api.identity, {
                ...p,
                thought: memo,
                confirm: true,
              });
            },
            () => {
              note("");
              notice("已保存到「我的摘记」。");
            },
          );
        }}
      >
        <textarea
          disabled={action.busy}
          maxLength={1024}
          rows={2}
          placeholder="记下你的想法，也可以只存原句"
          aria-label="摘记内容"
          value={memo}
          onChange={(e) => {
            note(e.target.value);
            notice("");
          }}
        />
        <button disabled={action.disabled}>保存摘记</button>
      </form>
      {saved && (
        <p role="status" className="rd-help">
          {saved}
        </p>
      )}
      <ActionNotice
        error={action.error}
        retry={() => {
          action.clear();
          updated();
        }}
      />
      {active.data ? (
        <Prompt
          active={active.data}
          update={(r) => {
            active.install(r);
            setThread(true);
          }}
          newTarget={
            inThread ? undefined : () => api.pinPassage(detail, passage)
          }
          view={view}
          clear={() => {
            setThread(false);
            active.reload();
          }}
        />
      ) : (
        <ReadState error={active.error} reload={active.reload} />
      )}
    </section>
  );
}

function SingleNote({
  item,
  open,
  refresh,
}: {
  item: { id: string; version: number };
  open: Select;
  refresh: () => void;
}) {
  const path = "reading/notes/" + item.id;
  const { data, error, reload } = useRead(path + item.version, (s) =>
    api.get(path + "?version=" + item.version, api.note, s),
  );
  const [draft, edit] = useState<string>();
  const action = useAction();
  if (!data) return <ReadState error={error} reload={reload} />;
  const pin = data.pin;
  return (
    <article className="rd-card">
      {pin && data.status === "available" ? (
        <button
          className="rd-quote"
          onClick={() => open(api.entryTarget(pin, "摘记原文"))}
        >
          {pin.span.quote}
          <small>查看原文 ↗</small>
        </button>
      ) : (
        <p className="rd-help">{data.message || "原句当前不可用"}</p>
      )}
      {draft === undefined ? (
        <p>{data.thought || "只保存了原句"}</p>
      ) : (
        <textarea
          aria-label="修改摘记"
          rows={3}
          value={draft}
          disabled={action.busy}
          maxLength={1024}
          onChange={(e) => edit(e.target.value)}
        />
      )}
      <div className="rd-actions">
        {draft === undefined ? (
          <button onClick={() => edit(data.thought)}>修改想法</button>
        ) : (
          <>
            <button
              disabled={action.disabled}
              onClick={() =>
                void action.submit(
                  () =>
                    api.send(
                      path,
                      api.identity,
                      { thought: draft, version: data.version, confirm: true },
                      "PUT",
                    ),
                  refresh,
                )
              }
            >
              保存修改
            </button>
            <button disabled={action.busy} onClick={() => edit(undefined)}>
              取消
            </button>
          </>
        )}
        <button
          disabled={action.disabled}
          onClick={() => {
            if (confirm("移除这条摘记？原资料不会改变。"))
              void action.submit(
                () =>
                  api.send(
                    path,
                    api.removed,
                    { version: data.version, confirm: true },
                    "DELETE",
                  ),
                refresh,
              );
          }}
        >
          移除摘记
        </button>
      </div>
      <ActionNotice error={action.error} retry={refresh} />
    </article>
  );
}

export function NoteShelf({
  open,
  refresh,
  offset = 0,
}: {
  open: Select;
  refresh: () => void;
  offset?: number;
}) {
  const [more, expand] = useState(false);
  const index = useRead("notes-" + offset, (s) =>
    api.get("reading/notes?offset=" + offset + "&limit=8", api.notes, s),
  );
  if (!index.data)
    return <ReadState error={index.error} reload={index.reload} />;
  return (
    <>
      {!index.data.length && !offset && (
        <Blank
          title="还没有摘记"
          detail="在正文里选中一段原文，再点「保存摘记」。"
        />
      )}
      {index.data.map((n) => (
        <SingleNote key={n.id} item={n} open={open} refresh={refresh} />
      ))}
      {index.data.length === 8 &&
        (more ? (
          <NoteShelf offset={offset + 8} open={open} refresh={refresh} />
        ) : (
          <button onClick={() => expand(true)}>再看一页</button>
        ))}
    </>
  );
}

export function Sessions({ open }: { open: Select }) {
  const [offset, move] = useState(0);
  const list = useRead("topics-" + offset, (s) =>
    api.get(
      "reading/space/sessions/topics?offset=" + offset + "&limit=12",
      api.sessions,
      s,
    ),
  );
  const active = useRead("session", (s) =>
    api.get("reading/space/sessions/current", api.current, s),
  );
  const action = useAction();
  function refresh() {
    list.reload();
    active.reload();
    action.clear();
  }
  const archive = list.data;
  function show(c: Active) {
    active.install(c);
    list.reload();
  }
  const d = active.data?.dialogue;
  return (
    <div className="rd-layout">
      <section>
        {!archive ? (
          <ReadState error={list.error} reload={refresh} />
        ) : (
          <>
            {!archive.items.length && (
              <Blank
                title="没有伴读记录"
                detail="从正文选一段话，提出第一个问题。"
              />
            )}
            {archive.items.map((item) => (
              <button
                key={item.id}
                disabled={!item.available || action.disabled}
                aria-pressed={item.current}
                className="rd-quote"
                onClick={() => {
                  void action.submit(
                    () =>
                      api.post("reading/space/sessions/open", api.current, {
                        dialogue_id: item.id,
                        dialogue_version: item.version,
                        version: archive.version,
                        confirm: true,
                      }),
                    show,
                  );
                }}
              >
                {item.title}
                <small>
                  {item.available
                    ? item.latest_question || item.first_question
                    : "引用的资料已不可用"}
                </small>
              </button>
            ))}
            <div className="rd-actions">
              {offset > 0 && (
                <button onClick={() => move(offset - 12)}>上一页</button>
              )}
              {archive.more && (
                <button onClick={() => move(offset + 12)}>下一页</button>
              )}
            </div>
          </>
        )}
        <ActionNotice error={action.error} retry={refresh} />
      </section>
      <section className="rd-box">
        {!active.data ? (
          <ReadState error={active.error} reload={refresh} />
        ) : !d ? (
          <p>从会话列表中选择一条记录。</p>
        ) : (
          <Prompt
            key={d.id}
            active={active.data}
            update={show}
            clear={refresh}
            view={(p) =>
              open({
                ...api.entryTarget(d.pin, active.data!.title),
                highlight: p,
              })
            }
          />
        )}
      </section>
    </div>
  );
}

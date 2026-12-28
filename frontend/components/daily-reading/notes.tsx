import { useState } from "react";
import { ReadState } from "../work";
import { useAction, useRead } from "../use-work";
import { ActionNotice, Blank } from "../read-ui";
import * as api from "@/lib/reader-data";
type Select = (target: api.Target) => void;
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

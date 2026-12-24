"use client";
import { useState } from "react";
import Link from "next/link";
import { journal, type Method } from "@/lib/journal";
import { useRead } from "./use-work";
import { Heading, Workspace, ReadState, Result } from "./work";
import {
  SavedLink,
  FindJournal,
  focusHere,
  SelectionDetail,
  revealSelection,
} from "./journal-controls";
import { BookmarkSimple, CaretRight } from "./icons";
import { SaveItem } from "./save-item";
import { MethodInfo } from "./method-info";

function Collection() {
  const [q, search] = useState("");
  const [key, select] = useState("");
  const [saving, save] = useState<Method>();
  const [notice, notify] = useState("");
  const { data, error, reload } = useRead(q, (s) => journal.methods(q, s));
  const chosen = data?.items.find((m) => m.key === key) ?? data?.items[0];
  function find(value: string) {
    search(value);
    select("");
    notify("");
  }
  return (
    <>
      <Heading
        title="方法库"
        subtitle="从手上的任务开始，找适用的步骤、例子和模板。"
      >
        <SavedLink />
      </Heading>
      <FindJournal
        hint="如 AI 功能是否值得上线"
        active={!!q}
        submit={find}
        reset={() => find("")}
      />
      <Result>{notice}</Result>
      {!data ? (
        <ReadState error={error} reload={reload} />
      ) : !chosen ? (
        <div className="empty-box">
          {data.note}{" "}
          <Link prefetch={false} className="text-link" href="/news">
            查看 AI 观察
          </Link>
        </div>
      ) : (
        <div className="journal-grid">
          <aside className="journal-index" aria-label="方法目录">
            <div className="journal-eyebrow">
              {q ? "搜索结果" : "按任务选择"} · {data.items.length}
            </div>
            <div className="journal-options">
              {data.items.map((m, i) => (
                <button
                  key={m.key}
                  type="button"
                  aria-pressed={m.key === chosen.key}
                  onClick={(e) => {
                    revealSelection(e);
                    select(m.key);
                    notify("");
                  }}
                >
                  <span>{String(i + 1).padStart(2, "0")}</span>
                  <strong>{m.title}</strong>
                  {m.saved_version ? (
                    <BookmarkSimple
                      size={17}
                      aria-label="已收藏"
                      weight="fill"
                    />
                  ) : (
                    <CaretRight aria-hidden />
                  )}
                </button>
              ))}
            </div>
            <p className="work-quiet">{data.note}</p>
          </aside>
          <SelectionDetail>
            <article className="journal-detail" key={chosen.key}>
              <div className="journal-eyebrow">
                {chosen.article_version ? "我的整理" : "拾知整理"}
              </div>
              <div className="journal-title">
                <h2>{chosen.title}</h2>
                <button
                  className="outline-action"
                  type="button"
                  onClick={(e) => {
                    focusHere(e);
                    save(chosen);
                  }}
                >
                  <BookmarkSimple
                    weight={chosen.saved_version ? "fill" : "regular"}
                    aria-hidden
                  />
                  {chosen.saved_version ? "修改关联" : "收藏"}
                </button>
              </div>
              <MethodInfo item={chosen} />
            </article>
          </SelectionDetail>
        </div>
      )}
      {saving && (
        <SaveItem
          plan={{ item: saving }}
          close={() => save(undefined)}
          done={(msg) => {
            save(undefined);
            notify(msg);
            reload();
          }}
        />
      )}
    </>
  );
}
export function MethodsPage() {
  return (
    <Workspace section="methods">
      <Collection />
    </Workspace>
  );
}

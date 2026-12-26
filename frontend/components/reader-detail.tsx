"use client";

import { useEffect, useRef, useState } from "react";
import { useRead, useAction, useWorkspace } from "./use-work";
import { ReadState } from "./work";
import { ActionNotice, Published, sourceLabel } from "./read-ui";
import { PassageTools, LibraryQuestion } from "./reader-companion";
import { settings, typography } from "@/lib/read-preferences";
import * as api from "@/lib/reader-data";
import { ReadError } from "@/lib/client";
import { answerGap } from "@/lib/library";
import type { Detail, Passage, Target, LinkItem } from "@/lib/reader-data";

const kinds = {
  original: "原文",
  manual: "本人修订",
  excerpt: "已有摘录",
  review: "核对记录",
  missing: "暂无正文",
  unknown: "来源待核对",
};
type Controls = {
  target: Target;
  open: (t: Target) => void;
  back: () => void;
  stale: () => void;
};
export function LongRead(props: Controls) {
  const data = useRead(JSON.stringify(props.target), (s) =>
    api.loadDetail(props.target, s),
  );
  if (data.data) return <OpenStory {...props} detail={data.data} />;
  return (
    <div className="rd-story">
      <button onClick={props.back}>← 返回列表</button>
      <ReadState
        error={data.error}
        reload={
          data.error?.status === 409 || data.error?.status === 404
            ? props.stale
            : data.reload
        }
      />
    </div>
  );
}

export function selectedText(node: HTMLElement, body: string): Passage | null {
  const s = window.getSelection();
  if (!s || s.isCollapsed || s.rangeCount !== 1) return null;
  const r = s.getRangeAt(0);
  if (!node.contains(r.startContainer) || !node.contains(r.endContainer))
    return null;
  const prefix = r.cloneRange();
  prefix.selectNodeContents(node);
  prefix.setEnd(r.startContainer, r.startOffset);
  const start = prefix.toString().length;
  const result = api.selection(body, start, start + r.toString().length);
  return result?.quote === r.toString() ? result : null;
}

function OpenStory({
  detail: d,
  target,
  open,
  back,
  stale,
}: Controls & { detail: Detail }) {
  const body = useRef<HTMLDivElement>(null);
  const prior = useRef<HTMLElement>(null);
  const tip = useRef<HTMLElement>(null);
  const { demo } = useWorkspace();
  const selectionAllowed =
    !demo &&
    !!d.entry_evidence?.body.edition_id &&
    ["original", "manual"].includes(d.body_kind);
  const first = target.highlight;
  const [highlight, mark] = useState<Passage | undefined>(
    first && api.exact(d.body, first) ? first : undefined,
  );
  const [chosen, select] = useState<Passage | undefined>(
    selectionAllowed && highlight ? highlight : undefined,
  );
  const [notice, say] = useState(
    first && !highlight ? "这句原文与当前版本不一致，请重新核对。" : "",
  );
  const [warning, signal] = useState("");
  const position = useRead("pos-" + d.item.key, async (s) => {
    const loc = await api.post(
      "reading/history/locate",
      api.locationInfo,
      { key: d.item.key, source_version: d.item.version },
      s,
    );
    if (loc.key !== d.item.key || loc.source_version !== d.item.version)
      throw new ReadError("stale", 409);
    return loc;
  });
  const style = useRead("style", (s) =>
    api.get("reading/space/settings", settings, s),
  );
  const action = useAction();
  const saved = position.data;
  const url = api.externalLink(d.url);
  function turn(link: LinkItem) {
    open({
      link,
      anchor: target.anchor,
      snapshot: d.snapshot,
      scope: target.scope,
    });
  }
  function measure() {
    const rect = body.current?.getBoundingClientRect();
    if (!rect) return 0;
    const space = window.innerHeight - 120;
    const factor =
      rect.height <= space
        ? rect.bottom <= window.innerHeight
          ? 1
          : 0
        : (100 - rect.top) / (rect.height - space);
    return Math.round(Math.min(1, Math.max(0, factor)) * 10000);
  }
  function remember() {
    if (!saved) return;
    void action.submit(
      () =>
        api.send(
          "reading/history",
          api.visit,
          {
            confirm: true,
            key: d.item.key,
            source_version: d.item.version,
            position: measure(),
            visit_version: saved.visit_version,
          },
          "PUT",
        ),
      (v) => {
        position.install({
          ...saved,
          visit_changed: false,
          position: v.position,
          visit_version: v.version,
        });
        say("已记住进度 " + Math.round(v.position / 100) + "%。");
      },
    );
  }
  function restore() {
    const rect = body.current?.getBoundingClientRect();
    if (saved && !saved.visit_changed && rect) {
      window.scrollBy({
        top:
          rect.top -
          100 +
          (saved.position / 10000) *
            Math.max(0, rect.height - window.innerHeight + 120),
        behavior: "instant",
      });
    }
  }
  function see(p: Passage) {
    if (!api.exact(d.body, p)) {
      signal("对应原句已有变化，无法定位。");
      return;
    }
    mark(p);
    if (highlight?.start === p.start)
      prior.current?.scrollIntoView({ block: "center", behavior: "instant" });
  }
  useEffect(() => {
    if (!highlight) return;
    const id = requestAnimationFrame(() =>
      prior.current?.scrollIntoView({ block: "center", behavior: "instant" }),
    );
    return () => cancelAnimationFrame(id);
  }, [highlight, style.data]);
  function capture() {
    if (!body.current || !selectionAllowed) return;
    const p = selectedText(body.current, d.body);
    if (!p) {
      if (window.getSelection()?.isCollapsed === false)
        signal("请在正文内选择 1 至 320 个字。");
      return;
    }
    select(p);
    mark(p);
    signal("");
    say("");
  }
  function firstLine() {
    const i = d.body.search(/\S/u);
    if (i < 0) return;
    const sentence = Array.from(
      d.body.slice(i).split(/(?<=[。！？.!?])|\r?\n/u)[0],
    )
      .slice(0, 320)
      .join("");
    const p = api.selection(d.body, i, i + sentence.length);
    if (p) {
      select(p);
      see(p);
      signal("");
    }
  }
  async function rememberLine() {
    if (!chosen || !saved) throw new ReadError("stale", 409);
    const row = await api.pinPassage(d, chosen);
    return api.send(
      "reading/places/by-entry/" + d.item.id,
      api.place,
      {
        ...row,
        previous_id: saved.previous_id,
        previous_version: saved.previous_version,
        confirm: true,
      },
      "PUT",
    );
  }
  const start = highlight
    ? Array.from(d.body).slice(0, highlight.start).join("").length
    : 0;
  return (
    <div className="rd-story">
      <nav className="rd-sticky" aria-label="阅读控制">
        <button onClick={back}>← 返回列表</button>
        <button
          disabled={!d.previous}
          onClick={() => d.previous && turn(d.previous)}
        >
          上一篇
        </button>
        <button disabled={!d.next} onClick={() => d.next && turn(d.next)}>
          下一篇
        </button>
        {!demo && (
          <button onClick={remember} disabled={!saved || action.disabled}>
            记住进度
          </button>
        )}
        {chosen && (
          <button
            onClick={() => tip.current?.scrollIntoView({ block: "start" })}
          >
            伴读
          </button>
        )}
      </nav>
      {notice && (
        <p className="rd-notice" role="status">
          {notice}
        </p>
      )}
      {warning && (
        <p className="rd-notice rd-warn" role="alert">
          {warning}
        </p>
      )}
      <ActionNotice error={action.error} retry={stale} />
      {(saved?.visit_changed || saved?.place_changed) && (
        <p className="rd-warn">资料版本已变。不会自动沿用失效的阅读位置。</p>
      )}
      <div className="rd-layout">
        <article>
          <header className="rd-subhead">
            <h1>{d.item.title}</h1>
            <Published item={d.item} />
          </header>
          {d.original_title && d.original_title !== d.item.title && (
            <p className="rd-help">原题 · {d.original_title}</p>
          )}
          {d.item.summary && d.item.summary !== d.body && (
            <section className="rd-summary">
              <strong>
                {d.item.summary_kind === "ai" ? "AI 提要" : "已有摘录"}
              </strong>
              <p>{d.item.summary}</p>
            </section>
          )}
          {(d.item.risk || d.item.missing) && (
            <p className="rd-warn">
              {d.item.missing ? answerGap(d.item.missing).note : d.item.risk}
            </p>
          )}
          <div className="rd-actions">
            <strong>{kinds[d.body_kind]}</strong>
            {!!saved?.visit_version && !saved.visit_changed && (
              <button onClick={restore}>
                从 {Math.round(saved.position / 100)}% 继续
              </button>
            )}
            {saved?.pin && !saved.place_changed && (
              <button
                onClick={() => {
                  const p = saved.pin!.span;
                  see(p);
                  if (api.exact(d.body, p)) select(p);
                }}
              >
                回到上次原句
              </button>
            )}
            {selectionAllowed && <button onClick={firstLine}>选取首句</button>}
          </div>
          {position.error && (
            <ReadState error={position.error} reload={position.reload} />
          )}
          {style.error && (
            <ReadState error={style.error} reload={style.reload} />
          )}
          <div
            className="rd-text"
            tabIndex={0}
            aria-label="阅读正文"
            ref={body}
            onMouseUp={capture}
            onKeyUp={capture}
            onTouchEnd={() => requestAnimationFrame(capture)}
            style={style.data ? typography(style.data) : undefined}
          >
            {d.body ? (
              highlight ? (
                <>
                  {d.body.slice(0, start)}
                  <mark ref={prior}>{highlight.quote}</mark>
                  {d.body.slice(start + highlight.quote.length)}
                </>
              ) : (
                d.body
              )
            ) : (
              "未收到可展示的正文。"
            )}
          </div>
          <section className="rd-sources">
            <h2>原文与出处</h2>
            <p>
              {sourceLabel(d.item.source)} · {kinds[d.body_kind]} · 第{" "}
              {d.item.version} 版
            </p>
            {url && (
              <a href={url} rel="noreferrer noopener" target="_blank">
                打开原始链接 ↗
              </a>
            )}
            {d.entry_evidence?.sources.map((o, i) => (
              <p key={i}>
                {o.locator || sourceLabel(o.source)} ·{" "}
                {o.relation === "supports"
                  ? "支持当前版本"
                  : o.relation === "historical"
                    ? "历史记录"
                    : "待核对"}
              </p>
            ))}
          </section>
          <div className="rd-pair">
            {d.previous ? (
              <button onClick={() => turn(d.previous!)}>
                上一篇
                <br />
                {d.previous.title}
              </button>
            ) : (
              <button onClick={back}>已是首篇 · 返回列表</button>
            )}
            {d.next ? (
              <button onClick={() => turn(d.next!)}>
                下一篇
                <br />
                {d.next.title}
              </button>
            ) : (
              <button onClick={back}>读完了 · 返回列表</button>
            )}
          </div>
        </article>
        <aside ref={tip} className="rd-aside">
          {chosen && selectionAllowed ? (
            <PassageTools
              key={chosen.start + "-" + chosen.end}
              detail={d}
              passage={chosen}
              view={see}
              saveHere={rememberLine}
              updated={position.reload}
            />
          ) : (
            <div className="rd-tip">
              {demo
                ? "虚构体验仅供试读，可用资料库核对原句。"
                : selectionAllowed
                  ? "在正文中选中一句话，或点「选取首句」，即可提问、记下原句和摘记。"
                  : "这份内容没有可核对的正文版本。可以在本机资料库查找相关原句。"}
            </div>
          )}
          {!chosen && (
            <LibraryQuestion project={target.scope.project_id} open={open} />
          )}
        </aside>
      </div>
    </div>
  );
}

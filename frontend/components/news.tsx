"use client";
import Link from "next/link";
import { useState } from "react";
import {
  journal,
  type Channel,
  type Evidence,
  type Topic,
} from "@/lib/journal";
import { kindNames } from "@/lib/calendar";
import { useRead } from "./use-work";
import { Heading, Workspace, ReadState, Result } from "./work";
import {
  FindJournal,
  SavedLink,
  focusHere,
  SelectionDetail,
  revealSelection,
} from "./journal-controls";
import {
  BookmarkSimple,
  CaretRight,
  NotePencil,
  Trash,
  Compass,
  SealCheck,
} from "./icons";
import {
  channelNames,
  EvidenceBody,
  Review,
  RemoveNews,
  reviewKind,
} from "./news-evidence";
import { SaveItem } from "./save-item";
import { Pager } from "./library";

type Intent = { kind: "review" | "save" | "remove" | "author"; item: Evidence };
type Command = (intent: Intent) => void;
const topicKey = (t: Topic) => t.topic || t.evidence[0].id;
function Reference({
  item,
  execute,
  index,
}: {
  item: Evidence;
  execute: Command;
  index: number;
}) {
  const trigger =
    (kind: Intent["kind"]) => (e: React.MouseEvent<HTMLButtonElement>) => {
      focusHere(e);
      execute({ kind, item });
    };
  return (
    <article
      id={"evidence-" + index}
      tabIndex={-1}
      className="journal-evidence"
    >
      <div className="work-line">
        <span className="journal-number">
          {String(index + 1).padStart(2, "0")}
        </span>
        <span
          className={
            "work-badge" +
            (item.kind === "lead"
              ? " warm"
              : item.kind === "benchmark"
                ? " blue"
                : "")
          }
        >
          {kindNames[item.kind]}
        </span>
        {item.reviewed &&
          (item.kind === "lead" ? (
            <span className="work-meta">本人曾核对，版本待确认</span>
          ) : (
            <span className="work-meta">
              <SealCheck size={17} aria-hidden />
              本人已核对
            </span>
          ))}
      </div>
      <h3>{item.title}</h3>
      <EvidenceBody data={item} />
      <div className="work-actions">
        <button className="outline-action" onClick={trigger("save")}>
          <BookmarkSimple
            weight={item.saved_version ? "fill" : "regular"}
            aria-hidden
          />
          {item.saved_version ? "修改关联" : "收藏"}
        </button>
        {reviewKind(item) && (
          <button className="text-link" onClick={trigger("review")}>
            <NotePencil aria-hidden />
            核对证据
          </button>
        )}
        {item.kind === "practice" &&
          (!item.saved_version ? (
            <button className="text-link" onClick={trigger("author")}>
              <Compass aria-hidden />
              整理为方法
            </button>
          ) : (
            <Link prefetch={false} href="/bookmarks" className="text-link">
              到收藏整理方法
            </Link>
          ))}
        <button
          className="text-link journal-remove"
          onClick={trigger("remove")}
        >
          <Trash aria-hidden />
          移除
        </button>
      </div>
    </article>
  );
}
function TopicPanel({ topic, execute }: { topic: Topic; execute: Command }) {
  const [offset, turn] = useState(0);
  const { data, error, reload } = useRead(
    topicKey(topic) + ":" + offset,
    (s) =>
      offset
        ? journal.topic(topic.evidence[0].id, offset, s)
        : Promise.resolve(topic),
  );
  if (!data)
    return (
      <>
        <ReadState error={error} reload={reload} back="news" />
        {offset > 0 && (
          <button className="text-link" onClick={() => turn(0)}>
            回到首组依据
          </button>
        )}
      </>
    );
  return (
    <section className="journal-detail topic-panel">
      <div className="journal-eyebrow">
        {data.topic
          ? "按版本核对"
          : data.evidence[0].kind === "practice"
            ? "产品实践"
            : "待核对线索"}{" "}
        · {data.total} 条
      </div>
      <div className="journal-title">
        <h2>{data.label}</h2>
      </div>
      <div className="guidance">
        <strong>
          <Compass aria-hidden size={19} />
          下一步建议
        </strong>
        <p>{data.suggestion}</p>
        {data.gaps.length > 0 && (
          <div className="gaps">{data.gaps.join(" · ")}</div>
        )}
        {data.references.length > 0 && (
          <div className="journal-references">
            <span>依据</span>
            {data.references.map((id) => {
              const n = data.evidence.findIndex((e) => e.id === id);
              return (
                <a
                  key={id}
                  href={"#evidence-" + n}
                  aria-label={
                    "查看依据 " + (n + 1) + " " + data.evidence[n].title
                  }
                >
                  {n + 1}
                </a>
              );
            })}
          </div>
        )}
      </div>
      {data.evidence.map((e, n) => (
        <Reference key={e.id} item={e} index={n} execute={execute} />
      ))}
      <Pager
        offset={offset}
        size={16}
        total={data.total}
        turn={(n) => {
          turn(n);
          window.scrollTo(0, 0);
        }}
      />
    </section>
  );
}
function Dashboard() {
  const [filter, find] = useState<{
    q: string;
    channel: Channel | "";
    offset: number;
  }>({ q: "", channel: "", offset: 0 });
  const [key, select] = useState("");
  const [notice, notify] = useState("");
  const [intent, set] = useState<Intent>();
  const { q, channel, offset } = filter;
  const { data, error, reload } = useRead(JSON.stringify(filter), (s) =>
    journal.news(q, channel, offset, s),
  );
  const selected =
    data?.groups.find((g) => topicKey(g) === key) ?? data?.groups[0];
  const close = () => set(undefined);
  const done = (message: string) => {
    close();
    notify(message);
    reload();
  };
  const reset = (next: typeof filter) => {
    find(next);
    select("");
    notify("");
  };
  return (
    <>
      <Heading
        title="AI 观察"
        subtitle="按模型版本核对发布、评测和个人体验。只读已收录的 Grok Bot 日报。"
      >
        <SavedLink />
      </Heading>
      <FindJournal
        active={!!q || !!channel}
        hint="查模型、版本或评测任务"
        submit={(value) => reset({ ...filter, q: value, offset: 0 })}
        reset={() => reset({ q: "", channel: "", offset: 0 })}
      >
        <select
          className="work-input"
          aria-label="按来源找主题"
          value={channel}
          onChange={(e) =>
            reset({
              ...filter,
              channel: e.target.value as Channel | "",
              offset: 0,
            })
          }
        >
          <option value="">全部来源</option>
          {Object.entries(channelNames).map(([key, name]) => (
            <option value={key} key={key}>
              {name}
            </option>
          ))}
        </select>
      </FindJournal>
      <Result>{notice}</Result>
      {!data ? (
        <ReadState error={error} reload={reload} />
      ) : !selected ? (
        <div className="empty-box">
          {q || channel || offset
            ? "当前筛选没有可用的资讯。"
            : "还没有日报。开启本地日报后，拾知每天 09:00 检查你指定的位置。"}
          {offset > 0 ? (
            <button
              className="text-link"
              onClick={() => reset({ ...filter, offset: 0 })}
            >
              回到第一页
            </button>
          ) : (
            <Link prefetch={false} href="/sources" className="text-link">
              查看日报设置
            </Link>
          )}
        </div>
      ) : (
        <div className="journal-grid">
          <aside className="journal-index" aria-label="观察主题">
            <div className="journal-eyebrow">
              {data.personalized ? "按偏好排序" : "已收录主题"} · {data.total}
            </div>
            <div className="journal-options">
              {data.groups.map((g) => (
                <button
                  type="button"
                  key={topicKey(g)}
                  aria-pressed={topicKey(g) === topicKey(selected)}
                  onClick={(e) => {
                    revealSelection(e);
                    select(topicKey(g));
                    notify("");
                  }}
                >
                  <strong>{g.label}</strong>
                  <span>{g.total} 条</span>
                  <CaretRight size={15} aria-hidden />
                </button>
              ))}
            </div>
            <Pager
              offset={offset}
              size={8}
              total={data.total}
              turn={(n) => reset({ ...filter, offset: n })}
            />
            <p className="work-quiet">
              {channel || q
                ? "筛选匹配主题，保留同一主题的其他依据。"
                : "不同版本分开看。来源类型由日报标注，原文时间缺失时只显示收录时间。"}
            </p>
            <Link prefetch={false} href="/sources" className="desk-cta">
              日报设置 <CaretRight aria-hidden />
            </Link>
          </aside>
          <SelectionDetail>
            <TopicPanel
              key={topicKey(selected)}
              topic={selected}
              execute={set}
            />
          </SelectionDetail>
        </div>
      )}
      {intent?.kind === "review" && (
        <Review item={intent.item} close={close} done={done} />
      )}
      {intent?.kind === "remove" && (
        <RemoveNews item={intent.item} close={close} done={done} />
      )}
      {intent && (intent.kind === "save" || intent.kind === "author") && (
        <SaveItem
          plan={{
            item: intent.item,
            author: intent.kind === "author" ? intent.item : undefined,
          }}
          close={close}
          done={done}
        />
      )}
    </>
  );
}
export function NewsPage() {
  return (
    <Workspace section="news">
      <Dashboard />
    </Workspace>
  );
}

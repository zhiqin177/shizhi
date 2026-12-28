import {
  createContext,
  useContext,
  Fragment,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  dateLabel,
  hm,
  iso,
  issueTitle,
  kindNames,
  labels,
  originNames,
  shortDay,
  stamp,
} from "@/lib/calendar";
import {
  forIssue,
  matchingDay,
  sourceUrl,
  type Edition,
  type EditionQuery,
  type ReadingNote,
  type Issue,
} from "@/lib/editions";
import type { ReaderLink } from "@/lib/reading-links";
import { excerptText, readableExcerpt, readableTitle } from "@/lib/readable";
import { CollectedTitle } from "./report-markdown";
import { ReadingTools, ExcerptSteps } from "./reading-tools";
import { IssueArt } from "./brand";
import { Modal } from "./dialog";
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CaretRight,
  Clock,
  ClockCounterClockwise,
  Compass,
  MoonStars,
  Radio,
  Sun,
} from "./icons";

// Only the signed-in desktop supplies a resolver. The phone bundle has no
// access to the desktop article index or the enclosing personal library.
export const DesktopReceipt = createContext<
  ((note: Edition["news"][number]) => ReactNode) | null
>(null);
type Shared = { data: Edition; link: ReaderLink };
const badge = (text: string) => <span className="folio-badge">{text}</span>;
export function Folio({
  issue,
  dated = false,
  onSection,
}: {
  onSection?: (i: number) => void;
  issue: Issue;
  dated?: boolean;
}) {
  return (
    <span
      aria-hidden={!onSection || undefined}
      className={"folio " + (issue.kind === "noon" ? "light" : "dark")}
    >
      <IssueArt full noon={issue.kind === "noon"} onSection={onSection} />
      {dated && (
        <span className="print-date">
          {shortDay(iso(issue.cutoff), true)} ·{" "}
          {dateLabel(iso(issue.cutoff)).split("，")[1]}
        </span>
      )}
    </span>
  );
}
export function Shelf({ data, link, older }: { older: boolean } & Shared) {
  const last = data.history.at(-1);
  return (
    <>
      {data.history.length ? (
        <div className="press-archive">
          {data.history.map((i) => (
            <a
              key={i.cutoff}
              href={link(forIssue(i.cutoff))}
              className="press-card"
            >
              <span className="press-scene">
                <Folio issue={i} />
              </span>
              <span className="press-card-copy">
                <span className="press-date">
                  {dateLabel(iso(i.cutoff))} {i.catch_up && badge("补刊")}
                </span>
                <strong>
                  {issueTitle(i)} <span>{hm(i.cutoff)}</span>
                </strong>
                <span className="press-cta">
                  打开简报 <ArrowRight aria-hidden />
                </span>
              </span>
            </a>
          ))}
        </div>
      ) : (
        <p className="edition-empty">
          {older ? "没有更早的简报了。" : "还没有简报。可以先看实时收录。"}
        </p>
      )}
      <div className="press-footer">
        <span>
          <Clock aria-hidden size={17} /> 每日 12:00 和 18:00
          出刊，按上海时间记录。
        </span>
        {older && (
          <a className="text-link" href={link({}, true)}>
            回到最新
          </a>
        )}
        {data.more_history && last && (
          <a className="text-link" href={link({ before: last.cutoff }, true)}>
            更早的简报 <ArrowRight aria-hidden />
          </a>
        )}
      </div>
    </>
  );
}
export function IssueTabs({
  data,
  link,
  navigate,
}: {
  data: Edition;
  link: ReaderLink;
  navigate?: (href: string, current: boolean, children: ReactNode) => ReactNode;
}) {
  const day = matchingDay(data);
  return (
    <nav className="edition-tabs" aria-label="选择期次">
      {(["noon", "evening"] as const).map((kind) => {
        const issue = day.find((i) => i.kind === kind);
        const parts =
          kind === "noon" ? (
            <>
              <Sun aria-hidden size={17} />
              <span>12:00</span> 午报
            </>
          ) : (
            <>
              <MoonStars aria-hidden size={17} />
              <span>18:00</span> 晚报
            </>
          );
        if (issue && navigate)
          return (
            <Fragment key={kind}>
              {navigate(
                link(forIssue(issue.cutoff)),
                data.issue?.cutoff === issue.cutoff,
                parts,
              )}
            </Fragment>
          );
        return issue ? (
          <a
            key={kind}
            aria-current={
              data.issue?.cutoff === issue.cutoff ? "page" : undefined
            }
            href={link(forIssue(issue.cutoff))}
          >
            {parts}
          </a>
        ) : (
          <span key={kind} aria-disabled="true" title="这期还没有出刊">
            {parts}
          </span>
        );
      })}
      {navigate ? (
        navigate(
          link({}),
          !data.issue,
          <>
            <Radio aria-hidden size={18} /> 实时
          </>,
        )
      ) : (
        <a aria-current={!data.issue ? "page" : undefined} href={link({})}>
          <Radio aria-hidden size={18} />
          实时
        </a>
      )}
    </nav>
  );
}
export function ExternalSource({
  url,
  children = "查看原文",
}: {
  url: string;
  children?: ReactNode;
}) {
  const href = sourceUrl(url);
  return href ? (
    <a
      className="text-link"
      target="_blank"
      rel="noreferrer noopener"
      referrerPolicy="no-referrer"
      href={href}
    >
      {children} <ArrowUpRight aria-hidden />
    </a>
  ) : null;
}
function category(note: ReadingNote) {
  return "sources" in note
    ? note.category && labels[note.category]
    : note.kind && kindNames[note.kind];
}
export function NoteDetails({
  note,
  close,
  controls,
}: {
  controls?: ReactNode;
  note: ReadingNote;
  close: () => void;
}) {
  const receipt = useContext(DesktopReceipt);
  if (note.state !== "available") return null;
  const study = "sources" in note;
  const source = study
    ? note.sources.map((k) => originNames[k]).join("、")
    : note.source;
  const revision =
    study && note.revision
      ? {
          import: "首次收录",
          manual: "手动更正",
          answer: "补充回答",
          update: "来源更新",
        }[note.revision]
      : null;
  return (
    <Modal
      variant="excerpt-modal"
      title={study ? "研究摘录" : "资讯摘录"}
      onClose={close}
    >
      {controls}
      <div className="excerpt-heading">
        {category(note)} {note.late && badge("迟到收录")}
      </div>
      <h3>
        {readableTitle(note.title, study && note.missing ? "" : note.excerpt)}
      </h3>
      <CollectedTitle
        key={note.title}
        title={note.title}
        question={study && note.category === "question"}
      />
      <div className="edition-quote">
        {study && note.missing
          ? "暂无可靠回答。"
          : excerptText(note.excerpt) || "暂无摘录。"}
      </div>
      <dl className="edition-facts">
        <div>
          <dt>{study && note.missing ? "提问来源" : "来源"}</dt>
          <dd>{source || "未标明"}</dd>
        </div>
        {!study && note.topic && (
          <div>
            <dt>主题</dt>
            <dd>{note.topic}</dd>
          </div>
        )}
        <div>
          <dt>原文时间</dt>
          <dd>
            {(!study && !note.stated_date) || note.published_at === null
              ? "来源未注明"
              : stamp(note.published_at)}
          </dd>
        </div>
        {note.received_at !== null && (
          <div>
            <dt>{revision || "本机收录"}</dt>
            <dd>{stamp(note.received_at)}</dd>
          </div>
        )}
      </dl>
      {note.late && (
        <p className="edition-caveat">
          原文早于这期的起点，按本机实际收录时间归入本期。
        </p>
      )}
      {!study && note.kind === "feedback" && (
        <p className="edition-caveat">仅代表反馈者的个人体验。</p>
      )}
      {!study && <ExternalSource url={note.url} />}
      {!study && receipt?.(note)}
    </Modal>
  );
}
export function ActionList({
  data,
  compact = false,
}: {
  data: Edition;
  compact?: boolean;
}) {
  const day = iso(data.issue?.cutoff ?? data.as_of);
  return (
    <div className="edition-actions">
      {(compact ? data.actions.slice(0, 3) : data.actions).map((a, i) => {
        const due =
          a.due === day
            ? data.issue
              ? "当日到期"
              : "今天"
            : a.due
              ? shortDay(a.due, a.due.slice(0, 4) !== day.slice(0, 4))
              : "期限未定";
        return (
          <article key={i}>
            <div>
              <h3>{a.next_step || "下一步待补充"}</h3>
              <p>
                {a.name} · {a.stage}{" "}
                {!compact || a.changed ? (
                  <span>
                    {" "}
                    · {stamp(a.confirmed_at, day)}{" "}
                    {a.changed ? "有调整" : "已确认"}
                  </span>
                ) : null}
              </p>
              {!compact && a.risk && (
                <div className="edition-caveat">留意 · {a.risk}</div>
              )}
            </div>
            <span
              className={a.near || (a.due && a.due <= day) ? "press-near" : ""}
            >
              {due}
            </span>
          </article>
        );
      })}
      {!data.actions.length && (
        <p className="edition-empty">暂无已确认的项目安排。</p>
      )}
    </div>
  );
}
export function ReadingBlock({
  note,
  read,
}: {
  note: ReadingNote;
  read?: () => void;
}) {
  const [open, show] = useState(false);
  if (note.state !== "available")
    return (
      <p className="edition-empty">
        {note.state === "corrected"
          ? "原文已更正，旧摘录已隐藏。"
          : "来源已撤回，内容已移除。"}
      </p>
    );
  const study = "sources" in note;
  const source = study
    ? note.sources.map((k) => originNames[k]).join("、")
    : note.source;
  const title = readableTitle(
    note.title,
    study && note.missing ? "" : note.excerpt,
  );
  const attribution =
    (study && note.missing && source
      ? "提问来自 " + source
      : source || "摘录与出处") +
    (note.received_at !== null ? " · " + hm(note.received_at) + " 收录" : "");
  return (
    <article className="edition-story">
      <div className="edition-kicker">
        {category(note)}
        {note.late && badge("迟到收录")}
        {study && note.missing && badge("暂无可靠回答")}
      </div>
      <h3>{title}</h3>
      {!(study && note.missing) && note.excerpt && (
        <p>{readableExcerpt(note.excerpt)}</p>
      )}
      <button
        type="button"
        className="text-link"
        onClick={(e) => {
          e.currentTarget.focus({ preventScroll: true });
          if (read) read();
          else show(true);
        }}
        aria-label={attribution + " · 查看摘录与出处 · " + title}
      >
        <BookOpen size={17} aria-hidden />
        <span>{attribution}</span>
        <CaretRight aria-hidden />
      </button>
      {!study && note.method && (
        <div className="edition-advice">
          <Compass size={19} aria-hidden />
          <div>
            <strong>{note.method}</strong>
            <p>{note.step}</p>
          </div>
        </div>
      )}
      {open && <NoteDetails note={note} close={() => show(false)} />}
    </article>
  );
}
function Notes({ data, link, news = false }: { news?: boolean } & Shared) {
  const items = news ? data.news : data.items;
  const visible = items.filter((n) => n.state === "available");
  const [selection, choose] = useState<{
    items: ReadingNote[];
    index: number;
  }>();
  const selected =
    selection?.items === items ? visible[selection.index] : undefined;
  const browse = (index: number) => choose({ items, index });
  const count = news ? data.news_total : data.total;
  const offset = news ? data.news_offset : data.offset;
  const page = news ? 12 : 20;
  const query: EditionQuery = {
    ...(data.issue ? forIssue(data.issue.cutoff) : {}),
    offset: data.offset,
    news_offset: data.news_offset,
  };
  const path = (n: number) =>
    link({ ...query, [news ? "news_offset" : "offset"]: n });
  return (
    <>
      {items.map((note, n) => (
        <ReadingBlock
          key={n + offset}
          note={note}
          read={() => browse(visible.indexOf(note))}
        />
      ))}
      {selected && selection && (
        <NoteDetails
          key={selection.index}
          note={selected}
          close={() => choose(undefined)}
          controls={
            <ExcerptSteps
              count={visible.length}
              position={selection.index}
              move={browse}
            />
          }
        />
      )}

      {!items.length && (
        <p className="edition-empty">
          {offset ? "已到末页。" : "这段时间没有新收录。"}
        </p>
      )}
      {(count > page || offset > 0) && (
        <nav
          className="edition-pages"
          aria-label={news ? "资讯翻页" : "研究翻页"}
        >
          {offset > 0 && (
            <a href={path(Math.max(0, offset - page))} className="text-link">
              上一页
            </a>
          )}
          <span>
            共 {count} 条
            {items.length > 0 &&
              " · " + (offset + 1) + "–" + (offset + items.length)}
          </span>
          {offset + page < count && (
            <a href={path(offset + page)} className="text-link">
              下一页
            </a>
          )}
        </nav>
      )}
    </>
  );
}
export function EditionBody({
  data,
  link,
  extra,
  size,
}: {
  extra?: ReactNode;
  size?: { large: boolean; toggle: () => void };
} & Shared) {
  const content = useRef<HTMLDivElement>(null);
  function jump(index: number) {
    const section =
      content.current?.querySelectorAll<HTMLElement>(":scope > section")[index];
    if (!section) return;
    section.querySelector("h2")?.focus({ preventScroll: true });
    section.scrollIntoView({ block: "start" });
  }
  const [enlarged, resize] = useState(false);
  const { large, toggle } = size ?? {
    large: enlarged,
    toggle: () => resize(!enlarged),
  };
  const { issue: i } = data;
  const end = i?.cutoff ?? data.as_of;
  const day = iso(end);
  const label = (n: number, title: string) => (
    <h2 tabIndex={-1}>
      <span aria-hidden>0{n}</span>
      {title}
    </h2>
  );
  return (
    <>
      {data.generating && (
        <p className="edition-flag" role="status">
          新一期正在准备中。已有内容可以继续阅读。
        </p>
      )}
      <div className="edition-grid">
        <div className="edition-spine">
          <div className="edition-sheet">
            {i && (
              <Folio issue={i} dated onSection={extra ? jump : undefined} />
            )}
            <div>
              <strong className="edition-title">
                {i ? issueTitle(i) : "实时收录"}
              </strong>
              <div className="edition-times">
                <span>
                  {stamp(data.start_at, day)} 至 {hm(end)}
                </span>
                <span>
                  {i
                    ? stamp(i.created_at, day) +
                      (i.catch_up ? " 补刊" : " 出刊") +
                      " · 本机摘录"
                    : "下一期 · " + stamp(data.next_at, day)}
                </span>
              </div>
            </div>
          </div>
          {extra}
        </div>
        <div
          ref={content}
          className={"edition-body" + (large ? " reading-large" : "")}
        >
          <ReadingTools data={data} large={large} toggle={toggle} jump={jump} />
          <section>
            {label(
              1,
              i?.kind === "noon"
                ? "下午的安排"
                : i
                  ? "接下来的安排"
                  : "已确认的安排",
            )}
            <ActionList data={data} />
            {data.pending > 0 && (
              <p className="edition-caveat">
                {i
                  ? `本期截止时有 ${data.pending} 项变更待电脑核对。`
                  : `${data.pending} 项变更待电脑核对，保留已确认的进度。`}
              </p>
            )}
          </section>
          <section>
            {label(2, "研究进展")}
            <Notes data={data} link={link} />
          </section>
          <section>
            {label(3, "值得一读")}
            <Notes data={data} link={link} news />
          </section>
          <div className="press-footer">
            <span>
              <ClockCounterClockwise size={17} aria-hidden />{" "}
              {i ? "按出刊时记录保留" : "截至 " + stamp(data.as_of)} · 上海时间
            </span>
            <a href={link({}, true)} className="text-link">
              往期简报 <CaretRight aria-hidden />
            </a>
          </div>
          {data.incomplete > 0 && (
            <p className="edition-caveat">
              {data.incomplete} 项来源未完全同步，内容可能有遗漏。
            </p>
          )}
        </div>
      </div>
    </>
  );
}

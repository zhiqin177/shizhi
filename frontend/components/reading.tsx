import { useEffect, useRef, useState } from "react";
import { client, explain, ReadError } from "@/lib/client";
import { answerGap } from "@/lib/library";
import { excerptText, readableTitle } from "@/lib/readable";
import type { Article, Detail, Job, Project, Reading } from "@/lib/contracts";
import {
  fieldNames,
  issueTitle,
  jobState,
  kindNames,
  labels,
  originNames,
  readIssue,
  shortDay,
  stamp,
  type Part,
} from "@/lib/today";
import { ArrowRight, Clock, Quotes, ShieldCheck } from "./icons";
import { ArticleReader, type Sequence } from "./desktop-reader/article";
import { Matched } from "./matched";
import { CollectedTitle, ReportMarkdown } from "./report-markdown";
import { Problem } from "./lists";
import { RecordLink } from "./library-journey";

export function ProjectInfo({ project: p }: { project: Project }) {
  const fields = {
    next_step: p.next_step,
    stage: p.stage,
    due: p.due ? shortDay(p.due, true) : "",
    risk: p.risk,
  };
  return (
    <>
      <div className="eyebrow">
        {p.name} <span>·</span> 已确认安排
      </div>
      <h3 className="sheet-title">{p.next_step || "下一步待补充"}</h3>
      {p.pending > 0 && (
        <p className="notice">
          {p.pending} 项变化待核对。确认前仍保留当前安排。
        </p>
      )}
      <dl className="facts">
        {Object.entries(fields)
          .filter(([field, value]) => field !== "risk" || value)
          .map(([field, value]) => (
            <div key={field}>
              <dt>{fieldNames[field]}</dt>
              <dd>
                {value || "待补充"}
                {p.provenance[field]?.length ? (
                  p.provenance[field].map((e, i) => (
                    <small key={i}>
                      {e.label} · {stamp(e.observed_at)}
                    </small>
                  ))
                ) : (
                  <small>暂无来源记录</small>
                )}
              </dd>
            </div>
          ))}
      </dl>
    </>
  );
}

export function EntryInfo({
  id,
  authLost,
  term = "",
  sequence,
  back,
}: {
  term?: string;
  sequence?: Sequence;
  back?: () => void;
  id: string;
  authLost: (reason: ReadError) => void;
}) {
  const [entry, setEntry] = useState<Part<Detail> | null>(null);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const ctrl = new AbortController();
    client
      .detail(id, ctrl.signal)
      .then((data) => {
        if (ctrl.signal.aborted) return;
        if (data.id !== id) throw new ReadError("stale");
        setEntry({ data });
      })
      .catch((error) => {
        if (ctrl.signal.aborted) return;
        const problem = explain(error);
        if (problem.unauthorized) authLost(problem);
        else setEntry({ error: problem });
      });
    return () => ctrl.abort();
  }, [id, version, authLost]);
  if (!entry) return <p role="status">正在读取原文…</p>;
  if (entry.error)
    return (
      <Problem
        message={entry.error.message}
        retry={() => {
          setEntry(null);
          setVersion((v) => v + 1);
        }}
      />
    );
  const c = entry.data;
  const gap = c.missing && answerGap(c.missing);
  return (
    <ArticleReader
      label={labels[c.category] + " · " + (c.corrected ? "已修订" : "本机收录")}
      sequence={sequence}
      back={back}
      heading={
        <>
          <h3 className="sheet-title">
            <Matched value={readableTitle(c.title, gap ? "" : c.excerpt, term)} term={term} />
          </h3>
          <CollectedTitle key={c.id} title={c.title} question={c.category === "question"} term={term} />
        </>
      }
      sources={
        <>
          <h4>出处</h4>
          {c.sources.length ? (
            c.sources.map((item, i) => (
              <div key={i} className="trace">
                <strong>{originNames[item.source]}</strong> {item.locator}
                <small>收录于 {stamp(item.observed_at)}</small>
              </div>
            ))
          ) : (
            <p>暂缺出处信息。</p>
          )}
        </>
      }
      footer={
        <RecordLink className="desk-cta" id={c.id}>
          在知识库打开 <ArrowRight />
        </RecordLink>
      }
    >
      {gap ? (
        <p className="notice">
          {gap.label} · {gap.note}
        </p>
      ) : (
        <section className="excerpt">
          <h4>
            <Quotes weight="fill" />
            {c.corrected
              ? "当前内容"
              : c.category === "question"
                ? "同轮回答"
                : "原文"}
          </h4>
          <ReportMarkdown
            key={c.id}
            text={c.body || "暂无可读原文"}
            term={term}
          />
        </section>
      )}
    </ArticleReader>
  );
}

export function ArticleInfo({ item, sequence }: { item: Article; sequence?: Sequence }) {
  if (item.state !== "available")
    return <p>{item.state === "withdrawn" ? "原文已撤回" : "原文已更正"}</p>;
  return (
    <ArticleReader
      label={(item.kind ? kindNames[item.kind] : "待核线索") + (item.topic ? " · " + item.topic : "")}
      sequence={sequence}
      heading={<h3 className="sheet-title">{readableTitle(item.title, item.excerpt)}</h3>}
      sources={
        <>
          <h4>出处</h4>
          <div className="trace">
            <strong>{item.source || "来源待补充"}</strong>
            <small>
              {item.stated_date ? "原文时间" : "日报时间"}{" "}
              {item.published_at ? stamp(item.published_at) : "未注明"}
            </small>
          </div>
          <p className="quiet">
            本机日报摘录，未联网核验原文。
            {item.kind === "feedback" && "个别体验仅供参考。"}
          </p>
        </>
      }
    >
      <h4 data-chapter>资讯摘录</h4>
      <p className="original">{excerptText(item.excerpt)}</p>
      {item.method && (
        <section className="excerpt">
          <h4 data-chapter>{item.method}</h4>
          <p className="original">{item.step}</p>
        </section>
      )}
    </ArticleReader>
  );
}

export function JobInfo({ job }: { job: Job }) {
  const summary = job.state === "done" ? job.summary?.items : null;
  const rows = summary ?? job.local;
  return (
    <>
      <div className="eyebrow">虚构样例 · {jobState(job)}</div>
      <h3 className="sheet-title">{job.label}</h3>
      <p className="quiet">
        {stamp(job.created_at)} {job.model && " · " + job.model}
      </p>
      <p className="notice pine">
        <ShieldCheck />
        仅显示已保存的结果。阅读不会再次调用模型。
      </p>
      {job.state !== "done" && rows.length > 0 && <h4>本机摘录</h4>}
      {job.usage.structure === "omissions" && (
        <p className="notice">覆盖不完整，请逐条核对材料。</p>
      )}
      {!rows.length && <p>暂无可展示的内容。</p>}
      {rows.map((p, i) => (
        <section className="point" key={i}>
          <p>{p.text}</p>
          {p.refs.map((ref) => (
            <details key={ref}>
              <summary>出处 {ref}</summary>
              <p className="original">
                {job.materials.find((m) => m.ref === ref)?.text}
              </p>
            </details>
          ))}
        </section>
      ))}
    </>
  );
}

export function BriefInfo({
  initial,
  authLost,
}: {
  initial: Reading;
  authLost: (reason: ReadError) => void;
}) {
  const [pages, setPages] = useState([initial]);
  const [problem, setProblem] = useState("");
  const [pending, setPending] = useState(false);
  const operation = useRef<AbortController | null>(null);
  useEffect(() => () => operation.current?.abort(), []);
  const issue = initial.issue;
  if (!issue) return <p>本期简报尚不可用。</p>;
  const articles = pages.flatMap((page) => page.news);
  const items = pages.flatMap((page) => page.items);
  const more =
    items.length < initial.total || articles.length < initial.news_total;
  async function next() {
    if (!issue || operation.current) return;
    const ctrl = new AbortController();
    operation.current = ctrl;
    setPending(true);
    setProblem("");
    try {
      const result = await readIssue(
        issue.cutoff,
        ctrl.signal,
        items.length,
        articles.length,
      );
      if (!ctrl.signal.aborted) {
        if (!result.items.length && !result.news.length)
          setProblem("期次内容已变化，请重新打开本期。");
        else setPages((old) => [...old, result]);
      }
    } catch (error) {
      if (!ctrl.signal.aborted) {
        const failure = explain(error);
        if (failure.unauthorized) authLost(failure);
        else setProblem(failure.message);
      }
    } finally {
      operation.current = null;
      if (!ctrl.signal.aborted) setPending(false);
    }
  }
  return (
    <>
      <div className="eyebrow">
        <Clock size={16} /> {stamp(issue.cutoff)} ·{" "}
        {issue.catch_up ? "补发" : "已出刊"}
      </div>
      <h3 className="sheet-title">{issueTitle(issue)}</h3>
      <p className="quiet">
        本机摘录 · 上海时间 {stamp(issue.start_at)} 至 {stamp(issue.cutoff)} 前
      </p>
      {issue.catch_up && (
        <p className="quiet">实际出刊 {stamp(issue.created_at)}</p>
      )}
      {initial.incomplete > 0 && (
        <p className="notice">
          {initial.incomplete} 个来源有缺口，内容可能不完整。
        </p>
      )}
      <section className="brief-part">
        <h4>接下来</h4>
        {!initial.actions.length && (
          <p className="quiet">本期暂无已确认的项目行动。</p>
        )}
        {initial.actions.map((p, i) => (
          <div className="trace" key={i}>
            <strong>{p.name}</strong> {p.next_step || "下一步待补充"}
            <small>
              {p.stage || "阶段待补充"} ·{" "}
              {p.due ? shortDay(p.due, true) + " 截止" : "期限待补充"}
            </small>
          </div>
        ))}
      </section>
      {[...articles, ...items].map((item, i) => {
        if (item.state !== "available")
          return (
            <p className="notice" key={i}>
              {item.state === "withdrawn" ? "资料已撤回" : "原文已更正"}
              ，旧摘录已隐藏。
            </p>
          );
        const source =
          "source" in item
            ? item.source
            : item.sources.map((s) => originNames[s]).join("、");
        return (
          <section className="brief-part" key={i}>
            <h4>
              {"kind" in item && item.kind === "lead" && kindNames.lead + " · "}
              {readableTitle(
                item.title,
                "missing" in item && item.missing ? "" : item.excerpt,
              )}
            </h4>
            {"missing" in item && item.missing ? (
              <p className="notice">暂无可靠回答。</p>
            ) : (
              <p>{excerptText(item.excerpt)}</p>
            )}
            <small>
              {source || "来源待补充"}
              {item.late ? " · 迟到收录" : ""}
              {item.published_at ? " · " + stamp(item.published_at) : ""}
            </small>
          </section>
        );
      })}
      {problem && (
        <p role="alert" className="error-line">
          {problem}
        </p>
      )}
      {more && (
        <button className="text-link" disabled={pending} onClick={next}>
          {pending ? "读取中…" : "继续阅读本期"}
          <ArrowRight />
        </button>
      )}
    </>
  );
}

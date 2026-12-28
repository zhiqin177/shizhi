import { useEffect, useState } from "react";
import type { Edition } from "@/lib/editions";
import { journal, type Evidence } from "@/lib/journal";
import { byId, entry } from "@/lib/operations";
import { loadDetail } from "@/lib/reader-data";
import { useRead } from "./use-work";
import s from "./brief-receipt.module.css";

type Note = Edition["news"][number];

// The old brief wire has no article key. Require one complete, exact receipt,
// including ingestion time. Never choose the first keyword or partial page hit.
export function uniqueReceipt(
  note: Note,
  groups: { evidence: Evidence[]; total: number }[],
  total: number,
) {
  if (
    note.state !== "available" ||
    !note.title.trim() ||
    note.received_at == null ||
    groups.length !== total ||
    groups.some((g) => g.total !== g.evidence.length)
  )
    return null;
  const matches = groups
    .flatMap((g) => g.evidence)
    .filter(
      (e) =>
        !e.archived &&
        !e.reviewed &&
        e.title === note.title &&
        e.excerpt === note.excerpt &&
        e.received_at === note.received_at &&
        e.published_at === note.published_at &&
        e.kind === note.kind &&
        e.stated_date === note.stated_date &&
        e.topic === note.topic &&
        e.url === note.url &&
        e.source === note.source,
    );
  return matches.length === 1 && matches[0].origin_ids.length === 1
    ? matches[0]
    : null;
}

async function verify(note: Note, signal: AbortSignal) {
  if (
    note.state !== "available" ||
    !note.title.trim() ||
    note.source.includes("本人核对")
  )
    return null;
  const list = await journal.news(
    Array.from(note.title).slice(0, 120).join(""),
    "",
    0,
    signal,
  );
  const e = uniqueReceipt(note, list.groups, list.total);
  if (!e) return null;
  const key = "article:" + e.id;
  const detail = await loadDetail(
    {
      link: { key, title: e.title, version: e.version },
      scope: { q: "", section: "all", daily_only: true },
      anchor: key,
    },
    signal,
  );
  const copy = detail.item.daily_original;
  const proof = detail.article_evidence;
  if (
    !copy?.report ||
    copy.state === "ambiguous" ||
    !proof ||
    proof.archived ||
    proof.version !== e.version ||
    detail.item.version !== e.version ||
    proof.kind !== e.kind ||
    detail.item.title !== e.title ||
    detail.item.corrected ||
    proof.origin_ids.length !== 1 ||
    copy.report.id !== e.origin_ids[0] ||
    copy.report.id !== proof.origin_ids[0]
  )
    return null;
  return copy;
}
function Report({ note }: { note: Note }) {
  const { data, error } = useRead("full-brief-report", async (signal) => {
    const copy = await verify(note, signal);
    const report = copy?.report;
    if (!report) return null;
    const raw = await byId("library", report.id, entry, signal);
    if (
      raw.version !== report.version ||
      raw.title !== report.title ||
      raw.corrected
    )
      return null;
    return raw;
  });
  if (!data)
    return (
      <p role="status">
        {error || data === null
          ? "日报已更新或无法核对，请重新打开这期简报。"
          : "正在核对日报版本…"}
      </p>
    );
  return (
    <article aria-label="整份日报">
      <h4>{data.title}</h4>
      <p className={s.body}>{data.body}</p>
    </article>
  );
}
function Checked({ note }: { note: Note }) {
  const [full, setFull] = useState(false);
  const { data, error, reload } = useRead("receipt-check", (s) =>
    verify(note, s),
  );
  if (!data?.report)
    return (
      <div role="status">
        {error || data === null
          ? "无法唯一核对这条摘录与日报的对应关系，保留简报摘录。"
          : "正在核对收录时间、出处和版本…"}
        {error && (
          <button className="text-link" onClick={reload}>
            重试
          </button>
        )}
      </div>
    );
  return (
    <section aria-label="已核对的日报条目">
      <h4>
        {data.report.title} · 第 {data.report.position} 条
      </h4>
      <p className={s.body}>
        {data.state === "available"
          ? data.text
          : "这条资讯仅有摘录，未提供该条原文。"}
      </p>
      <button
        type="button"
        className="text-link"
        aria-expanded={full}
        onClick={() => setFull(!full)}
      >
        {full ? "收起整份日报" : "查看整份日报"}
      </button>
      {full && <Report note={note} />}
    </section>
  );
}
export function BriefReceipt({ note }: { note: Note }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    function hide() {
      setOpen(false);
    }
    window.addEventListener("pagehide", hide);
    window.addEventListener("offline", hide);
    document.addEventListener("visibilitychange", hide);
    return () => {
      window.removeEventListener("pagehide", hide);
      window.removeEventListener("offline", hide);
      document.removeEventListener("visibilitychange", hide);
    };
  }, []);
  if (note.state !== "available") return null;
  return (
    <div className={s.frame}>
      <button
        className="text-link"
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
      >
        {open ? "收起原文与日报" : "核对原文与日报"}
      </button>
      {open && <Checked note={note} />}
    </div>
  );
}

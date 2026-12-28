import type { Article, Card, Project } from "@/lib/contracts";
import { answerGap } from "@/lib/library";
import { readableTitle } from "@/lib/readable";
import { dueText, kindNames, labels, originNames, stamp, type View } from "@/lib/today";
import {
  ArrowRight,
  Article as Paper,
  CaretRight,
  ChatCircleText,
  Compass,
  FileDoc,
  FilePdf,
  FileText,
  Flask,
  Planet,
  Waveform,
  WarningCircle,
} from "./icons";

export type Open = (view: View) => void;

export function SectionHead({
  title,
  more,
  action,
}: {
  title: string;
  more?: string;
  action?: () => void;
}) {
  return (
    <div className="section-head">
      <h2>{title}</h2>
      {more && action && (
        <button className="text-link" onClick={action}>
          {more}
          <ArrowRight size={15} aria-hidden />
        </button>
      )}
    </div>
  );
}
export function Problem({ message, retry }: { message: string; retry: () => void }) {
  return (
    <div className="read-problem" role="alert">
      <WarningCircle size={19} aria-hidden />
      <span>{message}</span>
      <button className="text-link" type="button" onClick={retry}>
        重新读取
      </button>
    </div>
  );
}
export function ProjectRows({
  projects,
  today,
  open,
}: {
  projects: Project[];
  today: string;
  open: Open;
}) {
  return (
    <div className="action-list">
      {projects.map((p) => {
        const [Icon, color] = p.pending
          ? ([Waveform, "green"] as const)
          : p.bucket === "today" || p.bucket === "overdue"
            ? ([Paper, "orange"] as const)
            : ([Flask, "blue"] as const);
        return (
          <button className="row project-row" key={p.id} onClick={() => open(`project:${p.id}`)}>
            <span className={"badge-icon " + color}>
              <Icon size={21} aria-hidden />
            </span>
            <span className="row-copy">
              <strong>{p.next_step || "下一步待补充"}</strong>
              <span>
                {p.name}
                {p.stage && (
                  <>
                    {" "}
                    <i>·</i> {p.stage}
                  </>
                )}
              </span>
            </span>
            <span className="row-tail">
              {p.pending > 0 && (
                <span className="tag orange">{p.pending > 1 ? p.pending + " 项" : ""}待核对</span>
              )}
              <span className={"due " + p.bucket}>{dueText(p, today)}</span>
            </span>
            <CaretRight size={15} weight="light" aria-hidden />
          </button>
        );
      })}
    </div>
  );
}
function iconFor(c: Card) {
  if (c.category === "question") return ChatCircleText;
  const file = c.sources[0]?.locator.toLowerCase() || "";
  return file.endsWith(".pdf") ? FilePdf : file.endsWith(".docx") ? FileDoc : FileText;
}
export function Entries({
  cards,
  projects,
  today,
  open,
}: {
  cards: Card[];
  projects: Project[];
  today: string;
  open: Open;
}) {
  return (
    <div className="entry-list">
      {cards.map((c) => {
        const Icon = iconFor(c);
        const project = projects.find((p) => c.project_ids.includes(p.id));
        const source = c.sources[0]?.source;
        return (
          <button
            className="row entry-row"
            key={c.id}
            data-entry={c.id}
            onClick={() => open(`entry:${c.id}`)}
          >
            <span className="badge-icon">
              <Icon size={19} weight="light" aria-hidden />
            </span>
            <span className="row-copy">
              <strong>{readableTitle(c.title, c.missing ? "" : c.excerpt)}</strong>
              <span>
                {labels[c.category]}
                {source && (
                  <>
                    {" "}
                    <i>·</i> {originNames[source]}
                  </>
                )}{" "}
                <i>·</i> {stamp(c.updated_at, today)}
              </span>
            </span>
            {c.missing ? (
              <span className="tag soft">{answerGap(c.missing).label}</span>
            ) : project ? (
              <span className="tag green">{project.name}</span>
            ) : c.corrected ? (
              <span className="tag soft">已修订</span>
            ) : null}
            <CaretRight size={15} weight="light" aria-hidden />
          </button>
        );
      })}
    </div>
  );
}
export function Highlights({ items, open }: { items: Article[]; open: Open }) {
  return (
    <div className="highlights">
      {items.map((item, index) => {
        const method = item.kind === "practice";
        const Icon = method ? Compass : Planet;
        return (
          <button className="highlight" key={index} onClick={() => open(`article:${index}`)}>
            <span className={method ? "green-text" : "blue-text"}>
              <Icon size={17} aria-hidden />
              {method ? "方法库" : "AI 观察"} <i>·</i> {item.kind ? kindNames[item.kind] : "资料线索"}
            </span>
            <strong>{readableTitle(item.title, item.excerpt)}</strong>
            <ArrowRight size={15} weight="light" aria-hidden />
          </button>
        );
      })}
    </div>
  );
}

import type { ProgressCard, Shared } from "@/lib/device-scope";
import { Stack, FileText, Clock } from "./icons";

export function SharedContent({
  value,
}: {
  value: ProgressCard | { title: string; summary: string };
}) {
  if ("summary" in value)
    return (
      <div className="device-content">
        <h3>
          <FileText aria-hidden size={19} />
          {value.title}
        </h3>
        <p>{value.summary}</p>
      </div>
    );
  return (
    <div className="device-content">
      <h3>
        <Stack aria-hidden size={20} />
        {value.alias}
        {value.stage && <span className="work-badge">{value.stage}</span>}
      </h3>
      <p>{value.latest}</p>
      {(value.next || value.due) && (
        <dl>
          {value.next && (
            <>
              <dt>下一步</dt>
              <dd>{value.next}</dd>
            </>
          )}
          <dt>截止日</dt>
          <dd>
            {value.due ? (
              <time dateTime={value.due}>{value.due}</time>
            ) : (
              "未提供"
            )}
          </dd>
        </dl>
      )}
      {value.updated && (
        <p className="device-updated">
          <Clock aria-hidden size={16} />
          <time dateTime={value.updated}>
            {value.updated.replace("T", " ")} 更新
          </time>
        </p>
      )}
      {value.history.length > 0 && (
        <ol aria-label="项目历程">
          {value.history.map(([when, text], i) => (
            <li key={i}>
              <span>{when}</span>
              {text}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export function SavedContent({ item }: { item: Shared }) {
  return (
    <SharedContent
      value={
        "progress" in item
          ? item.progress
          : {
              title: item.kind === "research" ? "研究摘要" : "项目摘要",
              summary: item.summary,
            }
      }
    />
  );
}

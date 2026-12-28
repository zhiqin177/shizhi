import type { Entry } from "@/lib/operations";
import { loadDetail } from "@/lib/reader-data";
import { useJourney, type NewsPlace } from "./library-journey";
import { useRead } from "./use-work";

export function NewsReceipt({ item }: { item: Entry }) {
  const {
    state: { pending },
  } = useJourney();
  if (!pending || !("article" in pending) || pending.report !== item.id)
    return null;
  return <Receipt item={item} origin={pending} />;
}

function Receipt({ item, origin }: { item: Entry; origin: NewsPlace }) {
  const key = "article:" + origin.article;
  const { data, error, reload } = useRead(
    [key, origin.version, item.id, item.version].join(":"),
    async (s) => {
      const detail = await loadDetail(
        {
          link: { key, version: origin.version, title: "" },
          scope: { section: "all", q: "", daily_only: true },
          anchor: key,
        },
        s,
      );
      const copy = detail.item.daily_original;
      // A second report may carry the same story. Never borrow its position.
      if (
        !copy?.report ||
        copy.report.id !== item.id ||
        copy.report.version !== item.version ||
        (copy.report.title !== item.title && !item.corrected)
      )
        return null;
      return { title: detail.item.title, copy, position: copy.report.position };
    },
  );
  if (!data)
    return (
      <div className="work-aside" role="status">
        {error || data === null
          ? "无法核实这条资讯在当前日报中的位置，请对照整份日报。"
          : "正在核对日报位置…"}
        {error && (
          <button type="button" className="text-link" onClick={reload}>
            重试
          </button>
        )}
      </div>
    );
  return (
    <section className="work-panel news-receipt" aria-label="回查的资讯">
      <span className="work-badge">日报第 {data.position} 条</span>
      <h2>{data.title}</h2>
      <p>
        {data.copy.state === "available"
          ? data.copy.text
          : "这条资讯没有可核实的完整正文，请对照下方日报。"}
      </p>
    </section>
  );
}

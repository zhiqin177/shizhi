import { useRef, useState } from "react";
import type { Method } from "@/lib/journal";
import { ExternalSource } from "./edition";
import { Copy, Check } from "./icons";
export function MethodInfo({ item }: { item: Method }) {
  const area = useRef<HTMLTextAreaElement>(null);
  const [status, show] = useState<"idle" | "ok" | "manual">("idle");
  async function copy() {
    try {
      await navigator.clipboard.writeText(item.template);
      show("ok");
    } catch {
      area.current?.focus();
      area.current?.select();
      show("manual");
    }
  }
  return (
    <div className="method-body">
      <p className="method-applies">{item.applies}</p>
      <h3>怎么做</h3>
      <ol>
        {item.steps.map((step, i) => (
          <li key={i}>
            <span aria-hidden>{String(i + 1).padStart(2, "0")}</span>
            <div>{step}</div>
          </li>
        ))}
      </ol>
      <div className="method-example">
        <h3>举个例子</h3>
        <p>{item.example}</p>
      </div>
      <h3>什么时候先别用</h3>
      <p>{item.limit}</p>
      <div className="method-copy">
        <h3>可复用模板</h3>
        <button type="button" className="text-link" onClick={copy}>
          {status === "ok" ? (
            <Check size={17} aria-hidden />
          ) : (
            <Copy size={17} aria-hidden />
          )}
          {status === "ok" ? "已复制" : "复制模板"}
        </button>
      </div>
      <textarea
        ref={area}
        className="work-input"
        aria-label="可复用模板"
        readOnly
        value={item.template}
        rows={Math.min(10, Math.max(4, item.template.split("\n").length + 1))}
      />
      {status !== "idle" && (
        <p role="status" className="work-quiet">
          {status === "ok"
            ? "模板已复制到剪贴板。"
            : "已选中模板。浏览器不允许直接复制，请按 ⌘C 或长按复制。"}
        </p>
      )}
      <div className="work-line method-credit">
        <span>{item.source}</span>
        <ExternalSource url={item.url}>阅读原文</ExternalSource>
      </div>
    </div>
  );
}

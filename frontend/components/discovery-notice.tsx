"use client";
import { useState } from "react";
import Link from "next/link";
import { call } from "@/lib/client";
import { z } from "zod";
import { ArrowRight, Laptop, X } from "./icons";

const state = z.object({ version: z.int().positive(), dismissed: z.boolean() });
export function DiscoveryNotice({ count }: { count: number }) {
  const [mode, set] = useState<"idle" | "busy" | "hidden" | "failed">("idle");
  async function dismiss() {
    if (mode === "busy") return;
    set("busy");
    try {
      const { version } = await call("desk/discovery", state);
      const result = await call("desk/discovery", state, undefined, "PATCH", {
        version,
        confirm: true,
      });
      set(result.dismissed ? "hidden" : "failed");
    } catch {
      set("failed");
    }
  }
  if (mode === "hidden") return null;
  return (
    <section className="discover-note" aria-label="首次发现">
      <span className="disc-mark">
        <Laptop aria-hidden size={24} />
      </span>
      <div>
        <h2>
          {count ? "发现 " + count + " 个本机 AI 应用" : "添加你的 AI 应用"}
        </h2>
        <p>
          {count
            ? "仅识别了安装信息。选择用途后，可分别允许读取和开启收件。"
            : "可先手动添加应用并归类，之后再选择读取范围。"}
        </p>
        {mode === "failed" && <p role="alert">暂时无法关闭提示，请重试。</p>}
      </div>
      <Link href="/sources#discover" prefetch={false}>
        {count ? "选择应用" : "手动添加"}
        <ArrowRight size={17} aria-hidden />
      </Link>
      <button
        onClick={dismiss}
        disabled={mode === "busy"}
        className="icon-button"
        aria-label="关闭发现提示"
      >
        <X size={17} aria-hidden />
      </button>
    </section>
  );
}

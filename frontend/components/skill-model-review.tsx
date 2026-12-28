"use client";
import { useEffect, useRef, useState } from "react";
import type { z } from "zod";
import { explain } from "@/lib/client";
import type { proposal } from "@/lib/read-preferences";
import {
  type Intent,
  type Plan,
  requestDraft,
  reviewIntent,
  stopWriting,
} from "@/lib/skill-authoring";
import s from "./reading-settings.module.css";

export function SkillModelReview({
  intent,
  title,
  valid,
  accept,
  locked,
  lock,
}: {
  intent: Intent;
  title: string;
  valid: boolean;
  accept: (value: z.infer<typeof proposal>) => void;
  locked: boolean;
  lock: (busy: boolean) => void;
}) {
  const [plan, show] = useState<Plan>();
  const [publicOnly, attest] = useState(false);
  const [metered, consent] = useState(false);
  const [error, report] = useState("");
  const ctrl = useRef<AbortController | null>(null);
  const ticket = useRef<string | null>(null);

  // The parent keys this component to the exact input, category and generation.
  useEffect(
    () => () => {
      ctrl.current?.abort();
      if (ticket.current) void stopWriting(ticket.current).catch(() => {});
    },
    [],
  );

  function clear() {
    show(undefined);
    attest(false);
    consent(false);
  }
  async function run() {
    if (ctrl.current || locked || !valid) return;
    const request = new AbortController();
    ctrl.current = request;
    lock(true);
    report("");
    try {
      if (!plan) {
        const p = await reviewIntent(intent, title, request.signal);
        if (!request.signal.aborted) {
          ticket.current = p.id;
          show(p);
        } else void stopWriting(p.id).catch(() => {});
      } else {
        const draft = await requestDraft(
          plan,
          publicOnly,
          metered,
          request.signal,
        );
        if (request.signal.aborted) return;
        ticket.current = null;
        accept(draft);
      }
    } catch (e) {
      if (!request.signal.aborted) {
        if (ticket.current) void stopWriting(ticket.current).catch(() => {});
        ticket.current = null;
        clear();
        report(
          plan
            ? "未能取回有效草稿。若已发送，请先核对用量。没有自动重发，可改用本机模板。"
            : explain(e).message + " 可继续使用本机模板。",
        );
      }
    } finally {
      if (ctrl.current === request) {
        ctrl.current = null;
        lock(false);
      }
    }
  }

  function close() {
    ctrl.current?.abort();
    ctrl.current = null;
    const id = ticket.current;
    ticket.current = null;
    if (id) void stopWriting(id).catch(() => {});
    report(
      locked ? "已停止等待，已发出的内容无法撤回。请核对刷新的账户用量。" : "",
    );
    clear();
    lock(false);
  }
  return (
    <aside className={s.note} aria-label="AI 助写">
      {plan ? (
        <>
          <strong>核对本次发送内容</strong>
          <p>
            {plan.target} · {plan.model}
          </p>
          <p>
            {plan.title} · {plan.brief}
          </p>
          <p>
            只发送以上类别和需求，附固定的写作说明。不会读取资料、启动工具或保存为
            Skill。预览 15 分钟内有效。
          </p>
          <label className={s.attest}>
            <input
              type="checkbox"
              checked={publicOnly}
              disabled={locked}
              onChange={(e) => attest(e.target.checked)}
            />
            我已核对，内容可公开，同意本次发送
          </label>
          {plan.metered ? (
            <label className={s.attest}>
              <input
                type="checkbox"
                checked={metered}
                disabled={locked}
                onChange={(e) => consent(e.target.checked)}
              />
              我接受本次按量费用
            </label>
          ) : (
            <p>使用当前订阅额度，不自动换用按量服务。</p>
          )}
          <div className={s.footer}>
            <button type="button" onClick={close}>
              {locked ? "停止等待" : "取消发送"}
            </button>
            <button
              type="button"
              className={s.primary}
              disabled={
                !valid || !publicOnly || plan.metered !== metered || locked
              }
              onClick={() => void run()}
            >
              {locked ? "正在助写…" : "确认发送并助写"}
            </button>
          </div>
        </>
      ) : (
        <div className={s.footer}>
          <strong>AI 助写</strong>
          <button
            type="button"
            disabled={!valid || locked}
            onClick={() => void run()}
          >
            {locked ? "正在核对…" : "预览发送内容"}
          </button>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
    </aside>
  );
}

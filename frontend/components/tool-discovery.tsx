"use client";

import Link from "next/link";
import { useState } from "react";
import { discoveryView, read, type Candidate } from "@/lib/operations";
import {
  previewAddition,
  saveAddition,
  type AdditionReview,
  type Purpose,
  type Tool,
} from "@/lib/tool-access";
import { AppIcon } from "./app-icon";
import { Modal } from "./dialog";
import { useAction, useRead } from "./use-work";
import { ScanConsent } from "./scan-consent";
import s from "./reading-access.module.css";
import t from "./tool-access.module.css";

export const categories = {
  research: "研究问答",
  reports: "资讯报告",
  progress: "项目进度",
};
export const sourcesUrl = "/today?view=settings&panel=sources";

type CandidateChoice = { candidate: Candidate; version: number };

function Inventory({
  tools,
  choose,
  scanning,
  setScanning,
}: {
  tools: Tool[];
  choose: (choice: CandidateChoice) => void;
  scanning: boolean;
  setScanning: (value: boolean) => void;
}) {
  const { data, reload, install, error } = useRead(
    "tools:inventory",
    (signal) => read("discovery", discoveryView, signal),
  );
  const [query, search] = useState("");
  if (!data)
    return error ? (
      <div className={s.notice} role="alert">
        <p>暂时无法读取应用清单。你仍可手动添加。</p>
        <button type="button" className={s.action} onClick={reload}>
          重新核对
        </button>
      </div>
    ) : (
      <p role="status">正在核对已保存的发现范围…</p>
    );
  const matches = data.apps.filter((app) =>
    app.title.toLowerCase().includes(query.trim().toLowerCase()),
  );
  return (
    <>
      <ScanConsent
        view={data}
        version={data.version}
        onPending={setScanning}
        onChange={install}
        summary="选择一项后，还需核对用途并单独允许读取。"
        onRecheck={reload}
      />
      {!data.scan_enabled && !!data.apps.length && (
        <p>发现已关闭。上次的清单不能用于新增授权。</p>
      )}
      {!scanning && data.scan_enabled && !!data.apps.length && (
        <>
          <label className={t.field}>
            查找已发现的工具
            <input
              autoComplete="off"
              type="search"
              value={query}
              onChange={(e) => search(e.target.value)}
            />
          </label>
          {!matches.length && (
            <p role="status">没有匹配的应用，可改用手动添加。</p>
          )}
          {matches.map((app) => {
            const added = tools.some((tool) => tool.app === app.key);
            return (
              <div key={app.key} className={s.row}>
                <AppIcon icon={app.icon}>
                  <span className={s.circle} aria-hidden>
                    {app.title.slice(0, 1)}
                  </span>
                </AppIcon>
                <div className={s.copy}>
                  <strong>{app.title}</strong>
                  <p>
                    {added
                      ? "已归类，请在权限管理中核对范围。"
                      : "只读取你单独选定的文件或报告收件箱。"}
                  </p>
                  {app.native && !added && (
                    <Link
                      className={t.inline}
                      prefetch={false}
                      href={sourcesUrl}
                    >
                      需要使用内置来源？前往资料来源
                    </Link>
                  )}
                </div>
                <button
                  type="button"
                  className={s.action}
                  disabled={added}
                  onClick={() =>
                    choose({ candidate: app, version: data.version })
                  }
                >
                  {added ? "已添加" : "选择"}
                </button>
              </div>
            );
          })}
        </>
      )}
    </>
  );
}

export function AddTool({
  tools,
  discovery,
  close,
  changed,
}: {
  tools: Tool[];
  discovery: boolean;
  close: () => void;
  changed: (message: string) => void;
}) {
  const [inventory, open] = useState(false);
  const [scanned, markScan] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [choice, select] = useState<CandidateChoice>();
  const [name, rename] = useState("");
  const [purpose, choose] = useState<Purpose | "">("");
  const [review, show] = useState<AdditionReview>();
  const action = useAction();

  function cancel() {
    if (action.busy || scanning) return;
    if (scanned || action.blocked) changed("");
    else close();
  }
  function chooseCandidate(next?: CandidateChoice) {
    action.clear();
    select(next);
    rename(next?.candidate.title ?? "");
    choose("");
    open(false);
  }
  function preview() {
    if (!purpose || !name.trim()) return;
    const input = { name: name.trim(), purpose };
    void action.submit(
      () =>
        previewAddition(
          choice
            ? {
                ...input,
                app: choice.candidate.key,
                discovery_version: choice.version,
              }
            : input,
        ),
      show,
    );
  }
  return (
    <Modal
      key={inventory ? "inventory" : review ? "review" : "add"}
      title={inventory ? "发现本机工具" : review ? "核对工具用途" : "添加工具"}
      onClose={cancel}
      variant={s.dialog + " " + t.dialog}
    >
      {inventory ? (
        <>
          <Inventory
            tools={tools}
            choose={chooseCandidate}
            scanning={scanning}
            setScanning={(busy) => {
              setScanning(busy);
              if (busy) markScan(true);
            }}
          />
          <footer className={s.footer}>
            <button
              type="button"
              className={s.action}
              disabled={scanning}
              onClick={cancel}
            >
              关闭
            </button>
            <button
              type="button"
              className={s.link}
              disabled={scanning}
              onClick={() => chooseCandidate()}
            >
              手动添加
            </button>
          </footer>
        </>
      ) : (
        <>
          {review ? (
            <>
              <div className={s.copy}>
                <strong>
                  {review.details.name} · {categories[review.details.purpose]}
                </strong>
                <p>{review.details.basis}</p>
                <p>{review.details.scope}</p>
              </div>
              <p className={t.impact}>{review.details.impact}</p>
            </>
          ) : (
            <>
              <p>
                可直接填写工具名称，不必扫描本机。保存用途后，再选择允许读取的位置。
              </p>
              {discovery && (
                <div className={s.actions}>
                  <button
                    className={s.action}
                    type="button"
                    disabled={action.disabled}
                    onClick={() => open(true)}
                  >
                    从本机发现
                  </button>
                  {choice && (
                    <button
                      type="button"
                      className={s.link}
                      disabled={action.disabled}
                      onClick={() => chooseCandidate()}
                    >
                      改为手动添加
                    </button>
                  )}
                </div>
              )}
              {choice && <p>来自本机清单 · {choice.candidate.title}</p>}
              <label className={t.field}>
                工具名称
                <input
                  data-initial
                  autoComplete="off"
                  maxLength={32}
                  disabled={action.disabled}
                  value={name}
                  onChange={(e) => rename(e.target.value)}
                  placeholder="仅填写显示名称"
                />
              </label>
              <label className={t.field}>
                用途
                <select
                  disabled={action.disabled}
                  value={purpose}
                  onChange={(e) => choose(e.target.value as Purpose | "")}
                >
                  <option value="">请选择一项用途</option>
                  <option value="research">研究问答 · 一份问答导出文件</option>
                  <option value="reports">资讯报告 · 一个专用收件箱</option>
                  <option value="progress">
                    项目进度 · 一个跟进中项目的进度文件
                  </option>
                </select>
              </label>
              <p className={s.help}>
                拾知只在本机收件，不登录应用、不执行命令、不代发资料。
              </p>
            </>
          )}
          {action.error && (
            <p className={s.notice} role="alert">
              {action.error.message}
            </p>
          )}
          <footer className={s.footer}>
            <button
              type="button"
              className={s.action}
              disabled={action.busy}
              onClick={cancel}
            >
              {action.blocked ? "关闭并刷新" : "取消"}
            </button>
            {review && (
              <button
                type="button"
                className={s.link}
                disabled={action.disabled}
                onClick={() => {
                  show(undefined);
                  action.clear();
                }}
              >
                返回修改
              </button>
            )}
            {review ? (
              <button
                type="button"
                className={s.primary}
                disabled={action.disabled}
                onClick={() =>
                  void action.submit(
                    () => saveAddition(review),
                    () =>
                      changed("工具已添加。选择「允许读取」可继续核对范围。"),
                  )
                }
              >
                确认添加
              </button>
            ) : (
              <button
                type="button"
                className={s.primary}
                disabled={
                  !purpose ||
                  !name.trim() ||
                  name.trim().length > 32 ||
                  action.disabled
                }
                onClick={preview}
              >
                预览用途
              </button>
            )}
          </footer>
        </>
      )}
    </Modal>
  );
}

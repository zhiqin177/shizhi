"use client";

import { useState } from "react";
import {
  defaultChanges,
  updateChanges,
  forReader,
  isInitial,
  readTypography,
  saveTypography,
  type Typography,
} from "./desktop-reader/typography";
import * as api from "@/lib/reader-data";
import { Modal } from "./dialog";
import { ActionNotice, Published } from "./read-ui";
import { useAction, useDirty, useRead } from "./use-work";
import { ReadState } from "./work";
import {
  AppearanceSample,
  loadAppearance,
  paperAttributes,
  saveAppearance,
  type Appearance,
} from "./desktop-reader/appearance";
import reader from "./desktop-reader/reader.module.css";
import style from "./reading-settings.module.css";
import {
  all,
  DailyCitation,
  dailyFallback,
  dailyGap,
  storyTitle,
} from "./daily-reading/feed";

async function loadSample(signal: AbortSignal) {
  const result = await api.post(
    "reading/feed",
    api.feed,
    { ...all, limit: 20 },
    signal,
  );
  const link =
    result.items.find(
      (item) =>
        !item.missing &&
        (item.daily_original?.state === "available" ||
          item.summary_kind !== "missing"),
    ) ?? result.items[0];
  if (!link) return null;
  return api.loadDetail(
    { link, scope: all, anchor: link.key, snapshot: result.snapshot },
    signal,
  );
}

function sampleCopy(detail: api.Detail) {
  const { item, body, body_kind } = detail;
  if (item.key.startsWith("article:")) {
    const original = item.daily_original;
    if (original?.state === "available")
      return { notice: "", text: original.text };
    const fallback = dailyFallback(detail);
    return {
      notice: dailyGap(item) + (fallback ? " · " + fallback.label : ""),
      text: fallback?.text,
    };
  }
  if (item.missing || body_kind === "missing" || !body.trim())
    return { notice: item.missing ? "原回答待补充" : "原文未提供", text: "" };
  return {
    notice: {
      original: "",
      manual: "本人修订",
      excerpt: "仅有摘录",
      unknown: "原文状态未确认",
      review: "待核对内容",
    }[body_kind],
    text: body,
  };
}

function Trial({ value, close }: { value: Appearance; close: () => void }) {
  const { data, error, reload } = useRead("typography:trial", loadSample);
  const copy = data && sampleCopy(data);
  return (
    <Modal title="试读一篇文章" variant={style.trial} onClose={close}>
      {data === undefined ? (
        <ReadState error={error} reload={reload} />
      ) : data === null ? (
        <p className="rd-help">
          当前列表没有可试读的内容。仍可用设置页的短文预览排版。
        </p>
      ) : (
        <article
          className={reader.reader + " " + style.paper}
          {...paperAttributes(value)}
        >
          <h3>{storyTitle(data.item)}</h3>
          <Published item={data.item} />
          <DailyCitation
            item={data.item}
            link={api.externalLink(data.item.daily_original?.url || data.url)}
          />
          {copy?.notice && <p className={style.notice}>{copy.notice}</p>}
          {copy?.text && (
            <div className={reader.copy}>
              <div className={"original " + style.body}>{copy.text}</div>
            </div>
          )}
        </article>
      )}
      <div className="reading-actions">
        <button type="button" className="reading-primary" onClick={close}>
          返回阅读排版
        </button>
        <span className="rd-help">试读不保存排版或阅读记录。</span>
      </div>
    </Modal>
  );
}

function Format({
  record,
  install,
  reload,
}: {
  record: Typography;
  install: (record: Typography) => void;
  reload: () => void;
}) {
  const [baseline, setBaseline] = useState(() =>
    isInitial(record) ? loadAppearance() : forReader(record.preferences),
  );
  const [changed, touch] = useState<Partial<Appearance>>({});
  const sample = { ...baseline, ...changed };
  const [trial, show] = useState(false);
  const [saved, say] = useState("");
  const action = useAction();
  const dirty = Object.keys(changed).length > 0;
  const canLeave = useDirty(dirty);
  const p = record.preferences;
  const limited =
    record.version > 1 &&
    (p.font_size < 16 ||
      p.font_size > 23 ||
      p.font === "mono" ||
      p.font === "system" ||
      !["white", "ivory"].includes(p.paper) ||
      Math.abs(p.font_size * p.line_height - forReader(p).line) > 0.15);
  function update(patch: Partial<Appearance>) {
    touch(updateChanges(baseline, changed, patch));
    say("");
  }
  function reset() {
    touch(defaultChanges(record, baseline));
    say("");
  }
  function save() {
    void action.submit(
      () => saveTypography(record, sample, changed),
      (accepted) => {
        install(accepted);
        setBaseline(sample);
        touch({});
        say(
          saveAppearance(sample)
            ? "排版已保存，重新进入正文后生效。"
            : "已保存到本机服务，浏览器未能保存。正文可能仍使用原来的排版。",
        );
      },
    );
  }
  return (
    <>
      <div className="reading-heading">
        <h1>阅读排版</h1>
        <button disabled={action.disabled} onClick={reset}>
          恢复默认
        </button>
      </div>
      <p className="rd-help">
        调整字体、字号、行距和纸色。保存后会同时更新本机服务和当前浏览器的正文排版。
      </p>
      {limited && (
        <p className="rd-help">
          旧版的部分选项按最接近的桌面样式预览。保留未调整的旧设置，字号和行距联动。
        </p>
      )}
      <div className="reading-format">
        <fieldset
          disabled={action.disabled}
          className={style.sample}
          aria-label="阅读排版选项"
        >
          <AppearanceSample value={sample} saved change={update} />
        </fieldset>
        <div className="reading-actions">
          <button
            type="button"
            className="reading-primary"
            disabled={action.disabled}
            onClick={save}
          >
            {action.busy ? "正在保存…" : "保存排版"}
          </button>
          <button
            type="button"
            aria-haspopup="dialog"
            onClick={() => show(true)}
          >
            试读一篇文章
          </button>
        </div>
        <ActionNotice
          error={action.error}
          retry={() => {
            if (canLeave()) reload();
          }}
        />
        <p role="status" className="rd-help">
          {dirty ? "修改尚未保存" : saved}
        </p>
      </div>
      {trial && <Trial value={sample} close={() => show(false)} />}
    </>
  );
}
export function FormatPanel() {
  const state = useRead("shared-typography", readTypography);
  return state.data ? (
    <Format record={state.data} install={state.install} reload={state.reload} />
  ) : (
    <ReadState error={state.error} reload={state.reload} />
  );
}

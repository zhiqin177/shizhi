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
import { faces, leading, papers, sizes } from "@/lib/print-settings";
import { Group, Select, Icon, Pending, Pop } from "./settings/controls";
import ui from "./settings/settings.module.css";
import fmt from "./settings/format.module.css";
import { ActionNotice, Published } from "./read-ui";
import { useAction, useDirty, useRead } from "./use-work";
import { ReadState } from "./work";
import {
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
    <div className={fmt.trial}>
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
    </div>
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
  const [sampleIndex, cycle] = useState(0);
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
      p.paper === "custom" ||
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
  const disabled = action.disabled;
  return (
    <Group
      id="appearance"
      title="阅读排版"
      tools={
        <Pop tone="quiet" label="试读一篇文章" value="试读一篇文章" wide>
          {(close) => <Trial value={sample} close={close} />}
        </Pop>
      }
    >
      <div className={fmt.body}>
        <div className={fmt.controls} role="group" aria-label="正文排版">
          <strong>正文</strong>
          <Select
            label="正文字体"
            disabled={disabled}
            current={sample.font}
            choices={faces}
            choose={(font) => update({ font })}
            explanation="字体取自本机。文楷未安装时优先使用系统楷体。"
          />
          <div className={fmt.size}>
            <button
              aria-label="缩小字号"
              disabled={disabled || sample.size <= 16}
              onClick={() => update({ size: sample.size - 1 })}
            >
              <Icon name="minus" />
            </button>
            <Select
              label="字号"
              tone="small"
              current={sample.size}
              choices={sizes}
              disabled={disabled}
              choose={(size) => update({ size })}
            />
            <button
              aria-label="放大字号"
              disabled={disabled || sample.size >= 23}
              onClick={() => update({ size: sample.size + 1 })}
            >
              <Icon name="plus" />
            </button>
          </div>
          <Select
            label="行距"
            disabled={disabled}
            current={sample.line}
            choices={leading}
            choose={(line) => update({ line })}
          />
          <Select
            label="纸色"
            disabled={disabled}
            current={sample.paper}
            choices={papers.map((p) => ({ ...p, swatch: p.key }))}
            choose={(paper) => update({ paper })}
          />
          <button className={ui.link} disabled={disabled} onClick={reset}>
            恢复默认
          </button>
        </div>
        <div
          className={fmt.sample + " " + reader.reader}
          {...paperAttributes(sample)}
          aria-label="排版试读"
        >
          <p>{paragraphs[sampleIndex]}</p>
        </div>
        <div className={fmt.bottom}>
          <button
            className={ui.link}
            onClick={() => cycle((sampleIndex + 1) % paragraphs.length)}
          >
            换一段
          </button>
          <span role="status">
            {dirty ? "修改尚未保存" : saved || "调整只影响这里的试读。"}
          </span>
          <button
            className={ui.btn}
            disabled={!dirty || action.busy}
            onClick={() => {
              touch({});
              say("");
            }}
          >
            取消调整
          </button>
          <button
            className={ui.primary}
            onClick={save}
            disabled={!dirty || disabled}
          >
            {action.busy ? "正在保存…" : "保存排版"}
          </button>
        </div>
        {limited && (
          <p className={ui.note}>
            部分原设置按最接近的样式试读。保存时只修改调整过的项目。
          </p>
        )}
        <ActionNotice
          error={action.error}
          retry={() => {
            if (canLeave()) reload();
          }}
        />
      </div>
    </Group>
  );
}
const paragraphs = [
  "合上电脑时，拾知会记住你读到的那一段。\n第二天再打开文章，原句和旁边的摘记还在一起。",
  "读到值得留下的一句话，就把它摘下来。\n写下当时的想法，以后还能从这句话回到原文。",
  "同一件事，不同资料可能有不同说法。\n并排读一读两边的原文，再判断哪些细节值得相信。",
];
export function FormatPanel() {
  const state = useRead("shared-typography", readTypography);
  return state.data ? (
    <Format record={state.data} install={state.install} reload={state.reload} />
  ) : (
    <Group id="appearance" title="阅读排版">
      <Pending error={state.error} retry={state.reload} />
    </Group>
  );
}

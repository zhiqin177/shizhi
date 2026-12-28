import { useState } from "react";
import { Modal } from "@/components/dialog";
import { Sun } from "@/components/icons";

export type Paper = {
  size: number;
  font: "serif" | "sans";
  leading: "tight" | "normal" | "open";
  paper: "white" | "warm" | "dark";
};
export const paperDefaults: Paper = {
  size: 18,
  font: "serif",
  leading: "normal",
  paper: "white",
};

const options = [
  [
    "font",
    "字体",
    [
      ["serif", "宋体"],
      ["sans", "黑体"],
    ],
  ],
  [
    "leading",
    "行距",
    [
      ["tight", "紧凑"],
      ["normal", "标准"],
      ["open", "舒展"],
    ],
  ],
  [
    "paper",
    "纸色",
    [
      ["white", "素白"],
      ["warm", "暖纸"],
      ["dark", "深色"],
    ],
  ],
] as const;

export function DisplaySettings({
  paper,
  change,
  close,
  sample,
}: {
  paper: Paper;
  change: (value: Paper) => void;
  close: () => void;
  sample?: string;
}) {
  const preview = sample && Array.from(sample);
  return (
    <Modal title="阅读设置" onClose={close} variant="room-sheet room-settings">
      <p className="room-preview reading-copy">
        {preview
          ? preview.slice(0, 65).join("") + (preview.length > 65 ? "…" : "")
          : "在这里调整文字大小、字体和行距，找到舒适的阅读方式。"}
      </p>
      <div className="room-choices" role="group" aria-label="字号">
        <span>字号</span>
        <button
          type="button"
          disabled={paper.size <= 15}
          aria-label="减小字号"
          onClick={() => change({ ...paper, size: paper.size - 1 })}
        >
          A −
        </button>
        <output>{paper.size} px</output>
        <button
          type="button"
          disabled={paper.size >= 24}
          aria-label="增大字号"
          onClick={() => change({ ...paper, size: paper.size + 1 })}
        >
          A ＋
        </button>
      </div>
      {options.map(([key, label, values]) => (
        <div key={key} className="room-choices" role="group" aria-label={label}>
          <span>{label}</span>
          {values.map(([value, text]) => (
            <button
              key={value}
              type="button"
              className={"choice-" + value}
              aria-pressed={paper[key] === value}
              onClick={() => change({ ...paper, [key]: value })}
            >
              {key === "paper" && (
                <i aria-hidden className={"ri ri-" + value} />
              )}
              {text}
            </button>
          ))}
        </div>
      ))}
      <p className="room-hint">字号和行距只影响正文。仅在本次阅读中保留。</p>
      <div className="room-shortcuts">
        <a className="text-link" href="#home" onClick={close}>
          每日简报
        </a>
        <a className="text-link" href="#connection" onClick={close}>
          我的连接
        </a>
      </div>
      <footer className="room-actions">
        <button type="button" onClick={() => change(paperDefaults)}>
          恢复默认
        </button>
        <button type="button" onClick={close}>
          完成
        </button>
      </footer>
    </Modal>
  );
}

export function NightMode({
  dark,
  toggle,
}: {
  dark: boolean;
  toggle: () => void;
}) {
  return (
    <button
      type="button"
      onClick={toggle}
      aria-pressed={dark}
      aria-label="夜间模式"
    >
      {dark ? (
        <Sun aria-hidden size={20} />
      ) : (
        <i aria-hidden className="ri ri-moon" />
      )}
      {dark ? "日间模式" : "夜间模式"}
    </button>
  );
}

// Lookup is always available without a model. It has its own empty input,
// so a question or transcript cannot silently become a feed filter.
type Choices = { index: number; title: string; open: () => void }[];
export function VoiceLookup({
  lookup,
  choices,
}: {
  lookup: (term: string) => void;
  choices?: Choices;
}) {
  const [open, show] = useState(false);
  return (
    <>
      <button
        type="button"
        aria-label="语音助手"
        className="room-voice"
        onClick={() => show(true)}
      >
        <i aria-hidden className="ri ri-voice" />
      </button>
      {open && (
        <LookupSheet
          choices={choices}
          lookup={lookup}
          close={() => show(false)}
        />
      )}
    </>
  );
}

export function LookupSheet({
  lookup,
  close,
  choices,
}: {
  choices?: Choices;
  lookup: (term: string) => void;
  close: () => void;
}) {
  const [term, set] = useState("");
  return (
    <Modal title="语音助手" onClose={close} variant="room-sheet">
      {!!choices?.length && (
        <>
          <p className="room-hint">
            选择当前列表中的一条已授权原文开始伴读。选中后不会自动录音。
          </p>
          <div className="room-voice-pick">
            {choices.map((choice) => (
              <button
                key={choice.index}
                type="button"
                onClick={() => {
                  close();
                  choice.open();
                }}
              >
                <strong>{choice.index + 1}.</strong> {choice.title}
              </button>
            ))}
          </div>
        </>
      )}
      <p className="room-hint">
        {choices?.length ? (
          "也可以在已加载内容中直接查找，查找词不会发送。"
        ) : (
          <>
            {choices && "当前列表没有已授权原文。"}
            这里仅作只读查找。不会录音、调用模型或发送你的输入。
          </>
        )}
      </p>
      <label className="room-prompt">
        查找已加载的内容
        <input
          type="search"
          placeholder="输入已加载内容中的词句"
          maxLength={128}
          autoComplete="off"
          spellCheck={false}
          value={term}
          onChange={(event) => set(event.currentTarget.value)}
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              term.trim() &&
              !event.nativeEvent.isComposing
            ) {
              lookup(term.trim());
              close();
            }
          }}
        />
      </label>
      <footer className="room-actions">
        <button type="button" onClick={close}>
          取消
        </button>
        <button
          type="button"
          disabled={!term.trim()}
          onClick={() => {
            lookup(term.trim());
            close();
          }}
        >
          在已加载内容中查找
        </button>
      </footer>
    </Modal>
  );
}

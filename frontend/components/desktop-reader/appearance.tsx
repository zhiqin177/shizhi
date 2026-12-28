import { useEffect, useId, useRef, type ReactNode } from "react";
import { z } from "zod";
import icon from "./glyphs.module.css";
import css from "./reader.module.css";

const schema = z
  .object({
    size: z.number().int().min(16).max(23),
    font: z.enum(["serif", "sans"]),
    line: z.union([z.literal(30), z.literal(34), z.literal(40)]),
    paper: z.enum(["white", "warm", "dark"]),
  })
  .strict();
export type Appearance = z.infer<typeof schema>;
export const defaults: Appearance = {
  size: 19,
  font: "serif",
  line: 34,
  paper: "white",
};
const storageKey = "shizhi.desktop.typography.v1";

const draftKey = storageKey + ".pending";
const draftSchema = z
  .object({ baseline: schema, changed: schema.partial() })
  .strict();

// Only user-selected appearance travels between articles. Never store text,
// identifiers, selection, search criteria, or a copy of the result set.
export function loadAppearance(): Appearance {
  try {
    const data = JSON.parse(localStorage.getItem(storageKey) ?? "null");
    return schema.safeParse(data).data ?? defaults;
  } catch {
    return defaults;
  }
}

export function loadAppearanceDraft(value: Appearance) {
  if (value === defaults) return;
  try {
    const draft = draftSchema.safeParse(
      JSON.parse(localStorage.getItem(draftKey) ?? "null"),
    ).data;
    if (
      draft &&
      (Object.keys(draft.changed) as (keyof Appearance)[]).every(
        (key) => draft.changed[key] === value[key],
      )
    )
      return draft;
  } catch {
    // A stale or unreadable draft never overrides the selected appearance.
  }
}

export function rememberAppearanceDraft(
  baseline: Appearance,
  changed: Partial<Appearance>,
) {
  try {
    if (Object.keys(changed).length)
      localStorage.setItem(draftKey, JSON.stringify({ baseline, changed }));
    else localStorage.removeItem(draftKey);
  } catch {
    // Appearance itself may still be available when storage is full.
  }
}

export function saveAppearance(value: Appearance) {
  try {
    localStorage.setItem(storageKey, JSON.stringify(value));
    rememberAppearanceDraft(value, {});
    return true;
  } catch {
    return false;
  }
}

export function paperAttributes(value: Appearance) {
  return {
    "data-paper": value.paper,
    "data-size": value.size,
    "data-font": value.font,
    "data-line": value.line,
  };
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={css.choices} role="group" aria-label={label}>
      <span>{label}</span>
      {children}
    </div>
  );
}

const papers = [
  ["white", "素白", icon.panelSun],
  ["warm", "暖纸", icon.panelSun1],
  ["dark", "深色", icon.panelMoon],
] as const;

export function AppearanceDialog({
  value,
  change,
  saved,
  service,
  close,
}: {
  value: Appearance;
  change: (patch: Partial<Appearance>) => void;
  saved: boolean;
  service?: ReactNode;
  close: () => void;
}) {
  const panel = useRef<HTMLDialogElement>(null);
  const label = useId();
  useEffect(() => {
    const el = panel.current!;
    const trigger = document.activeElement;
    el.showModal();
    return () => {
      el.close();
      if (trigger instanceof HTMLElement && trigger.isConnected)
        trigger.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={panel}
      aria-labelledby={label}
      className={css.panel}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
      onCancel={(e) => {
        e.preventDefault();
        e.stopPropagation();
        close();
      }}
    >
      <section>
        <header>
          <i className={icon.panelSliders} aria-hidden />
          <h2 id={label}>阅读设置</h2>
          <button type="button" aria-label="关闭阅读设置" onClick={close}>
            <i className={icon.panelX} aria-hidden />
          </button>
        </header>
        <AppearanceControls value={value} change={change} saved={saved} service={service} />
        <footer>
          <button onClick={() => change(defaults)}>恢复默认</button>
          <button onClick={close}>完成</button>
        </footer>
      </section>
    </dialog>
  );
}

export function AppearanceControls({
  value,
  change,
  saved,
  service,
}: {
  value: Appearance;
  change: (value: Partial<Appearance>) => void;
  saved: boolean;
  service?: ReactNode;
}) {
 return (        <div className={css.options}>
          <div className={css.sample} role="group" aria-label="正文预览">
            翻过几页，停下来核对一句话。
            <br />
            再回到刚才读过的地方。
          </div>
          <Row label="字号">
            <button
              disabled={value.size <= 16}
              aria-label="A − 缩小字号"
              onClick={() => change({ size: value.size - 1 })}
            >
              A −
            </button>
            <button
              disabled={value.size >= 23}
              aria-label="A ＋ 放大字号"
              onClick={() => change({ size: value.size + 1 })}
            >
              A ＋
            </button>
            <button onClick={() => change({ size: defaults.size })}>
              标准
            </button>
          </Row>
          <Row label="字体">
            <button
              aria-pressed={value.font === "serif"}
              onClick={() => change({ font: "serif" })}
            >
              宋体
            </button>
            <button
              aria-pressed={value.font === "sans"}
              onClick={() => change({ font: "sans" })}
            >
              黑体
            </button>
          </Row>
          <Row label="行距">
            {([30, 34, 40] as const).map((line, i) => (
              <button
                key={line}
                aria-pressed={line === value.line}
                onClick={() => change({ line })}
              >
                {["紧凑", "标准", "舒展"][i]}
              </button>
            ))}
          </Row>
          <Row label="纸色">
            {papers.map(([paper, name, glyph]) => (
              <button
                key={paper}
                data-swatch={paper}
                aria-pressed={value.paper === paper}
                onClick={() => change({ paper })}
              >
                <i className={glyph} aria-hidden />
                {name}
              </button>
            ))}
          </Row>
          <div className={css.hint}>
            <span>
              {saved
                ? "调整字号和行距仅影响正文。"
                : service
                  ? "浏览器未能保存这次调整。"
                  : "浏览器未能保存，仅对当前文章生效。"}
            </span>
            <output>
              {value.size} px ·{" "}
              {papers.find(([paper]) => value.paper === paper)?.[1]}
            </output>
          </div>
          {service}
        </div>
);
}
export function AppearanceSample(props: Parameters<typeof AppearanceControls>[0]) {
 return <section className={css.reader} data-preview="settings" {...paperAttributes(props.value)}>
 <div className={css.panel}><AppearanceControls {...props}/></div></section>;
}

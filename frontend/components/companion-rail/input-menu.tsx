import { useEffect, useRef, useState, type ReactNode } from "react";
import { AtIcon } from "@phosphor-icons/react/dist/csr/At";
import { BookOpenIcon } from "@phosphor-icons/react/dist/csr/BookOpen";
import { CheckIcon } from "@phosphor-icons/react/dist/csr/Check";
import { FolderOpenIcon } from "@phosphor-icons/react/dist/csr/FolderOpen";
import { GlobeIcon } from "@phosphor-icons/react/dist/csr/Globe";
import { LockIcon } from "@phosphor-icons/react/dist/csr/Lock";
import { NotePencilIcon } from "@phosphor-icons/react/dist/csr/NotePencil";
import { QuotesIcon } from "@phosphor-icons/react/dist/csr/Quotes";
import { SparkleIcon } from "@phosphor-icons/react/dist/csr/Sparkle";
import { StackIcon } from "@phosphor-icons/react/dist/csr/Stack";
import { XIcon } from "@phosphor-icons/react/dist/csr/X";
import { FileText } from "../icons";
import { DeskLink } from "../desk-navigation";
import { route } from "@/lib/reading-navigation";
import { explain } from "@/lib/client";
import {
  readSources,
  type InputModel,
  type InputSkill,
  type InputOptions,
  type InputItem,
} from "./composer-client";
import { AttachmentOrder, type AttachmentReview } from "./attachment-order";
import { FigureVision } from "./figure-vision";
import s from "./input.module.css";

export type Menu =
  "add" | "models" | "skills" | "pins" | "projects" | "vision" | "order";
const art = {
  "model-evaluation": StackIcon,
  "ai-products": GlobeIcon,
  "project-progress": FolderOpenIcon,
  "research-recall": BookOpenIcon,
  "pm-practice": NotePencilIcon,
  "open-technology": SparkleIcon,
};
const titles = {
  add: "添加到本次提问",
  skills: "调用 Skill",
  models: "选择模型",
  pins: "引用原文",
  vision: "读一张公开图片",
  order: "文件节选与排序",
  projects: "选择在研项目",
};

export function Tag({
  kind,
  text,
  disabled,
  remove,
}: {
  kind: "pin" | "file" | "skill" | "project";
  text: string;
  disabled: boolean;
  remove: () => void;
}) {
  const Icon = {
    file: FileText,
    pin: QuotesIcon,
    skill: AtIcon,
    project: FolderOpenIcon,
  }[kind];
  return (
    <div className={s.tag} data-kind={kind}>
      <Icon size={15} aria-hidden />
      <span title={text}>{text}</span>
      <button
        type="button"
        disabled={disabled}
        aria-label={
          "移除" +
          { pin: "原文", file: "附件", skill: "Skill", project: "项目" }[kind]
        }
        onClick={remove}
      >
        <XIcon size={14} weight="bold" aria-hidden />
      </button>
    </div>
  );
}

function Sources({
  type,
  setItem,
}: {
  type: "pins" | "projects";
  setItem: (i: InputItem) => void;
}) {
  const [list, set] = useState<Awaited<ReturnType<typeof readSources>>>();
  const [error, show] = useState("");
  const [query, filter] = useState("");
  useEffect(() => {
    const c = new AbortController();
    void readSources(type, c.signal).then(
      (r) => {
        if (!c.signal.aborted) set(r);
      },
      (e) => {
        if (!c.signal.aborted) show(explain(e).message);
      },
    );
    return () => c.abort();
  }, [type]);
  if (!list) return <p role="status">{error || "正在读取…"}</p>;
  const found = list.items.filter((i) =>
    i.label.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
  );
  return (
    <>
      {list.items.length > 6 && (
        <input
          type="search"
          value={query}
          aria-label={"筛选" + titles[type]}
          onChange={(e) => filter(e.target.value)}
          placeholder="快速查找"
        />
      )}
      {found.map((i) => (
        <button type="button" key={i.id} onClick={() => setItem(i)}>
          {type === "pins" ? (
            <QuotesIcon aria-hidden size={17} />
          ) : (
            <FolderOpenIcon aria-hidden size={17} />
          )}
          <span>{i.label}</span>
        </button>
      ))}
      {!found.length && (
        <p>
          {query
            ? "没有找到匹配项。"
            : type === "pins"
              ? "在文章中选中一句话，点击「问伴读」即可引用。"
              : "还没有在研项目，请先到「在研项目」添加。"}
        </p>
      )}
      {list.more && <p>只列出最近的 {type === "pins" ? 20 : 100} 项。</p>}
    </>
  );
}
function SkillList({
  data,
  select,
}: {
  data: InputOptions;
  select: (i: InputSkill) => void;
}) {
  const [query, filter] = useState("");
  const items = data.skills.filter((i) =>
    i.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
  );
  return (
    <>
      {data.skills.length > 6 && (
        <input
          type="search"
          aria-label="查找 Skill"
          value={query}
          placeholder="查找 Skill"
          onChange={(e) => filter(e.target.value)}
        />
      )}
      {items.map((row) => {
        const Art = art[row.skill];
        return (
          <button
            type="button"
            key={row.draft_id ?? row.skill}
            title={row.scope}
            disabled={!row.enabled}
            onClick={() => select(row)}
          >
            <Art size={19} aria-hidden />
            <span>{row.name}</span>
            <small>
              {!row.enabled
                ? "未启用"
                : row.route === "specialist"
                  ? "支持模型解读"
                  : "仅本机"}
            </small>
          </button>
        );
      })}
      {!items.length && <p>没有找到匹配项。</p>}
      {data.more_skills && <p>这里展示最近启用的 100 项自定义 Skill。</p>}
      {data.skills.some((i) => !i.enabled) && (
        <DeskLink href={route("skills")}>前往 Skill 库启用</DeskLink>
      )}
    </>
  );
}

type MenuProps = {
  active: Menu;
  data?: InputOptions;
  provider: InputModel["provider"];
  status: string;
  close: () => void;
  open: (m: Menu) => void;
  upload: () => void;
  choose: (item: InputItem) => void;
  selectSkill: (skill: InputSkill) => void;
  selectModel: (choice: InputModel) => void;
  refresh: () => void;
  id: string;
  attachment?: AttachmentReview;
};
export function InputMenu({
  active,
  data,
  provider,
  status,
  close,
  open,
  upload,
  choose,
  selectSkill,
  selectModel,
  refresh,
  attachment,
  id,
}: MenuProps) {
  const ref = useRef<HTMLDivElement>(null);
  const choicesReady = !!data && (active === "models" || active === "skills");
  useEffect(() => {
    const box = ref.current;
    const focus =
      box?.querySelector<HTMLInputElement>("input:not([hidden])") ??
      box?.querySelector<HTMLButtonElement>(
        "button:not([disabled]):not([data-close])",
      );
    (focus ?? box)?.focus({ preventScroll: true });
  }, [active, choicesReady]);
  let body: ReactNode;
  if (active === "add") {
    body = (
      <>
        <button type="button" onClick={upload}>
          <i className={s.addFile} aria-hidden />
          <span>添加文件</span>
          <i className={s.nextOption} aria-hidden />
        </button>
        <button type="button" onClick={() => open("pins")}>
          <i className={s.addQuote} aria-hidden />
          <span>引用原文</span>
          <i className={s.nextOption} aria-hidden />
        </button>
        <button type="button" onClick={() => open("skills")}>
          <i className={s.addSkill} aria-hidden />
          <span>调用 Skill</span>
          <i className={s.nextOption} aria-hidden />
        </button>
        <button type="button" onClick={() => open("vision")}>
          <i className={s.addImage} aria-hidden />
          <span>读公开图片</span>
          <i className={s.nextOption} aria-hidden />
        </button>
      </>
    );
  } else if (active === "order")
    body = attachment ? (
      <AttachmentOrder {...attachment} />
    ) : (
      <p>附件已移除。</p>
    );
  else if (active === "vision") body = <FigureVision />;
  else if (active === "pins" || active === "projects")
    body = <Sources key={active} type={active} setItem={choose} />;
  else if (!data)
    body = (
      <>
        <p role="status">{status || "正在核对本机设置…"}</p>
        {status && (
          <button type="button" onClick={refresh}>
            重新读取
          </button>
        )}
      </>
    );
  else if (active === "skills")
    body = <SkillList data={data} select={selectSkill} />;
  else
    body = (
      <>
        {data.models.map((m) => {
          const Art =
            m.provider === "local"
              ? LockIcon
              : m.provider === "chatgpt"
                ? SparkleIcon
                : GlobeIcon;
          return (
            <button
              type="button"
              key={m.provider}
              disabled={!m.ready}
              onClick={() => selectModel(m)}
              aria-pressed={m.provider === provider}
              title={m.target || m.reason}
            >
              <Art size={18} aria-hidden />
              <span>
                {m.label}
                <small>
                  {!m.ready
                    ? m.reason
                    : m.provider === "local"
                      ? "只查本机资料，不外发"
                      : m.model + (m.metered ? " · 按量调用" : " · 订阅")}
                </small>
              </span>
              {m.provider === provider && (
                <CheckIcon aria-hidden size={16} weight="bold" />
              )}
            </button>
          );
        })}
        <DeskLink href={route("models")}>配置对话和语音模型</DeskLink>
      </>
    );
  return (
    <div
      ref={ref}
      tabIndex={-1}
      className={s.menu}
      role="group"
      id={id}
      aria-label={titles[active]}
      data-menu={active}
      onKeyDown={(e) => {
        if ((e.target as HTMLElement).tagName === "SELECT") return;
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          close();
          return;
        }
        if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
        const all = Array.from(
          e.currentTarget.querySelectorAll<HTMLElement>(
            "button:not([disabled]),a,input:not([hidden])",
          ),
        );
        if (!all.length) return;
        e.preventDefault();
        const current = all.indexOf(document.activeElement as HTMLElement);
        all[
          (current + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length
        ]?.focus();
      }}
    >
      <header>
        <strong>{titles[active]}</strong>
        <small>
          {active === "skills" && data
            ? data.skills.length + " 项"
            : active === "models"
              ? "本次提问"
              : ""}
        </small>
        <button data-close type="button" aria-label="关闭菜单" onClick={close}>
          <i className={s.closeMenu} aria-hidden />
        </button>
      </header>
      {body}
    </div>
  );
}

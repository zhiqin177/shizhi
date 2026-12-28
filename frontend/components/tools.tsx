import { useDeskQuery } from "./desk-navigation";
import { isSkillLaunch, afterSkillLaunch } from "@/lib/model-task-targets";
import { useEffect, useState } from "react";
import { Modal } from "./dialog";
import { Find } from "./find";
import {
  CaretRight,
  FileArrowUp,
  MagnifyingGlass,
  PlugsConnected,
  Plus,
  Stack,
} from "./icons";

// Only these non-mutating intents may open a form. The next reload
// must not reopen a form that was cancelled or already submitted.
export function useLaunchAction(
  action: "new" | "source" | "import" | "skill-assist",
  enabled = true,
) {
  const params = useDeskQuery();
  const [requested] = useState(
    enabled &&
      (action === "skill-assist"
        ? isSkillLaunch(params)
        : params.get("action") === action),
  );
  useEffect(() => {
    if (!requested) return;
    const url = new URL(location.href);
    if (action === "skill-assist") {
      const clean = afterSkillLaunch(url);
      if (clean) history.replaceState(history.state, "", clean);
      return;
    }
    url.searchParams.delete("action");
    if (action === "source") url.searchParams.delete("project");
    history.replaceState(
      history.state,
      "",
      url.pathname + url.search + url.hash,
    );
  }, [requested, action]);
  return requested;
}
const shortcuts = [
  {
    name: "新建项目",
    icon: Stack,
    path: "/projects?action=new",
    hint: "记录下一步和截止日",
  },
  {
    name: "导入报告",
    icon: FileArrowUp,
    path: "/library?action=import",
    hint: "把一份已有文件放入知识库",
  },
  {
    name: "添加来源",
    icon: PlugsConnected,
    path: "/sources?action=source",
    hint: "选择要接入的工具或文件夹",
  },
];
export function QuickCreate({ demo }: { demo: boolean }) {
  const [active, show] = useState(false);
  if (demo) return null;
  return (
    <>
      <button
        type="button"
        className="quick-create"
        aria-haspopup="dialog"
        aria-label="快捷添加"
        title="快捷添加"
        onClick={() => show(true)}
      >
        <Plus size={17} weight="bold" aria-hidden />
        <span>添加</span>
      </button>
      {active && (
        <Modal
          title="快捷添加"
          variant="quick-create-dialog"
          onClose={() => show(false)}
        >
          <div className="quick-choices">
            {shortcuts.map(({ name, icon: Icon, path, hint }) => (
              <a key={path} href={path} className="row">
                <span className="work-symbol">
                  <Icon aria-hidden size={22} />
                </span>
                <span className="row-copy">
                  <strong>{name}</strong>
                  <small>{hint}</small>
                </span>
                <CaretRight size={16} aria-hidden />
              </a>
            ))}
          </div>
        </Modal>
      )}
    </>
  );
}
export function WorkFind({ catalogue }: { catalogue: boolean }) {
  const [active, show] = useState(false);
  useEffect(() => {
    function press(event: KeyboardEvent) {
      if (
        catalogue ||
        event.isComposing ||
        !(event.metaKey || event.ctrlKey) ||
        event.key.toLowerCase() !== "k"
      )
        return;
      event.preventDefault();
      if (!document.querySelector("dialog[open]")) show(true);
    }
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [catalogue]);
  return (
    <>
      <button
        type="button"
        className="finder work-finder"
        onClick={() => show(true)}
        aria-haspopup="dialog"
        aria-keyshortcuts={catalogue ? undefined : "Meta+k Control+k"}
      >
        <MagnifyingGlass size={19} aria-hidden />
        <span>查找项目和知识库</span>
        {!catalogue && <kbd>⌘ K</kbd>}
      </button>
      {active && (
        <Modal
          title="查找项目和知识库"
          variant="search-dialog"
          onClose={() => show(false)}
        >
          <Find onApply={catalogue ? () => show(false) : undefined} />
        </Modal>
      )}
    </>
  );
}

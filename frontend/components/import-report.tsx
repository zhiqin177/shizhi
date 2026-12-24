import { useRef, useState } from "react";
import { write, uploaded } from "@/lib/operations";
import { accepted, asBase64, fileProblem } from "@/lib/library";
import { labels } from "@/lib/today";
import { Modal } from "./dialog";
import { FileArrowUp } from "./icons";
import { useAction, useDirty } from "./use-work";
import { ActionError } from "./work";

export const results = {
  added: "报告已收录。",
  updated: "同名报告已更新，旧版本仍可回查。",
  duplicates: "已存在相同内容，没有重复收录。",
  removed: "这份资料曾被移除，未重新导入。",
  ignored: "本次未收录，请检查报告内容。",
};
export function ReportKindOptions() {
  return (
    <>
      {(["competitor", "investigation", "report"] as const).map((k) => (
        <option key={k} value={k}>
          {labels[k]}
        </option>
      ))}
    </>
  );
}
export function ImportReport({
  close,
  finish,
}: {
  close: () => void;
  finish: (message: string, id?: string) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const chooseButton = useRef<HTMLButtonElement>(null);
  const [file, choose] = useState<File>();
  const [kind, set] = useState("");
  const [loaded, progress] = useState<number | null>(0);
  const op = useAction();
  const issue = file ? fileProblem(file) : "";
  const discard = useDirty(!!file && !op.busy && !op.blocked);
  function cancel() {
    if (!op.busy && discard()) close();
  }
  function submit() {
    if (!file || issue) return;
    progress(0);
    void op.submit(
      async () => {
        const content = await asBase64(file, progress);
        progress(null);
        return write("library/import", uploaded, "POST", {
          confirm: true,
          filename: file.name.normalize("NFC"),
          category: kind || null,
          content,
        });
      },
      (result) => finish(results[result.action], result.entry?.id),
    );
  }
  return (
    <Modal title="导入一份报告" variant="work-dialog" onClose={cancel}>
      <div className="work-stack">
        <p className="quiet">
          只读取你选择的文件。单份最多 5 MiB，提取文字最多 12 万字。扫描件请先转成可选择文字的文档。
        </p>
        <input
          type="file"
          hidden
          aria-label="报告文件"
          ref={input}
          accept={accepted}
          onChange={(e) => {
            choose(e.target.files?.[0]);
            e.target.value = "";
            op.clear();
          }}
        />
        <button
          className="file-choice"
          ref={chooseButton}
          data-initial
          disabled={op.disabled}
          onClick={() => input.current?.click()}
        >
          <FileArrowUp size={30} weight="light" />
          <strong>{file ? "更换文件" : "选择文件"}</strong>
          <span>
            {file
              ? file.name + " · " + Math.max(1, Math.ceil(file.size / 1024)) + " KiB"
              : "PDF、DOCX、Markdown、TXT、HTML、CSV"}
          </span>
        </button>
        {file && !op.busy && (
          <button
            type="button"
            className="text-link file-clear"
            disabled={op.blocked}
            onClick={() => {
              chooseButton.current?.focus();
              choose(undefined);
              op.clear();
              progress(0);
            }}
          >
            移除待导入文件
          </button>
        )}
        {file && op.busy && (
          <div className="importing" role="status">
            {loaded === null
              ? "正在交给本机核对格式并提取正文…"
              : "正在读取文件 · " + Math.floor((loaded / file.size) * 100) + "%"}
            <progress aria-label="导入进度" max={file.size} value={loaded ?? undefined} />
          </div>
        )}
        {issue && (
          <div className="error-line" role="alert">
            {issue}
          </div>
        )}
        <label className="work-field">
          报告类型
          <select disabled={op.busy} value={kind} onChange={(e) => set(e.target.value)}>
            <option value="">自动识别</option>
            <ReportKindOptions />
          </select>
        </label>
        <p className="quiet">同名报告可能形成新版本。已修订的内容会保留，不会发送给模型。</p>
        <ActionError error={op.error} />
        <div className="work-actions end">
          <button className="outline-action" onClick={cancel} disabled={op.busy}>
            取消
          </button>
          <button className="work-button" onClick={submit} disabled={!file || !!issue || op.disabled}>
            {op.busy ? "正在读取并核对…" : "确认导入"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

import { useLayoutEffect, useRef, type ReactNode } from "react";
import { X } from "./icons";

export function Modal({
  title,
  onClose,
  children,
  variant = "",
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  variant?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  // A new step can replace this dialog after an asynchronous reply.
  // Make its contents visible and focusable in the same commit.
  useLayoutEffect(() => {
    const el = ref.current!;
    const trigger = document.activeElement;
    el.showModal();
    const initial = el.querySelector<HTMLElement>("[data-initial]") ?? el.querySelector("button");
    initial?.focus({ preventScroll: true });
    return () => {
      el.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      className={"modal " + variant}
      ref={ref}
      aria-labelledby="modal-heading"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-inside">
        <div className="modal-bar">
          <h2 id="modal-heading">{title}</h2>
          <button
            type="button"
            className="icon-button"
            onClick={onClose}
            aria-label="关闭"
            title="关闭"
          >
            <X aria-hidden size={20} />
          </button>
        </div>
        <div className="modal-body" role="region" aria-labelledby="modal-heading" tabIndex={0}>
          {children}
        </div>
      </div>
    </dialog>
  );
}

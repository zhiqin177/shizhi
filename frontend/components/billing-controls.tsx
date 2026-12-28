"use client";

import { useState } from "react";
import { read, settings } from "@/lib/operations";
import { Modal } from "./dialog";
import { ApiEdit, MeteredConfirm } from "./model-accounts";
import { useRead, useWorkspace } from "./use-work";
import { ReadState } from "./work";
import s from "./reading-access.module.css";

type Controls = {
  kind: "metered" | "api";
  changed: (message: string) => void;
};

// Fetch only when the user opens a control. A permission snapshot contains
// just a flag, not the revision required to change the protected settings.
function CurrentSettings({ kind, changed, close }: Controls & { close: () => void }) {
  const { data, error, reload } = useRead("billing:" + kind, (signal) =>
    read("settings", settings, signal),
  );
  if (!data)
    return (
      <Modal
        title={kind === "api" ? "自选 API" : "按量调用"}
        onClose={close}
        variant="work-dialog compact"
      >
        <ReadState error={error} reload={reload} />
      </Modal>
    );
  const Dialog = kind === "api" ? ApiEdit : MeteredConfirm;
  return (
    <Dialog
      cfg={data}
      done={(_, message) => {
        close();
        changed(message);
      }}
      close={close}
    />
  );
}

export function BillingControls({ kind, changed }: Controls) {
  const { demo } = useWorkspace();
  const [open, show] = useState(false);
  if (demo) return <small>体验版只读</small>;
  return (
    <>
      <button type="button" className={s.link} aria-haspopup="dialog" onClick={() => show(true)}>
        {kind === "api" ? "管理接口" : "设置按量调用"}
        <i className={s.detail} aria-hidden />
      </button>
      {open && <CurrentSettings kind={kind} changed={changed} close={() => show(false)} />}
    </>
  );
}

"use client";

import { useEffect, useState } from "react";
import { read, settings } from "@/lib/operations";
import { readHub, taskFor, type ModelHub, type Purpose } from "@/lib/model-hub";
import { readQwen } from "@/lib/qwen-voice";
import { inputChange, readInput } from "@/lib/voice-input";
import { speeds, readSpeed, saveSpeed } from "@/lib/readout-speed";
import { useRead } from "../use-work";
import { Group, Pending, Pop, Row } from "./controls";
import { ConfigureModels } from "./input-model";
import { titleFor } from "./model-labels";
import { Modal } from "../dialog";
import s from "./settings.module.css";
import v from "./services.module.css";

export type ConfigDialog = "api" | "model" | "qwen";

function notifyModels() {
  window.dispatchEvent(new Event(inputChange));
  window.dispatchEvent(new Event("shizhi:models-updated"));
  try {
    const bus = new BroadcastChannel("shizhi.voice.permission.v1");
    bus.postMessage("invalidate");
    bus.close();
  } catch {
    // Capability and revision checks at dispatch remain authoritative.
  }
}

export function useServices() {
  const cfg = useRead("settings:api", (s) => read("settings", settings, s));
  const models = useRead("settings:model-hub", readHub);
  const qwen = useRead("settings:qwen", readQwen);
  const input = useRead("settings:voice-input", readInput);
  const [show, open] = useState<ConfigDialog>();
  function refresh() {
    cfg.reload();
    models.reload();
    qwen.reload();
    input.reload();
    window.dispatchEvent(new Event(inputChange));
  }
  function install(hub: ModelHub, changed: boolean) {
    models.install(hub);
    if (changed) {
      cfg.reload();
      qwen.reload();
      input.reload();
      notifyModels();
    }
  }
  return { cfg, models, qwen, input, show, open, refresh, install };
}
export type Services = ReturnType<typeof useServices>;

type Report = (message: string) => void;

function VoiceRow({
  hub,
  report,
  select,
}: {
  hub?: ModelHub;
  report: Report;
  select: (task: Purpose) => void;
}) {
  const [speed, change] = useState(readSpeed);
  const [opened, open] = useState(false);
  useEffect(() => {
    const synchronize = () => change(readSpeed());
    window.addEventListener("storage", synchronize);
    return () => window.removeEventListener("storage", synchronize);
  }, []);
  const voice = hub && titleFor(hub, taskFor(hub, "voice_input"));
  const audio = hub && titleFor(hub, taskFor(hub, "voice_output"));
  return (
    <Row
      icon="voice"
      title="语音输入与朗读"
      onClick={() => open(true)}
      detail={
        hub ? (
          <span className={v.voiceSummary}>
            <span title={voice}>输入&#x3000;{voice}</span>
            <span title={audio}>朗读&#x3000;{audio}</span>
          </span>
        ) : (
          "可分别选择转写与朗读模型。"
        )
      }
    >
      <Pop
        label="语音输入与朗读"
        expanded={opened}
        onExpanded={open}
        value={"朗读速度　" + speed + "×"}
        wide
      >
        {(close) => (
          <div className={s.stack}>
            <h3>朗读速度</h3>
            <div className={v.rates}>
              {speeds.map((rate) => (
                <button
                  key={rate}
                  className={s.btn}
                  type="button"
                  aria-pressed={rate === speed}
                  onClick={() => {
                    if (saveSpeed(rate)) {
                      change(rate);
                      report("已将这台设备的朗读速度设为 " + rate + "×");
                    } else report("浏览器未能保存朗读速度，请重新选择。");
                  }}
                >
                  {rate}×
                </button>
              ))}
            </div>
            <small className={s.muted}>
              下次朗读时生效。不会更换语音模型。
            </small>
            <div className={s.footer}>
              <button
                type="button"
                className={s.link}
                onClick={() => {
                  close();
                  select("voice_input");
                }}
              >
                语音输入
              </button>
              <button
                type="button"
                className={s.link}
                onClick={() => {
                  close();
                  select("voice_output");
                }}
              >
                语音朗读
              </button>
              <button type="button" className={s.btn} onClick={close}>
                完成
              </button>
            </div>
          </div>
        )}
      </Pop>
    </Row>
  );
}

export function ServiceGroup({
  services,
  report,
  more,
}: {
  services: Services;
  report: Report;
  more: () => void;
}) {
  const { models, show, open } = services;
  const [first, jump] = useState<Purpose>();
  const hub = models.data;
  const count = hub?.services.filter((s) => s.enabled).length;
  const question = hub && titleFor(hub, taskFor(hub, "chat"));
  const fallback = hub?.tasks.some((t) => t.fallback);
  function dismiss(message?: string) {
    open(undefined);
    jump(undefined);
    if (message) report(message);
  }
  return (
    <Group
      id="models"
      title="模型与服务"
      tools={
        <button type="button" className={s.link} onClick={more}>
          账号与任务
        </button>
      }
    >
      <Row
        icon="link"
        title="API 配置"
        detail={
          models.error
            ? "未能读取服务，请点配置重试。"
            : "填写接口地址和 API Key，可添加多个 OpenAI 兼容接口。"
        }
        onClick={() => open("api")}
      >
        <span className={s.secondary}>
          {count === undefined
            ? ""
            : count
              ? "已启用 " + count + " 个接口"
              : "未启用"}
        </span>
        <button
          type="button"
          className={s.btn}
          aria-label="打开 API 配置"
          aria-haspopup="dialog"
          onClick={() => open("api")}
        >
          配置…
        </button>
      </Row>
      <Row
        icon="spark"
        title="模型配置"
        onClick={() => open("model")}
        detail={
          models.error ? (
            "未能读取偏好，请点选择重试。"
          ) : question ? (
            <span className={v.brief} title={question}>
              对话问答&#x3000;{question}
            </span>
          ) : (
            "正在读取偏好…"
          )
        }
      >
        <span className={s.secondary}>
          {fallback ? "偏好已调整" : "按用途选择"}
        </span>
        <button
          type="button"
          className={s.btn}
          aria-label="打开模型配置"
          aria-haspopup="dialog"
          onClick={() => open("model")}
        >
          选择…
        </button>
      </Row>
      <VoiceRow
        hub={hub}
        report={report}
        select={(task) => {
          jump(task);
          open("model");
        }}
      />
      {show &&
        (hub ? (
          <ConfigureModels
            hub={hub}
            mode={show}
            legacyVoice={!!services.qwen.data?.has_key}
            initialTask={first}
            navigate={open}
            install={services.install}
            close={dismiss}
            reload={models.reload}
          />
        ) : (
          <Modal
            title={show === "model" ? "模型配置" : "API 配置"}
            variant={v.modal + " " + (show === "model" ? v.models : v.api)}
            onClose={() => dismiss()}
          >
            <Pending error={models.error} retry={models.reload} />
          </Modal>
        ))}
    </Group>
  );
}

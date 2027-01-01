"use client";

import { useState, useEffect } from "react";
import { read, settings } from "@/lib/operations";
import { readSummary } from "@/lib/settings-models";
import { shortModel } from "@/lib/settings-connection";
import { readQwen } from "@/lib/qwen-voice";
import { inputChange, readInput } from "@/lib/voice-input";
import { speeds, readSpeed, saveSpeed } from "@/lib/readout-speed";
import { useRead } from "../use-work";
import { Group, Pending, Pop, Row } from "./controls";
import { ApiDialog } from "./api-dialog";
import { ConfigureModels } from "./input-model";
import s from "./settings.module.css";
import v from "./services.module.css";

export type ConfigDialog = "api" | "model" | "qwen";
export function useServices() {
  const cfg = useRead("settings:api", (s) => read("settings", settings, s));
  const models = useRead("settings:models:summary", readSummary);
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
  return { cfg, models, qwen, input, show, open, refresh };
}
export type Services = ReturnType<typeof useServices>;

function VoiceRow({
  services,
  report,
}: {
  services: Services;
  report: (value: string) => void;
}) {
  const [speed, change] = useState(readSpeed);
  const [opened, open] = useState(false);
  const { qwen } = services;
  useEffect(() => {
    const synchronize = () => change(readSpeed());
    window.addEventListener("storage", synchronize);
    return () => window.removeEventListener("storage", synchronize);
  }, []);
  return (
    <Row
      icon="voice"
      title="语音输入与朗读"
      onClick={() => open(true)}
      detail="转写方式在「模型配置」中选择。"
    >
      <Pop
        label="语音输入与朗读"
        expanded={opened}
        onExpanded={open}
        value={
          (qwen.data?.enabled && qwen.data.metered
            ? "本机与千问"
            : "本机语音") +
          " · " +
          speed +
          "×"
        }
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
            <p className={s.muted}>
              下次朗读时生效。千问朗读只发送你确认的文字。
            </p>
            {qwen.error ? (
              <Pending error={qwen.error} retry={qwen.reload} />
            ) : null}
            <div className={s.footer}>
              <button
                type="button"
                className={s.link}
                onClick={() => {
                  close();
                  services.open("qwen");
                }}
              >
                千问语音配置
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
  report: (value: string) => void;
  more: () => void;
}) {
  const { cfg, models, qwen, input, show, open } = services;
  const c = cfg.data,
    q = qwen.data,
    p = input.data;
  const saved = models.data?.items;
  const text = saved?.find((item) => item.task === "text");
  const review =
    saved?.some((i) => i.review) || (p && p.preferred !== p.effective);
  const deferred = saved?.some((i) => i.deferred);
  const local =
    saved?.every((i) => i.selected === "local") && p?.effective === "local";
  const unset =
    saved?.every((i) => i.selected === "off") && p?.preferred === "local";
  const voiceName =
    p?.effective === "api"
      ? shortModel(p.model)
      : p?.effective === "qwen"
        ? "千问语音"
        : "本机转写";
  const label =
    text?.selected === "api" && c?.enabled
      ? shortModel(c.model)
      : (text?.label ?? "无偏好");
  const apiState =
    c?.enabled || q?.enabled
      ? "已启用"
      : c?.has_key || q?.has_key
        ? "已停用"
        : c && q
          ? "未配置"
          : "";
  const apiSummary =
    c?.enabled && q?.enabled
      ? "兼容 API 与千问语音已分别启用。"
      : c?.base_url
        ? [
            URL.canParse(c.base_url)
              ? new URL(c.base_url).hostname
              : "已保存地址",
            c.model,
            q?.has_key ? (q.enabled ? "千问已启用" : "千问已停用") : "",
          ]
            .filter(Boolean)
            .join(" · ")
        : q?.has_key
          ? q.enabled
            ? "千问语音已启用。"
            : "千问语音已停用。"
          : "管理兼容接口的地址、模型名称和密钥。";
  function done(message: string) {
    open(undefined);
    services.refresh();
    report(message);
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
          cfg.error || qwen.error ? (
            "未能核对全部配置，点击配置重试。"
          ) : !c || !q ? (
            "正在读取配置…"
          ) : (
            <span className={v.brief} title={apiSummary}>
              {apiSummary}
            </span>
          )
        }
        onClick={() => open("api")}
      >
        <span className={s.secondary}>{apiState}</span>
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
          models.error || input.error ? (
            "未能核对全部偏好，点击选择重试。"
          ) : !saved || !p ? (
            "正在读取偏好…"
          ) : review ? (
            "原配置发生变化，请重新核对模型选择。"
          ) : local ? (
            "文本、图片、检索和证据排序均使用本机。"
          ) : unset ? (
            "按任务设置文本、图像、检索、证据重排和语音。"
          ) : (
            <span className={v.brief} title={label + " · " + voiceName}>
              文本 · {label}
              {"\u3000"}语音 · {voiceName}
            </span>
          )
        }
      >
        <span className={s.secondary}>
          {!saved || !p
            ? ""
            : review
              ? "待核对"
              : deferred
                ? "待检测"
                : unset
                  ? "无偏好"
                  : local
                    ? "本机处理"
                    : "已保存"}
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
      <VoiceRow services={services} report={report} />
      {(show === "api" || show === "qwen") && (
        <ApiDialog
          initial={show}
          close={() => open(undefined)}
          done={(receipt) => done(receipt.message)}
        />
      )}
      {show === "model" && (
        <ConfigureModels
          close={() => open(undefined)}
          saved={done}
          refresh={services.refresh}
        />
      )}
    </Group>
  );
}

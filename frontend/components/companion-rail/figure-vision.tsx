import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import { ImageIcon } from "@phosphor-icons/react/dist/csr/Image";
import { CheckIcon } from "@phosphor-icons/react/dist/csr/Check";
import { DeskLink } from "../desk-navigation";
import { route } from "@/lib/reading-navigation";
import { ReadError } from "@/lib/client";
import {
  confirmPublic,
  previewPublic,
  visionTarget,
  type VisionOffer,
  type VisionTarget,
} from "@/lib/reading-vision";
import s from "./figure-vision.module.css";

export function FigureVision() {
  const active = useRef<AbortController | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [target, setTarget] = useState<VisionTarget | null>();
  const [offer, setOffer] = useState<VisionOffer>();
  const [shown, setShown] = useState<string>();
  const [result, setResult] = useState("");
  const [warning, warn] = useState("");
  const [phase, setPhase] = useState<
    "loading" | "reading" | "sending" | "idle"
  >("loading");
  useEffect(() => {
    const task = new AbortController();
    active.current = task;
    void visionTarget(task.signal)
      .then(
        (value) => {
          if (!task.signal.aborted) setTarget(value);
        },
        () => {
          if (!task.signal.aborted)
            warn("无法核对图像阅读设置，请在本机正式版重新打开。");
        },
      )
      .finally(() => {
        if (!task.signal.aborted) {
          active.current = null;
          setPhase("idle");
        }
      });
    return () => active.current?.abort();
  }, []);

  async function load(file: File) {
    if (!target || active.current) return;
    const task = new AbortController();
    active.current = task;
    setOffer(undefined);
    setShown(undefined);
    setResult("");
    warn("");
    setPhase("reading");
    try {
      const plan = await previewPublic(target, file, task.signal);
      if (!task.signal.aborted) setOffer(plan);
    } catch (e) {
      if (!task.signal.aborted)
        warn(
          e instanceof ReadError && e.status === 409
            ? "模型或授权已变化，请关闭并重新打开。"
            : "无法预览。请使用不超过 2 MiB、400 万像素的静态 PNG。",
        );
    } finally {
      if (!task.signal.aborted) {
        active.current = null;
        setPhase("idle");
      }
    }
  }
  async function send() {
    if (!target || !offer || shown !== offer.ticket || active.current || result)
      return;
    const task = new AbortController();
    active.current = task;
    setPhase("sending");
    try {
      const text = await confirmPublic(target, offer, task.signal);
      if (!task.signal.aborted) setResult(text);
    } catch (e) {
      if (!task.signal.aborted) {
        setOffer(undefined);
        warn(
          e instanceof ReadError && [401, 403, 409].includes(e.status)
            ? "会话、模型或预览已变化，未自动重发。请重新核对。"
            : "读图结果无法核对，可能已计费。未自动重发。",
        );
      }
    } finally {
      if (!task.signal.aborted) {
        active.current = null;
        setPhase("idle");
      }
    }
  }
  if (!target)
    return (
      <>
        <p role="status">
          {warning ||
            (phase === "loading"
              ? "正在核对图像阅读设置…"
              : "当前使用本机图像阅读。要解读公开图片，请先验证并选用图像模型，允许按量调用。")}
        </p>
        {phase !== "loading" && (
          <DeskLink href={route("models")}>模型与服务</DeskLink>
        )}
      </>
    );
  return (
    <>
      <p className={s.target}>
        <strong>
          {target.name} · {target.model}
        </strong>
        <span>{target.base_url}</span>
      </p>
      {offer && (
        <Image
          src={"data:image/png;base64," + offer.content}
          unoptimized
          key={offer.ticket}
          alt="本次提交的完整图片"
          loading="eager"
          onLoad={({ currentTarget }) => {
            if (
              currentTarget.naturalWidth === offer.width &&
              currentTarget.naturalHeight === offer.height
            )
              setShown(offer.ticket);
            else warn("无法核验图片尺寸，请重新选择。");
          }}
          onError={() => warn("图片未能显示，已停止发送。请重新选择。")}
          className={s.preview}
          width={offer.width}
          height={offer.height}
        />
      )}
      {warning && <p role="alert">{warning}</p>}
      {result ? (
        <p className={s.answer} role="status">
          <strong>模型解读，请对照图片核实</strong>
          {result}
        </p>
      ) : phase !== "idle" ? (
        <p role="status">
          {phase === "sending"
            ? "已提交读图请求，关闭不会撤回。"
            : "正在本机预览…"}
        </p>
      ) : offer ? (
        <>
          <p>
            仅将这张 {offer.width} × {offer.height}{" "}
            的图发给上述服务，按量计费。请确认图片公开且不含隐私。
          </p>
          <button
            type="button"
            disabled={shown !== offer.ticket}
            onClick={() => void send()}
          >
            <CheckIcon aria-hidden size={18} />
            <span>确认公开并按量发送一次</span>
          </button>
        </>
      ) : (
        <p>
          仅选公开的静态 PNG，最多 2 MiB、400
          万像素。先在本机预览，不发送对话、附件或关联原图。
        </p>
      )}
      <input
        hidden
        ref={picker}
        type="file"
        accept="image/png"
        aria-label="选择一张公开的 PNG"
        onChange={(e) => {
          const file = e.currentTarget.files?.[0];
          e.currentTarget.value = "";
          if (file) void load(file);
        }}
      />
      {phase === "idle" && (
        <button type="button" onClick={() => picker.current?.click()}>
          <ImageIcon size={18} aria-hidden />
          <span>{offer ? "另选一张" : "选择公开图片"}</span>
        </button>
      )}
    </>
  );
}

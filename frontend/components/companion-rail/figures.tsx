"use client";

import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import {
  readPicture,
  readLettering,
  type Picture,
} from "@/lib/reading-figures";
import type { Dialogue } from "./contracts";
import s from "./rail.module.css";

type Pin = Dialogue["pin"];
type Reading = Awaited<ReturnType<typeof readLettering>>;

export function AttachedFigure({
  pin,
  card,
  number,
}: {
  pin: Pin;
  card: Pin["figures"][number];
  number: number;
}) {
  const active = useRef<AbortController | null>(null);
  const [busy, pending] = useState(false);
  const [image, show] = useState<Picture>();
  const [reading, answer] = useState<Reading>();
  const [failed, report] = useState(false);

  useEffect(() => () => active.current?.abort(), []);
  function clear() {
    active.current?.abort();
    active.current = null;
    pending(false);
    show(undefined);
    answer(undefined);
    report(false);
  }

  async function read() {
    if (active.current) return;
    const request = new AbortController();
    active.current = request;
    pending(true);
    report(false);
    try {
      if (!image) {
        const result = await readPicture(pin, card, request.signal);
        if (!request.signal.aborted) show(result);
      } else {
        const result = await readLettering(pin, card, image, request.signal);
        if (!request.signal.aborted) answer(result);
      }
    } catch {
      if (!request.signal.aborted) {
        show(undefined);
        answer(undefined);
        report(true);
      }
    } finally {
      if (active.current === request) {
        active.current = null;
        pending(false);
      }
    }
  }
  const title = "关联原图 " + number;
  return (
    <div className={s.figure}>
      {image && (
        <>
          <Image
            src={"data:image/png;base64," + image.content}
            alt={image.caption || title}
            unoptimized
            width={image.width}
            height={image.height}
          />
          {image.caption && <small>{image.caption}</small>}
          {!reading && (
            <small>
              仅在这台电脑上处理，按图像阅读偏好执行。选择原图回查时不会识字。
            </small>
          )}
        </>
      )}
      {failed && <p role="alert">无法核对原图或当前版本，请重新读取。</p>}
      {reading && (
        <div role="status">
          <small>{reading.message}</small>
          {reading.text && <p>{reading.text}</p>}
        </div>
      )}
      <div>
        {!reading && (
          <button
            type="button"
            className={s.chip}
            disabled={busy}
            onClick={() => void read()}
          >
            {busy ? "正在核对…" : image ? "本机识字" : "查看" + title}
          </button>
        )}
        {(image || busy) && (
          <button type="button" className={s.link} onClick={clear}>
            {busy ? "取消" : "收起原图"}
          </button>
        )}
      </div>
    </div>
  );
}

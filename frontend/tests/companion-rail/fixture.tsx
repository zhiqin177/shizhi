import { createRoot } from "react-dom/client";
import { useState } from "react";
import {
  CompanionRail,
  exactRange,
  type CompanionPin,
  type CompanionLocation,
} from "@/components/companion-rail";
import "@/app/base.css";
import "./fixture.css";

type Sample = {
  pin: CompanionPin;
  body: string;
  title: string;
  entryId: string;
  editionId: string;
  version: number;
};

function Fixture({ samples }: { samples: Sample[] }) {
  const [index, choose] = useState(-1);
  const [range, setRange] = useState<{ start: number; end: number } | null>(
    null,
  );
  const item = samples[index];
  const body = item?.body;
  function locate(location: CompanionLocation, signal: AbortSignal) {
    const i = samples.findIndex(
      (s) =>
        s.entryId === location.entryId &&
        s.editionId === location.editionId &&
        s.version === location.version,
    );
    if (i < 0 || signal.aborted) return false;
    const found = exactRange(samples[i].body, location);
    if (!found) return false;
    choose(i);
    setRange(found);
    return true;
  }
  return (
    <>
      <main>
        <nav aria-label="隔离页面切换">
          {["今日", ...samples.map((s) => s.title)].map((title, n) => (
            <button
              key={title}
              type="button"
              aria-current={index === n - 1}
              onClick={() => {
                choose(n - 1);
                setRange(null);
              }}
            >
              {title}
            </button>
          ))}
        </nav>
        <small>拾知 · 隔离验证 · 全部为虚构资料</small>
        <h1>{item?.title ?? "今日阅读"}</h1>
        {body ? (
          <p>
            {range ? (
              <>
                {body.slice(0, range.start)}
                <mark>{body.slice(range.start, range.end)}</mark>
                {body.slice(range.end)}
              </>
            ) : (
              body
            )}
          </p>
        ) : (
          <p>
            打开上方资料，可以围绕选段提问。右侧语音示例不会录音，也不会调用模型。
          </p>
        )}
      </main>
      <CompanionRail
        page={item ? "reading" : "today"}
        sessionKey="fixture"
        pin={item?.pin}
        onLocate={locate}
        allowLibraryLookup
      />
    </>
  );
}

void fetch("/fixture.json")
  .then((r) => r.json())
  .then((samples) => {
    createRoot(document.querySelector("#fixture")!).render(
      <Fixture samples={samples} />,
    );
  });

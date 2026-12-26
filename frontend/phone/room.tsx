import { useRef, useState } from "react";
import { Modal } from "@/components/dialog";
import { ArrowsClockwise, MoonStars, Sun } from "@/components/icons";
import { Stream, defaults, type ReturnPoint } from "./feed";
import { ProjectList } from "./projects";
import { ReaderNav } from "./navigation";
import type { Reader, Snapshot } from "./session";

export function Room({ reader, state }: { reader: Reader; state: Snapshot }) {
  const [filters, change] = useState(defaults);
  const [settings, setSettings] = useState(false);
  const [dark, night] = useState(false);
  const [large, enlarge] = useState(false);
  const positionRef = useRef<ReturnPoint>({ offset: 0 });
  const {
    feed,
    projects,
    page: { view },
  } = state;
  const fromList = useRef(false);
  function backToList() {
    if (
      (view === "feed" && location.hash === "#article") ||
      (view === "projects" && fromList.current)
    ) {
      fromList.current = false;
      history.back();
      return true;
    }
    return false;
  }
  return (
    <div
      className={
        "pocket phone-reader reading-room" +
        (dark ? " room-dark" : "") +
        (large ? " room-large" : "")
      }
    >
      {feed ? (
        <Stream
          pages={feed}
          reader={reader}
          filters={filters}
          change={change}
          positionRef={positionRef}
          loading={!!state.loadingMore}
          settings={() => setSettings(true)}
        />
      ) : projects ? (
        <>
          <ProjectList data={projects} backToList={backToList} />
          <div className="stream-tools">
            <button
              className="text-link"
              type="button"
              onClick={reader.refresh}
            >
              <ArrowsClockwise aria-hidden />
              刷新项目进度
            </button>
          </div>
        </>
      ) : (
        <p role="status" className="stream-empty">
          正在读取…
        </p>
      )}
      <ReaderNav
        view={view}
        settings={() => setSettings(true)}
        backToList={backToList}
        rememberList={() => {
          fromList.current = location.hash !== "#article";
        }}
      />
      {settings && (
        <Modal title="阅读设置" onClose={() => setSettings(false)}>
          <div className="room-options">
            <button
              type="button"
              aria-pressed={large}
              onClick={() => enlarge(!large)}
            >
              <strong aria-hidden>大</strong>放大文字
            </button>
            <button
              type="button"
              aria-pressed={dark}
              onClick={() => night(!dark)}
            >
              {dark ? <Sun size={21} /> : <MoonStars size={21} />}夜间模式
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

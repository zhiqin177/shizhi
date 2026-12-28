import type { ArticleCompanion } from "./article-companion";
import { useRef, useState, useSyncExternalStore } from "react";
import { iso } from "@/lib/calendar";
import { Stream, defaults, type ReturnPoint } from "./feed";
import { ProgressContent } from "./progress/ProjectProgress";
import { DisplaySettings, paperDefaults, type Paper } from "./room-settings";
import type { Slot } from "./projection";
import type { Reader, Snapshot } from "./session";

const shanghaiYear = () => iso(Date.now()).slice(0, 4);

export function Room({
  reader,
  state,
  companion,
}: {
  reader: Reader;
  state: Snapshot;
  companion?: ArticleCompanion;
}) {
  const [filters, change] = useState(defaults);
  const [settings, open] = useState<Slot | true | null>(null);
  // A reader may remain open across midnight. Refresh the year on the
  // existing session ticks, with no extra network request or date inference.
  const year = useSyncExternalStore(reader.subscribe, shanghaiYear);
  const [paper, setPaper] = useState<Paper>(paperDefaults);
  const daylight = useRef<Exclude<Paper["paper"], "dark">>("white");
  function changePaper(next: Paper) {
    if (next.paper !== "dark") daylight.current = next.paper;
    setPaper(next);
  }
  const positionRef = useRef<ReturnPoint>({ offset: 0 });
  const fromList = useRef(false);
  const {
    feed,
    projects,
    page: { view },
  } = state;
  const canPreview =
    view === "feed" &&
    feed &&
    settings &&
    (settings === true || feed.some((p) => p.items.includes(settings)));
  if (settings && !canPreview) open(null);
  function back() {
    if (fromList.current) {
      fromList.current = false;
      history.back();
    } else {
      location.replace(state.supportsFeed ? "#feed" : "#home");
    }
  }

  return (
    <div
      className="pocket phone-reader reading-room"
      data-paper={paper.paper}
      data-size={paper.size}
      data-font={paper.font}
      data-leading={paper.leading}
      data-view={view}
    >
      {view === "projects" ? (
        <ProgressContent
          back={back}
          reload={reader.refresh}
          state={
            projects
              ? { phase: "ready", page: projects, year }
              : { phase: "loading" }
          }
        />
      ) : feed ? (
        <Stream
          pages={feed}
          companion={state.supportsNews ? companion : undefined}
          reader={reader}
          filters={filters}
          change={change}
          positionRef={positionRef}
          loading={!!state.loadingMore}
          settings={(item) => open(item ?? true)}
          dark={paper.paper === "dark"}
          toggleNight={() =>
            changePaper({
              ...paper,
              paper: paper.paper === "dark" ? daylight.current : "dark",
            })
          }
          projects={
            state.supportsProjects
              ? () => {
                  fromList.current = true;
                  location.hash = "projects";
                }
              : undefined
          }
        />
      ) : (
        <p role="status" className="stream-empty">
          正在读取…
        </p>
      )}
      {settings && canPreview && (
        <DisplaySettings
          paper={paper}
          change={changePaper}
          close={() => open(null)}
          sample={
            settings === true
              ? undefined
              : settings.original?.text || settings.story.excerpt
          }
        />
      )}
    </div>
  );
}

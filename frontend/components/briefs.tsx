"use client";
import { DeskLink, useDeskQuery } from "./desk-navigation";
import Link from "next/link";
import { journal } from "@/lib/journal";
import { forIssue } from "@/lib/editions";
import { deskLink, readLocation } from "@/lib/reading-links";
import { dateLabel, iso } from "@/lib/calendar";
import { Workspace, ReadState, Heading } from "./work";
import { useRead } from "./use-work";
import { DesktopReceipt, EditionBody, Shelf, IssueTabs } from "./edition";
import { BriefReceipt } from "./brief-receipt";
import { ClockCounterClockwise, DeviceMobile, ArrowUpRight } from "./icons";

type LocationProps = { cutoff?: string; archive?: boolean };
function Journal({ cutoff, archive = false }: LocationProps) {
  // Mounted after the workspace session has been checked.
  const search = useDeskQuery();
  const q = readLocation(search, cutoff, archive);
  const latest =
    !archive && !cutoff && !search.has("live") && !q?.news_offset && !q?.offset;
  const { data, error, reload } = useRead(
    JSON.stringify({ q, latest }),
    async (s) => {
      if (!q) return null;
      const current = await journal.read(q, s);
      return latest && current.latest
        ? journal.read(forIssue(current.latest.cutoff), s)
        : current;
    },
  );
  if (!q)
    return (
      <div className="work-note caution" role="alert">
        期次或页码无效。
        <Link prefetch={false} className="text-link" href="/briefs/history">
          回到书架
        </Link>
      </div>
    );
  if (!data) return <ReadState error={error} reload={reload} back="briefs" />;
  if (archive)
    return (
      <>
        <Heading
          title="往期简报"
          subtitle="每期保留出刊时的项目状态和可用出处。"
        >
          <a className="outline-action" href={deskLink({})}>
            实时收录
          </a>
        </Heading>
        <Shelf data={data} older={!!q.before} link={deskLink} />
      </>
    );
  return (
    <>
      <div className="edition-heading">
        <h1>每日简报</h1>
        <IssueTabs
          data={data}
          link={deskLink}
          navigate={(href, current, children) => (
            <DeskLink href={href} current={current}>
              {children}
            </DeskLink>
          )}
        />
        <div>
          <a className="outline-action" href={deskLink({}, true)}>
            <ClockCounterClockwise size={18} aria-hidden />
            往期简报
          </a>
        </div>
      </div>
      {!data.latest && (
        <p className="edition-flag">
          还没有出刊。先看看已确认的安排和实时收录。
        </p>
      )}
      <DesktopReceipt.Provider
        value={(note) => (
          <BriefReceipt key={JSON.stringify(note)} note={note} />
        )}
      >
        <EditionBody
          data={data}
          link={deskLink}
          extra={
            <div className="edition-desk-foot">
              <span>{dateLabel(iso(data.issue?.cutoff ?? data.as_of))}</span>
              <Link prefetch={false} href="/devices" className="text-link">
                <DeviceMobile aria-hidden size={18} />
                在手机上读 <ArrowUpRight aria-hidden />
              </Link>
            </div>
          }
        />
      </DesktopReceipt.Provider>
    </>
  );
}
export function BriefsPage(props: LocationProps) {
  return (
    <Workspace section="briefs" child={props.archive ? "往期" : undefined}>
      <Journal {...props} />
    </Workspace>
  );
}

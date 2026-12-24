import { useRef } from "react";
import { matchText } from "@/lib/interaction";

export function Matched({
  value,
  term,
  brief = false,
}: {
  value: string;
  term: string;
  brief?: boolean;
}) {
  const hit = matchText(value, term, brief ? 35 : undefined);
  if (!hit) return brief ? null : value;
  return (
    <>
      {hit.start}
      <mark>{hit.hit}</mark>
      {hit.end}
    </>
  );
}

export function Original({ value, term }: { value: string; term: string }) {
  const anchor = useRef<HTMLElement>(null);
  const match = matchText(value, term);
  if (!match) return <div className="original">{value}</div>;
  return (
    <>
      {match.start.length > 210 && (
        <button
          className="text-link locate-hit"
          type="button"
          onClick={() => {
            anchor.current?.focus({ preventScroll: true });
            anchor.current?.scrollIntoView({ block: "center" });
          }}
        >
          定位正文中的「{match.hit}」
        </button>
      )}
      <div className="original">
        {match.start}
        <mark ref={anchor} tabIndex={-1}>
          {match.hit}
        </mark>
        {match.end}
      </div>
    </>
  );
}

import { Landscape } from "./landscape";
import { ArrowUpRight } from "./icons";

export function Logo() {
  return (
    <span className="logo">
      <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24">
        <path fill="#5d9f8a" d="M6 2h14v18l-2-1.4V4H6Z" />
        <path fill="#15554f" d="M3 5h13v17l-6.5-4L3 22Z" />
      </svg>
      <span>拾知</span>
    </span>
  );
}

export function IssueArt({
  noon,
  full = false,
  onSection,
}: {
  onSection?: (index: number) => void;
  noon: boolean;
  full?: boolean;
}) {
  const title = noon ? "拾知午报" : "拾知晚报";

  return (
    <span
      className={["book", noon ? "noon" : "night", full ? "art" : "cover"].join(
        " ",
      )}
      aria-hidden={(full && !onSection) || undefined}
    >
      <Landscape noon={noon} />
      {full && (
        <span className="book-name">
          {title}
          <i />
        </span>
      )}
      <span className="issue-time">
        <span>{noon ? "12:00" : "18:00"}</span>
      </span>
      {full ? (
        <span className="book-rows">
          {[noon ? "下午的安排" : "接下来的安排", "研究进展", "值得一读"].map(
            (label, i) => (
              <span key={label}>
                <small aria-hidden>0{i + 1}</small>
                <span aria-hidden>{label}</span>
                <i />
                {onSection ? (
                  <button
                    type="button"
                    aria-label={"转到" + label}
                    onClick={() => onSection(i)}
                  >
                    <ArrowUpRight aria-hidden />
                  </button>
                ) : (
                  <ArrowUpRight aria-hidden />
                )}
              </span>
            ),
          )}
        </span>
      ) : (
        <span className="cover-label">
          <span>{title}</span>
          <span className="cover-arrow">
            <ArrowUpRight aria-hidden />
          </span>
        </span>
      )}
    </span>
  );
}

export function BookPair() {
  return (
    <div className="book-scene" aria-hidden>
      <div className="book-pair">
        <IssueArt full noon={false} />
        <IssueArt full noon />
      </div>
    </div>
  );
}

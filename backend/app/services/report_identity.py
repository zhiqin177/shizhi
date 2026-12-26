"""Compare extracted report text, including pre-2-7 entries and their copies."""

from pathlib import Path

from sqlalchemy import select

from app.models.library import Edition, Entry
from app.services.research import digest, normalized
from app.tools.documents import ReadIssue


def report_digest(body):
    # A separate domain also distinguishes new removal marks from old folded ones.
    return digest("report-v2", body)


def _legacy_digest(body):
    return digest("report", normalized(body))


def _flat_removal(body):
    return digest("report-v1-table-removal", body)


def removal_marks(origins, originals):
    # A v1 edition has no format field. Only a known table-capable file
    # origin warrants the additional, case-sensitive deletion mark.
    structured = any(
        o.kind in ("manual", "reports")
        and Path(o.locator).suffix.lower() in {".csv", ".html", ".htm", ".docx"}
        for o in origins
    )
    for body, stored in originals:
        exact = report_digest(body)
        yield exact
        if structured and stored != exact and stored == _legacy_digest(body):
            yield _flat_removal(body)


class ReportIdentity:
    def __init__(self, body):
        legacy_text = getattr(body, "legacy_text", None)
        self.body = str(body)
        self.exact = report_digest(self.body)
        self.legacy = _legacy_digest(self.body)
        self.removal_keys = {self.exact, self.legacy}
        self.flat_removal = None
        # Older extractors flattened distinct tables into the same text.
        # Check deletions made both before and after the upgrade.
        if isinstance(legacy_text, str) and legacy_text != self.body:
            self.removal_keys.add(_legacy_digest(legacy_text))
            self.flat_removal = _flat_removal(legacy_text)

    def has_live_version(self, db, owner):
        # A different, still-present table with a known layout must remain
        # replayable even if it shares the deleted v1 rendering.
        current = select(Entry.id).where(
            Entry.owner_id == owner,
            Entry.category != "question",
            Entry.digest == self.exact,
            Entry.body == self.body,
        )
        return db.scalar(select(current.exists()))

    def matches(self, db, origin, entry=None):
        if origin.digest == self.exact:
            return True
        if origin.digest != self.legacy:
            return False
        if entry is not None and origin.digest == entry.digest:
            return entry.body == self.body
        # A copy can refer to a previous edition. Manual edits use the source
        # digest too, but their content cannot prove what the source contained.
        edition = select(Edition.id).where(
            Edition.owner_id == origin.owner_id,
            Edition.entry_id == origin.entry_id,
            Edition.digest == self.legacy,
            Edition.reason != "manual",
            Edition.body == self.body,
        )
        return db.scalar(select(edition.exists()))

    def find_entry(self, db, owner):
        # Both keys use the existing owner/digest index. Compare the stored
        # source text, never the owner's display override.
        matches = db.scalars(
            select(Entry)
            .where(
                Entry.owner_id == owner,
                Entry.category != "question",
                Entry.digest.in_((self.exact, self.legacy)),
                Entry.body == self.body,
            )
            .limit(2)
        ).all()
        if len(matches) > 1:
            raise ReadIssue("ambiguous_report")
        return matches[0] if matches else None

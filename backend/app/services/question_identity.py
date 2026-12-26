"""Resolve question keys within one owner's source and thread."""

from sqlalchemy import func, select

from app.models.library import Edition, Origin, ProjectLink
from app.services.research import digest


class QuestionIdentity:
    def __init__(self, source, record):
        def key(domain, turn):
            return digest(domain, source.identity, record.thread, turn)

        self.record = record
        self.flat = key("question", record.turn)
        self.key = self.flat
        self.aliases = ()
        self.candidates = ()
        if record.explicit_request is None:
            # Anonymous turns already have a stable identity. Only the
            # parser's proven legacy positions can be treated as aliases.
            self.aliases = tuple(
                key(domain, turn)
                for turn in record.legacy_turns
                for domain in ("question", "question-message-v2")
            )
        else:
            domain = "question-request-v2" if record.explicit_request else "question-message-v2"
            self.key = key(domain, record.turn)
            self.candidates = (self.flat,) + tuple(
                key("question", ref) for ref in record.ambiguous_refs if ref != record.turn
            )

    def resolve(self, db, owner, source_id, removed):
        """Return (origin, uncertain). A possible old alias is never proof."""
        matches = {
            origin.fingerprint: origin
            for origin in db.scalars(
                select(Origin).where(
                    Origin.owner_id == owner,
                    Origin.fingerprint.in_((self.key, *self.candidates)),
                )
            )
        }
        if current := matches.get(self.key):
            if current.source_id != source_id:
                return None, True
            return current, False
        if removed or matches.keys() - {self.flat}:
            return None, True
        old = matches.get(self.flat)
        if old is None:
            return None, False
        if old.source_id != source_id:
            return None, True
        # A flat key can own a sequence of source revisions. It cannot tell
        # us which typed key to assign, even after an identical replay.
        return old, False

    def prompt_conflict(self, origin, row, previous_with_incoming_prompt):
        """A reused turn alone cannot attach another prompt to a personal decision."""
        record = self.record
        if record.explicit_request is None or origin.fingerprint != self.key:
            return False
        if not record.answer_at and not record.body:
            # Alternating an unresolved group and one unanswered member
            # is not a sequence of revisions, even if their titles match.
            if record.missing == "ambiguous" or row.missing == "ambiguous":
                return True
        if origin.digest == previous_with_incoming_prompt:
            return False
        if record.explicit_request and record.body and not record.missing:
            if row.missing == "ambiguous" and not origin.observed_at:
                # A pending request's displayed question is only a representative.
                # Its first attributable answer resolves the request itself.
                return False
            if (
                record.long_prompt_digest
                and row.title == record.title
                and row.body
                and record.answer_at == origin.observed_at > 0
            ):
                # Keep the existing explicit long-prompt tie as a pending edition.
                return False
        # published_at may be a fallback from file metadata. Only two
        # independently dated answers can order different prompts here.
        return not (record.body and 0 < origin.observed_at < record.answer_at)

    def replays_older_edition(self, db, owner, origin, content_hash):
        """A strictly older, already imported version can be ignored without a new gap."""
        record = self.record
        if not record.body or not 0 < record.answer_at < origin.observed_at:
            return False
        return (
            db.scalar(
                select(Edition.id)
                .where(
                    Edition.owner_id == owner,
                    Edition.entry_id == origin.entry_id,
                    Edition.reason.in_(("import", "answer", "update")),
                    Edition.digest == content_hash,
                    Edition.title == record.title,
                    Edition.body == record.body,
                )
                .limit(1)
            )
            is not None
        )

    def flat_action(self, db, owner, kind, origin, row, content_hash):
        """Return a read-only outcome, or None to keep the old source timeline."""
        record = self.record
        if (
            origin.kind != kind
            or row.category != "question"
            or row.title != record.title
            or not record.question_at
            or row.published_at != record.question_at
            or row.missing not in ("", "no_answer")
            or record.missing not in ("", "no_answer")
            or row.digest != origin.digest
            or (row.body and not origin.observed_at)
            or (record.body and not record.answer_at)
        ):
            return "ignored"

        # The Grok parser never paired a message-only question by adjacency.
        # Such an old turn would be unlinked, not answered or no_answer.
        grok_request = kind == "grok" and record.explicit_request
        if kind == "grok" and not grok_request:
            return "ignored"
        if (
            row.body
            and row.body == record.body
            and origin.digest == content_hash
            and origin.observed_at == record.answer_at
        ):
            return "duplicates"

        # A folded title cannot establish that these are the same question.
        if record.long_prompt_digest or row.digest != digest("qa", row.title, row.body, row.missing):
            return "ignored"
        if row.body and (not record.body or record.answer_at == origin.observed_at):
            return "ignored"
        if row.missing == "no_answer" and grok_request:
            return None
        if _has_decision(db, owner, row):
            return "ignored"
        return None


def _has_decision(db, owner, row):
    if row.edits or row.favorite or row.group_id:
        return True
    if db.scalar(
        select(ProjectLink.id).where(ProjectLink.owner_id == owner, ProjectLink.entry_id == row.id)
    ):
        return True
    # A cleared favorite/link or a dissolved group still touched the entry
    # without contributing a source edition. Do not infer a clean history.
    source_versions = db.scalar(
        select(func.count())
        .select_from(Edition)
        .where(Edition.owner_id == owner, Edition.entry_id == row.id, Edition.reason != "manual")
    )
    return row.version != source_versions

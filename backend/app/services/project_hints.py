"""One-time, owner-scoped recognition; keep app suggestions separate from verified projects."""

from base64 import urlsafe_b64encode
from collections import Counter, defaultdict
from pathlib import Path
from unicodedata import normalize

from app.core.errors import AppError
from app.models.library import Source
from app.models.project_index import ProjectRoot, ProjectSighting
from app.repositories.owned import all_for, owned, snapshot
from app.schemas import project_hints as spec
from app.services import project_index, projects
from app.services.project_offers import Offer
from app.services.research import digest, normalized
from app.tools import installed, orca_catalog
from app.tools import project_hints as providers
from app.tools.documents import ReadIssue, protect_credentials

# Displaying suggestions is separate from approving a workspace batch.
MAX_RESULTS = 512


def desktop(db, state):
    if state.demonstration or not projects.folder_required(db):
        raise AppError("restricted_mode", "只能在本机正式版识别项目。", 403)


def granted_app(db, owner, ref):
    source = owned(db, Source, owner, ref.source_id, ref.version)
    kind = source.kind
    app = source.app_key
    product = installed.DIRECT.get(app)
    if (
        not source.enabled
        or product is None
        or not product.native
        or kind != product.native
        or source.location
        or source.project_id
        or source.identity != digest("native", kind)
    ):
        raise AppError("project_source_unavailable", "应用授权已变化，请重新选择来源。", 409)
    return app, kind


def _key(ref, kind, value):
    # A correlation key only. Paths can come only from a live session offer or a granted root.
    token = digest("project-choice-v1", ref.source_id, ref.version, kind, normalize("NFC", value))
    return urlsafe_b64encode(bytes.fromhex(token)).decode("ascii").rstrip("=")


def _rank(row):
    return (row.latest_at is None, -(row.latest_at or 0), row.app, row.id)


def group_results(items):
    by_name = defaultdict(list)
    for item in items:
        by_name[normalized(item.label)].append(item)
    result = []
    for rows in by_name.values():
        rows.sort(key=_rank)
        title = rows[0].label
        counts = Counter(i.app for i in rows)
        seen = Counter()
        for item in rows:
            seen[item.app] += 1
            if len(rows) > 1:
                item.label = f"{item.label} · {item.app_label}"
                if counts[item.app] > 1:
                    item.label += f" {seen[item.app]}"
        result.append(spec.ProjectHintGroup(name=title, latest_at=rows[0].latest_at, items=rows))
    return sorted(result, key=lambda g: (g.latest_at is None, -(g.latest_at or 0), normalized(g.name)))


def _items(source, app, rows, offers):
    unique = {}
    for row in rows:
        evidence = "workspace" if row.location else "registered"
        key = _key(source, evidence, row.reference)
        item = Offer(source.source_id, source.version, row.name, row.location)
        if key in offers and offers[key] != item:
            # A legacy NFC token may refer to two different filesystem spellings.
            # Never resolve that ambiguity by choosing a more recent path.
            offers[key] = Offer(source.source_id, source.version, row.name, None)
        else:
            offers[key] = item
        if key in unique and (unique[key].latest_at or 0) >= (row.latest_at or 0):
            continue
        unique[key] = spec.ProjectHint(
            id=key,
            label=row.name,
            latest_at=row.latest_at,
            app=app,
            app_label=label(app),
            source_id=source.source_id,
            version=source.version,
            evidence=evidence,
        )
    for key, item in unique.items():
        if offers[key].location is None:
            item.evidence = "registered"
    return sorted(unique.values(), key=_rank)


def label(app):
    # Display the actual reader, not the companion product in the installer name.
    return "Codex" if app == "codex" else installed.DIRECT[app].title


def recognize(state, owner, selection: spec.RecognizeProjects, recheck, session):
    """Revalidate all decisions before any I/O. Never hold the DB writer during discovery."""

    def authorized():
        with snapshot(state.db) as db:
            config = recheck(db)
            desktop(db, state)
            chosen = [granted_app(db, owner, ref) for ref in selection.sources]
            return config, chosen

    config, chosen = authorized()
    hints = []
    offers = {}
    reports = []
    for ref, (app, kind) in zip(selection.sources, chosen, strict=True):

        def active(ref=ref):
            with state.db() as db:
                recheck(db)
                granted_app(db, owner, ref)

        status = "unsupported"
        if kind in providers.SUPPORTED:
            try:
                with protect_credentials(config):
                    rows, partial = providers.read(
                        kind, state.config.paths.data, state.scheduler.clock(), active
                    )
                    rows = _items(ref, app, rows, offers)
            except providers.NoProjectMetadata:
                status = "unsupported"
            except (
                ReadIssue,
                orca_catalog.Unavailable,
                ValueError,
                OSError,
                TypeError,
                KeyError,
                RecursionError,
            ):
                status = "unavailable"
            else:
                hints.extend(rows)
                status = "partial" if partial else "found" if rows else "empty"
        reports.append(
            spec.ProjectProvider(**ref.model_dump(), app=app, label=label(app), status=status)
        )

    # Bound the choice set after grouping so time-interleaved sources stay together.
    groups = []
    count = 0
    truncated = False
    for group in group_results(hints):
        space = MAX_RESULTS - count
        if space < len(group.items):
            truncated = True
            if not count:
                groups.append(group.model_copy(update={"items": group.items[:MAX_RESULTS]}))
                count = MAX_RESULTS
            break
        groups.append(group)
        count += len(group.items)
    authorized()
    result = spec.ProjectHints(
        groups=groups,
        providers=reports,
        matched_count=len(hints),
        omitted_count=len(hints) - count,
        partial=truncated or any(r.status in ("partial", "unavailable") for r in reports),
    )

    visible = {hint.id: offers[hint.id] for group in result.groups for hint in group.items}
    state.project_offers.put((owner, session), visible)
    return result


def recheck_selected(db, owner, selected):
    refs = {}
    for ref in selected:
        _, kind = granted_app(db, owner, ref)
        if kind not in providers.SUPPORTED:
            raise AppError("project_source_unavailable", "此应用不提供项目位置。", 409)
        refs[ref.source_id] = ref
    return refs


def match(db, owner, key, request: spec.ProjectMatchRequest):
    """Only an exact, already inspected path can join multiple app references.

    A matching display name, a project registration, or a session alone has no such effect.
    """
    root = owned(db, ProjectRoot, owner, key, request.version)
    refs = recheck_selected(db, owner, request.selected)
    wanted = {key: item for item in request.selected for key in item.ids}
    choices = next(item for item in project_index.choices(db, owner).roots if item.id == root.id)
    by_id = {s.id: s for s in all_for(db, ProjectSighting, owner, ProjectSighting.root_id == key)}
    matches = []
    for entry in choices.entries:
        row = by_id[entry.id]
        if not row.present or row.ignored or entry.name == "名称已隐藏":
            continue
        path = str(Path(root.location) / row.location)
        hits = [
            token
            for ref in refs.values()
            if (token := _key(ref, "workspace", path)) in wanted
            and wanted[token].source_id == ref.source_id
        ]
        if not hits:
            continue
        if entry.batch_block is None:
            review = "eligible"
        elif entry.state == "linked":
            review = "linked"
        elif entry.batch_block in ("weak", "similar"):
            review = "individual"
        else:
            review = "unavailable"
        for token in hits:
            del wanted[token]
        matches.append(spec.ProjectMatch(entry_id=entry.id, hint_ids=hits, review=review))
    return spec.ProjectMatches(
        root_id=root.id, version=root.version, matches=matches, unmatched=list(wanted)
    )

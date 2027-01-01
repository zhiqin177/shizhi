"""One desktop decision imports only the selected, independently verified app projects."""

from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path
from secrets import token_urlsafe

from app.core.errors import AppError
from app.models.library import Project
from app.models.project_index import ProjectSighting
from app.repositories.owned import all_for, owned, snapshot, writing
from app.schemas import project_hints as spec
from app.schemas.library import ProjectCreate
from app.services import project_hints, projects
from app.services.project_bindings import Matches
from app.services.project_offers import Offer
from app.services.research import normalized
from app.tools import project_folder
from app.tools.documents import protect_credentials

FAILURES = {
    "invalid_path": "unavailable",
    "project_no_source": "missing",
    "project_root_changed": "changed",
    "project_scan_limit": "limited",
}


def _inspect(state, picked, before):
    paths = defaultdict(list)
    rows = []
    for token, offer in picked.items():
        if offer.location is None:
            rows.append(spec.ProjectImportResult(hint_ids=[token], status="registered"))
        else:
            paths[offer.location].append(token)
    if not paths:
        return rows, {}, {}

    def guard(path):
        before({picked[t].source_id for t in paths[path]})

    data = state.config.paths.data
    roots = {path: picked[tokens[0]].identity for path, tokens in paths.items()}
    first = project_folder.inspect_offers(roots, data, guard)
    # A path may be moved or replaced while a large selection is being inspected.
    # Verify the same directory and observation before writing any durable decisions.
    valid = {p: v.identity for p, v in first.items() if isinstance(v, project_folder.Observation)}
    last = project_folder.inspect_offers(valid, data, guard) if valid else {}
    groups, containers = {}, {}
    for path, ids in paths.items():
        original, proof = first[path], last.get(path)
        if isinstance(original, str):
            rows.append(spec.ProjectImportResult(hint_ids=ids, status=FAILURES[original]))
        elif isinstance(original, project_folder.Container):
            rows.append(spec.ProjectImportResult(hint_ids=ids, status="container"))
            containers[ids[0]] = ("inspect_contents_once", original.identity)
        elif (
            not isinstance(proof, project_folder.Observation)
            or replace(proof, observed_at=original.observed_at) != original
        ):
            status = "limited" if proof == "project_scan_limit" else "changed"
            rows.append(spec.ProjectImportResult(hint_ids=ids, status=status))
        else:
            groups.setdefault(proof.identity, (proof, []))[1].extend(ids)
    return rows, groups, containers


def _store(db, owner, picked, rows, groups):
    if not groups:
        return {}
    matches = Matches(db, owner)
    ignored = {
        item.identity for item in all_for(db, ProjectSighting, owner, ProjectSighting.ignored.is_(True))
    }
    names = Counter(normalized(picked[ids[0]].name) for _, ids in groups.values())
    shapes = Counter(proof.shape for proof, _ in groups.values() if proof.shape)
    review = {}
    for identity, (proof, ids) in groups.items():
        first = ids[0]
        offer = picked[first]
        name = normalized(offer.name)
        existing = matches.identities.get(identity)
        project_id = None
        if existing:
            project = owned(db, Project, owner, existing)
            status = "existing" if project.state == "active" else "inactive"
            project_id = project.id
        elif identity in ignored:
            status = "ignored"
        elif offer.scope == "save_candidate_once" and proof.strength != "weak":
            status = "changed"
        elif proof.strength == "weak" and offer.scope != "save_candidate_once":
            status = "weak"
            review[first] = ("save_candidate_once", identity)
        elif offer.scope == "follow_selected_once" and (
            names[name] > 1
            or shapes[proof.shape] > 1
            or matches.names[name]
            or matches.shapes[proof.shape]
        ):
            status = "similar"
            review[first] = ("follow_separately_once", identity)
        else:
            follow = offer.scope != "save_candidate_once"
            create = ProjectCreate(confirm=True, name=offer.name, follow=follow, verify_folder=True)
            project_id = projects.create(db, owner, create, observation=proof, indexed=True).id
            status = "added" if follow else "candidate"
        rows.append(spec.ProjectImportResult(hint_ids=ids, status=status, project_id=project_id))
    return review


def commit(state, owner, request: spec.ProjectImportRequest, recheck, session):
    key = (owner, session)
    offers = state.project_offers

    def check(db, selected):
        config = recheck(db)
        project_hints.desktop(db, state)
        project_hints.recheck_selected(db, owner, selected)
        return config

    with snapshot(state.db) as db:
        config = check(db, request.selected)
    batch, picked = offers.selected(key, request)

    def before(ids):
        offers.check(key, batch)
        with snapshot(state.db) as db:
            check(db, [ref for ref in request.selected if ref.source_id in ids])

    with protect_credentials(config):
        rows, groups, containers = _inspect(state, picked, before)
    with writing(state.db) as db:
        with protect_credentials(check(db, request.selected)):
            offers.check(key, batch)
            review = _store(db, owner, picked, rows, groups)
            review.update(containers)
            order = {token: rank for rank, token in enumerate(picked)}
            rows.sort(key=lambda row: order[row.hint_ids[0]])
            result = spec.ProjectImport(results=rows)
            check(db, request.selected)
            offers.finish(key, batch, picked, review)
            return result


def contents(state, owner, request: spec.ProjectContentsRequest, recheck, session):
    """Inspect one already identified container, never enroll it for later checks."""
    key = (owner, session)
    offers = state.project_offers
    ref = request.selected[0]

    def authorize():
        with snapshot(state.db) as db:
            config = recheck(db)
            project_hints.desktop(db, state)
            app, _ = project_hints.granted_app(db, owner, ref)
            return config, app

    config, app = authorize()
    batch, picked = offers.selected(key, request)
    [(parent_token, parent)] = picked.items()
    if not parent.location or not parent.identity:
        raise AppError("project_list_stale", "项目清单已变化，请重新识别。", 409)

    def active():
        offers.check(key, batch)
        authorize()
        return True

    with protect_credentials(config):
        found = project_folder.scan_root(
            parent.location, state.config.paths.data, parent.identity, active
        )
        choices = {}
        hints = []
        for item in found.entries:
            if item.location == ".":
                raise AppError("project_root_changed", "项目位置已变化，请重新识别。", 409)
            location = str(Path(parent.location) / item.location)
            if project_folder.project_hint_path(location, state.config.paths.data) is None:
                continue
            token = token_urlsafe(32)
            choices[token] = Offer(
                ref.source_id, ref.version, item.name, location, identity=item.observation.identity
            )
            hints.append(
                spec.ProjectHint(
                    id=token,
                    source_id=ref.source_id,
                    version=ref.version,
                    app=app,
                    label=item.name,
                    app_label=project_hints.label(app),
                    evidence="workspace",
                    latest_at=item.observation.latest_at,
                )
            )
        result = spec.ProjectHints(
            groups=project_hints.group_results(hints),
            providers=[
                spec.ProjectProvider(
                    source_id=ref.source_id,
                    version=ref.version,
                    app=app,
                    label=project_hints.label(app),
                    status="found" if hints else "empty",
                )
            ],
            partial=False,
            matched_count=len(hints),
            omitted_count=0,
        )
        active()
        offers.expand(key, batch, parent_token, choices)
        return result

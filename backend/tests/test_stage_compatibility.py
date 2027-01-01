"""Checks for upgrade, implicit privacy boundaries and the single-use 2-2 preflight. No real clients."""

import importlib
import json
import sqlite3
from contextlib import closing

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config as AlembicConfig
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from conftest import PREFIX, FakeAccounts, confirm, open_client, sign_in, wait_result
from library_support import call, consent
from sqlalchemy import URL, create_engine, select

from alembic import command
from app.core.config import BACKEND, OWNER, Config
from app.core.errors import AppError
from app.main import create_app
from app.models.library import Source
from app.models.tables import Base, Job
from app.repositories.database import database
from app.schemas.contracts import Provider
from app.services import agent
from app.services.permissions import verified_examples


def test_collection_upgrade_does_not_change_existing_grants_or_grok_cutoff(paths):
    Config(paths)
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    engine = create_engine(URL.create("sqlite", database=str(paths.data / "shizhi.sqlite3")))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0007_organizer")
        for kind, enabled, automatic in [
            ("grok_daily", True, True),
            ("orca", True, False),
            ("reports", False, False),
        ]:
            conn.exec_driver_sql(
                "INSERT INTO sources (kind,identity,label,location,enabled,automatic,last_attempt,"
                "checkpoint,id,owner_id,created_at,version,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    kind,
                    kind,
                    kind,
                    "",
                    enabled,
                    automatic,
                    99,
                    json.dumps({"daily_since": "2026-12-22"}),
                    kind[0] * 32,
                    OWNER,
                    12,
                    5,
                    35,
                ),
            )
    engine.dispose()
    with database(paths.data) as factory, factory() as db:
        rows = list(db.scalars(select(Source)))
        assert {(r.kind, r.enabled, r.automatic) for r in rows} == {
            ("grok_daily", True, True),
            ("orca", True, False),
            ("reports", False, False),
        }
        assert all(
            r.version == 5
            and r.last_attempt == 99
            and r.checkpoint == {"daily_since": "2026-12-22"}
            and r.collection_schedule is None
            and r.next_collection_at is None
            for r in rows
        )


@pytest.fixture
def sample_module(monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND.parent / "scripts"))
    return importlib.import_module("smoke_library")


def test_in_place_stage_1_upgrade_adds_tables_preserves_history(paths):
    Config(paths)
    file = paths.data / "shizhi.sqlite3"
    engine = create_engine(URL.create("sqlite", database=str(file)))
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "0001_model_access")
        connection.exec_driver_sql(
            "INSERT INTO jobs (id,owner_id,created_at,state,config_revision,payload) VALUES (?,?,?,?,?,?)",
            ("a" * 32, OWNER, 123, "local", "old", json.dumps({"label": "上一轮历史标记"})),
        )
    engine.dispose()
    for _ in range(2):
        with database(paths.data) as factory, factory() as db:
            assert db.scalar(select(Job)).payload == {"label": "上一轮历史标记"}
            assert not compare_metadata(MigrationContext.configure(db.connection()), Base.metadata)
            assert all("owner_id" in t.columns for t in Base.metadata.tables.values())
    with closing(sqlite3.connect(file)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not list(db.execute("PRAGMA foreign_key_check"))
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0003_briefs").down_revision == "0002_library"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0004_insights").down_revision
            == "0003_briefs"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0005_discovery").down_revision
            == "0004_insights"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0006_scan_permission").down_revision
            == "0005_discovery"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0007_organizer").down_revision
            == "0006_scan_permission"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0008_collection").down_revision
            == "0007_organizer"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0009_news_changes").down_revision
            == "0008_collection"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0010_skill_tasks").down_revision
            == "0009_news_changes"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0011_reading_pins").down_revision
            == "0010_skill_tasks"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0012_reading_companion").down_revision
            == "0011_reading_pins"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0013_companion_evidence").down_revision
            == "0012_reading_companion"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0014_reading_translations").down_revision
            == "0013_companion_evidence"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0015_topic_reviews").down_revision
            == "0014_reading_translations"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0016_topic_review_mode").down_revision
            == "0015_topic_reviews"
        )
        assert (
            ScriptDirectory.from_config(cfg).get_revision("0017_ask_reviews").down_revision
            == "0016_topic_review_mode"
        )
        chain = [
            "0017_ask_reviews",
            "0018_skill_drafts",
            "0019_reading_space",
            "0020_reading_index",
            "0021_model_choices",
            "0022_skill_receiving",
            "0023_phone_scopes",
            "0024_app_profiles",
            "0025_phone_copies",
            "0026_skill_authoring",
            "0027_project_index",
            "0028_intake_window",
            "0029_project_daily",
        ]
        for previous, version in zip(chain, chain[1:], strict=False):
            assert ScriptDirectory.from_config(cfg).get_revision(version).down_revision == previous
        for name in (
            "app_profiles",
            "phone_scopes",
            "phone_public_copies",
            "skill_authoring",
            "phone_summaries",
            "skill_local_fragments",
            "skill_local_deliveries",
            "model_choices",
            "project_roots",
            "project_sightings",
            "project_bindings",
            "reading_project_intros",
            "reading_visits",
            "reading_spaces",
            "skill_drafts",
            "ask_reviews",
            "topic_review_modes",
            "topic_reviews",
            "reading_translations",
            "reading_evidence",
            "reading_dialogues",
            "reading_places",
            "reading_turns",
            "reading_notes",
            "skill_settings",
            "skill_tasks",
            "skill_receipts",
            "reading_pins",
            "reading_figures",
            "reading_favorite_runs",
        ):
            assert db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] == 0
        assert (
            db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0029_project_daily"
        )
        assert db.execute("SELECT COUNT(*) FROM news_changes").fetchone()[0] == 0


def test_preview_is_fixed_and_never_reads_actual_sources(user, tmp_path, sample_module, monkeypatch):
    def forbidden(*_):
        pytest.fail("real subscription check")

    monkeypatch.setattr(agent, "probe", forbidden)
    ids = sample_module.seed(user.client, tmp_path / "cases")
    items = sample_module.materials(user.client, ids)
    assert [m.ref for m in items] == ["R1", "R2", "R3", "P1", "P2"]
    assert "25 日" in items[3].text and "未定" in items[4].text
    copies = [m.model_copy(deep=True) for m in items]
    copies[3].text = copies[3].text.replace("25 日", "27 日")
    for disallowed in (copies, items[:4], items[::-1]):
        with pytest.raises(AppError, match="unexpected_sample"):
            user.state.agent.library_check(OWNER, disallowed)
    card = call(user, "library", category="investigation")["items"][0]
    call(
        user,
        "library/" + card["id"],
        "PATCH",
        **consent(card),
        body="修改后的内容绝对不能用于预置验证。",
    )
    with pytest.raises(AppError):
        sample_module.materials(user.client, ids)
    assert not user.calls and not user.accounts.calls
    assert (
        call(user, "jobs", "POST", 422, materials=[m.model_dump() for m in copies], provider="chatgpt")[
            "error"
        ]["code"]
        == "invalid_input"
    )


def test_fake_provider_confirmation_is_single_use_no_real_smoke_record(
    user, tmp_path, sample_module, monkeypatch
):
    ids = sample_module.seed(user.client, tmp_path / "cases")
    items = sample_module.materials(user.client, ids)
    seen = []

    def local_only(kind):
        seen.append(kind)
        return user.accounts.current.chatgpt

    monkeypatch.setattr(agent, "probe", local_only)
    preview = user.state.agent.library_check(OWNER, items)
    assert seen == ["chatgpt"] and not user.calls
    sample_module.preflight(preview, user.state.config.read(), items)
    for bad in [
        preview.model_copy(update={"provider": Provider.API}),
        preview.model_copy(update={"target": "elsewhere"}),
    ]:
        with pytest.raises(SystemExit):
            sample_module.preflight(bad, user.state.config.read(), items)
    assert confirm(user, preview.model_dump()).status_code == 202
    result = wait_result(user, preview.model_dump())
    assert result["state"] == "done" and result["usage"]["structure"] == "valid"
    assert len(user.calls) == 1 and verified_examples(user.calls[0].materials) == items
    assert confirm(user, preview.model_dump()).status_code == 409
    assert len(user.calls) == 1


def test_unverified_quota_stops_before_confirmation(user, tmp_path, sample_module, monkeypatch):
    expected = sample_module.materials(user.client, sample_module.seed(user.client, tmp_path / "cases"))
    monkeypatch.setattr(
        agent, "probe", lambda _: user.accounts.current.chatgpt.model_copy(update={"state": "unknown"})
    )
    view = user.state.agent.library_check(OWNER, expected)
    with pytest.raises(SystemExit, match="未能确认"):
        sample_module.preflight(view, user.state.config.read(), expected)
    with pytest.raises(SystemExit, match="外部指定"):
        sample_module.once()
    assert not user.calls


def test_demo_has_own_cookie_and_model_source_writes_are_denied(paths):
    accounts = FakeAccounts()
    with open_client(create_app(paths, accounts=accounts, demonstration=True)) as client:
        assert client.get(PREFIX + "workspace").status_code == 401
        response = sign_in(client)
        assert "shizhi_demo=" in response.headers["set-cookie"]
        assert client.get(PREFIX + "workspace").json() == {"demonstration": True}
        for verb, target in [
            ("PUT", "settings/api"),
            ("DELETE", "settings/api"),
            ("POST", "providers/check"),
            ("POST", "jobs"),
            ("POST", "jobs/" + "a" * 32 + "/confirm"),
            ("POST", "sources/pick"),
            ("POST", "library/import"),
            ("POST", "sources"),
            ("POST", "sources/"),
        ]:
            result = client.request(verb, PREFIX + target, json={"kind": "orca", "confirm": True})
            assert result.status_code == 403 and result.json()["error"]["code"] == "demo_only"
        assert accounts.calls == 0
        assert client.get(PREFIX + "sources").json() == []


def test_reader_extensions_preserve_all_existing_openapi_types_and_routes():
    # Generate both documents from the same app factory. Adding an unrelated
    # router must not move or rename existing shared components.
    from app.api import (
        ask_review,
        figure_text,
        model_choices,
        phone_scope,
        reading_feed,
        reading_index,
        reading_space,
        skill_drafts,
        skill_receiving,
    )

    extensions = (
        ask_review,
        figure_text,
        model_choices,
        phone_scope,
        reading_feed,
        reading_index,
        reading_space,
        skill_drafts,
        skill_receiving,
    )
    base = create_app()
    routers = {id(module.router) for module in extensions}
    base.router.routes[:] = [
        route for route in base.routes if id(getattr(route, "original_router", None)) not in routers
    ]
    before, after = base.openapi(), create_app().openapi()
    assert "/api/v1/reading/feed" not in before["paths"]
    assert "/api/v1/reading/feed" in after["paths"]
    assert "History" in before["components"]["schemas"]
    for key, schema in before["components"]["schemas"].items():
        assert after["components"]["schemas"][key] == schema, key
    for route, methods in before["paths"].items():
        assert after["paths"][route] == methods, route

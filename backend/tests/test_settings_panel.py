"""Real service and local DB, with fictional settings and no platform or provider calls."""

import pytest
from library_support import call
from test_research_replay import offline

from app.services import model_choices

MODELS = "settings/models"
FORMAT = "reading/space/settings"


@pytest.fixture(autouse=True)
def no_probes(monkeypatch):
    monkeypatch.setattr(model_choices, "ocr_available", lambda: False)
    monkeypatch.setattr(model_choices, "vector_available", lambda _state: None)


def batch(t, **updates):
    catalog = call(t, MODELS)
    return {
        "confirm": True,
        "revision": catalog["revision"],
        "items": [
            {"task": i["task"], "choice": updates[i["task"]], "version": i["version"]}
            for i in catalog["items"]
            if i["task"] in updates
        ],
    }


def test_all_tasks_saved_together_do_not_grant_or_call(paths):
    with offline(paths) as t:
        cfg = call(t, "settings")
        form = batch(t, text="chatgpt", vision="local", retrieval="local", rerank="local")
        result = call(t, MODELS, "PUT", **form)
        assert [i["selected"] for i in result["items"]] == ["chatgpt", "local", "local", "local"]
        assert all(i["version"] == 2 and not i["needs_confirmation"] for i in result["items"])
        assert result["advisory_only"] and result["revision"] == cfg["revision"]
        assert call(t, "settings") == cfg
    with offline(paths) as t:
        assert call(t, MODELS) == result
        call(t, MODELS, "PUT", 409, **form)
        assert call(t, MODELS) == result
        assert call(t, "settings") == cfg


def test_last_update_stale_or_unavailable_rolls_back_whole_form(user):
    before = call(user, MODELS)
    data = batch(user, text="local", retrieval="local", rerank="local")
    data["items"][-1]["version"] += 1
    call(user, MODELS, "PUT", 409, **data)
    assert call(user, MODELS) == before
    call(user, MODELS, "PUT", 409, **batch(user, text="local", vision="ocr"))
    call(user, MODELS, "PUT", 409, **batch(user, text="api"))
    call(user, MODELS, "PUT", 409, **(data | {"revision": "different"}))
    assert call(user, MODELS) == before
    assert not user.calls and not user.accounts.calls


def test_tasks_do_not_accept_duplicates_provider_data_or_implicit_consent(user):
    data = batch(user, text="local")
    first = data["items"][0]
    for bad in [
        {"items": []},
        {"items": [first, first]},
        {"items": [first | {"choice": "injected"}]},
        {"items": [first | {"model": "anything"}]},
        {"items": [first | {"task": "upload"}]},
        {"confirm": 1},
        {"confirm": False},
        {"enabled": True},
        {"revision": ""},
    ]:
        call(user, MODELS, "PUT", 422, **(data | bad))
    assert call(user, MODELS)["items"][0]["version"] == 1
    assert not user.calls and not user.accounts.calls


def test_local_appearance_extended_and_legacy_roundtrip(paths):
    with offline(paths) as t:
        saved = call(t, FORMAT)
        original = saved["preferences"]
        for font, paper, theme, line in [
            ("kai", "mist", "light", 2.5),
            ("song_medium", "night", "dark", 1.32),
            ("sans_medium", "sage", "light", 1.7),
            ("mono", "custom", "light", 1.8),
        ]:
            requested = original | dict(font=font, paper=paper, theme=theme, line_height=line)
            saved = call(
                t, FORMAT, "PUT", version=saved["version"], confirm=True, preferences=requested
            )
            assert saved["preferences"] == requested
            assert call(t, FORMAT) == saved
            if paper in ("mist", "night"):
                assert saved["preview"]["background"] == {"mist": "#EAF2F8", "night": "#363B42"}[paper]
        call(
            t,
            FORMAT,
            "PUT",
            422,
            version=saved["version"],
            confirm=True,
            preferences=original | {"font": "url(foreign)"},
        )
    with offline(paths) as t:
        assert call(t, FORMAT) == saved


def test_summary_has_no_probes_or_account_data_and_revoking_api_marks_saved_choice(user, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(model_choices, "ocr_available", lambda: pytest.fail("unexpected OCR check"))
        patch.setattr(
            model_choices, "vector_available", lambda _: pytest.fail("unexpected vector check")
        )
        assert all(m["selected"] == "off" for m in call(user, MODELS + "/summary")["items"])
    cfg = call(user, "settings")
    saved = call(
        user,
        "settings/api",
        "PUT",
        revision=cfg["revision"],
        model="reader-example",
        base_url="https://sample.invalid/v1",
        api_key="fictional-only",
        enabled=True,
    )
    form = batch(user, text="api", vision="local")
    call(user, MODELS, "PUT", **form)
    ok = call(user, MODELS + "/summary")
    assert ok["items"][0]["selected"] == "api" and not ok["items"][0]["review"]
    assert "sample.invalid" not in str(ok) and "fictional-only" not in str(ok)
    previous = batch(user, text="api", retrieval="local")
    call(user, "settings/api", "DELETE", confirm=True, revision=saved["revision"])
    call(user, MODELS, "PUT", 409, **previous)
    assert call(user, MODELS + "/summary")["items"][0]["review"]
    assert call(user, MODELS)["items"][2]["selected"] == "off"
    assert not user.calls and not user.accounts.calls


def test_saved_local_capabilities_are_unverified_until_the_picker_opens(user, monkeypatch):
    from types import SimpleNamespace

    with monkeypatch.context() as present:
        present.setattr(model_choices, "ocr_available", lambda: True)
        present.setattr(model_choices, "vector_available", lambda _: SimpleNamespace(label="Example"))
        requested = batch(user, vision="ocr", retrieval="embedding", rerank="embedding")
        saved = call(user, MODELS, "PUT", **requested)
        assert not any(row["needs_confirmation"] for row in saved["items"])

    with monkeypatch.context() as blocked:

        def unexpected(*_args):
            pytest.fail("the summary cannot inspect local capabilities")

        blocked.setattr(model_choices, "ocr_available", unexpected)
        blocked.setattr(model_choices, "vector_available", unexpected)
        summary = call(user, MODELS + "/summary")["items"]
        assert [m["selected"] for m in summary] == ["off", "ocr", "embedding", "embedding"]
        assert [m["deferred"] for m in summary] == [False, True, True, True]
        assert all(not m["review"] for m in summary)
        assert "Example" not in str(summary)

    # Simulate both dependencies going away. Opening the picker must preserve
    # the stored value and ask for review; a new save may not auto-substitute.
    actual = call(user, MODELS)
    assert [v["needs_confirmation"] for v in actual["items"]] == [False, True, True, True]
    denied = batch(user, text="local", vision="ocr")
    call(user, MODELS, "PUT", 409, **denied)
    assert call(user, MODELS) == actual
    assert not user.calls and not user.accounts.calls

"""Fictional method names and a temporary client's static UI only."""

import importlib
from pathlib import Path


def test_method_preview_restricts_actions_to_builtins(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    module = importlib.import_module("preview_final_integration")
    allowed = module.allowed
    body = {"version": 0, "confirm": True, "project_id": None, "article_version": None}
    method = "bookmarks/launch"
    assert allowed("PUT", method, body)
    assert allowed("PUT", method, dict(body, project_id="a" * 32, version=2))
    assert allowed("DELETE", method, {"version": 2, "confirm": True})
    for bad in (
        {"recipe": {}},
        {"version": False},
        {"article_version": 1},
        {"confirm": False},
        {"project_id": "path"},
    ):
        assert not allowed("PUT", method, {**body, **bad})
    assert not allowed("DELETE", method, body)
    for key in [
        "bookmarks/new-slug",
        "bookmarks/../launch",
        "bookmarks/Launch",
        "phones/" + "b" * 32 + "/scope",
    ]:
        assert not allowed("PUT", key, body)
        assert not allowed("DELETE", key, body)
    assert not allowed("POST", "providers/check", body)


def test_static_article_attribution_is_per_row_and_mixed_sources_stay_neutral():
    static = Path(__file__).resolve().parents[1] / "static"
    legacy = (static / "insights.js").read_text()
    assert "Grok Bot" not in legacy
    assert 'small(row.source || "每日资讯")' in legacy
    library = (static / "library.js").read_text()
    assert 'grok_file:"日报文件",grok_folder:"日报文件夹"' in library
    assert 'grok_daily:"Grok Bot 本机日报缓存"' in library

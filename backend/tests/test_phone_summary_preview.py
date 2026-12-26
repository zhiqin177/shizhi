"""Only a confirmed desktop draft may replace an approved device-specific summary."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from library_support import call, consent, project, upload
from test_phone_scope import configure, pair_phone, share
from test_reading_devices import clients, packet, send
from test_reading_index import describe

from app.core.config import OWNER
from app.models.phone_scope import PhoneSummary
from app.repositories.owned import writing
from app.services import phones


def draft(scope, source, text="已整理本轮观察。", kind="projects"):
    return {
        "version": scope["version"],
        "kind": kind,
        "source_id": source["id"],
        "source_version": source["version"],
        "intro_version": source.get("intro_version", 0),
        "summary": text,
    }


def preview(t, route, data, code=200):
    return call(t, route + "/summaries/preview", "POST", code, **data)


def confirm(t, route, data, card, code=200):
    return call(
        t, route + "/summaries", "POST", code, **data, preview_id=card["preview_id"], confirm=True
    )


def test_new_intro_removes_only_this_project_on_all_phones(paths):
    with clients(paths) as t:
        p = project(t, "松林观察")
        q = project(t, "南河调查")
        pairs = [pair_phone(t), pair_phone(t)]
        for _, route in pairs:
            initial = configure(t, route, call(t, route))
            first = share(t, route, initial, p, "春季观察即将结束。", "projects")
            share(t, route, first, q, "夏季调研仍在准备。", "projects")
        intro = describe(t, p)
        assert intro["version"] == p["version"]
        for d, route in pairs:
            assert [s["source_id"] for s in call(t, route)["summaries"]] == [q["id"]]
            assert [a["stage"] for a in send(t, d)["actions"]] == ["夏季调研仍在准备。"]
            assert "春季观察" not in str(send(t, d, "feed"))
            share(t, route, call(t, route), p, "新的简报。", "projects", code=409)
    with clients(paths) as t:
        for d, route in pairs:
            assert len(send(t, d, "feed")["items"]) == 1
            assert len(call(t, route)["summaries"]) == 1


def test_preview_is_read_only_and_bound_to_content_device_and_version(paths):
    with clients(paths) as t:
        d, route = pair_phone(t)
        _, other = pair_phone(t)
        p = describe(t, project(t, "溪谷样本"))
        initial = configure(t, route, call(t, route))
        configure(t, other, call(t, other))
        data = draft(initial, p)
        card = preview(t, route, data)
        assert set(card) == {"schema_version", "summary", "title", "replaces", "preview_id"}
        assert card["title"] == "项目摘要" and card["summary"] == data["summary"]
        assert not card["replaces"] and card == preview(t, route, data)
        assert call(t, route) == initial and not send(t, d, "feed")["items"]
        call(t, route + "/summaries", "POST", 409, **data, confirm=True)
        confirm(t, other, data, card, 409)
        confirm(t, route, dict(data, summary="内容另有调整。"), card, 409)
        call(t, route + "/summaries", "POST", 422, **data, preview_id=card["preview_id"])
        assert call(t, route) == initial
        approved = confirm(t, route, data, card)
        confirm(t, route, data, card, 409)
        assert send(t, d)["actions"][0]["stage"] == card["summary"]
        assert describe(t, p, p["intro"], 1) == p
        assert call(t, route) == approved
        modified = draft(approved, p, "已完成复核。")
        replacement = preview(t, route, modified)
        assert replacement["replaces"]
        assert send(t, d)["actions"][0]["stage"] == card["summary"]
        saved = confirm(t, route, modified, replacement)
        assert len(saved["summaries"]) == 1
        assert send(t, d)["actions"][0]["stage"] == modified["summary"]
        changed = describe(t, p, "将余量数据按周末归档。", 1)
        assert not call(t, route)["summaries"]
        assert not send(t, d)["actions"]
        preview(t, route, draft(call(t, route), p), 409)
        new_data = draft(call(t, route), changed)
        new_card = preview(t, route, new_data)
        describe(t, p, "", 2)
        confirm(t, route, new_data, new_card, 409)
        preview(t, route, new_data, 409)
        assert not send(t, d, "feed")["items"]


def test_preview_and_approval_share_copy_and_privacy_checks(paths):
    with clients(paths) as t:
        _, route = pair_phone(t)
        p = describe(t, project(t, "溪谷样本"), "周末到湖滨公园观察白鹭活动记录。")
        initial = configure(t, route, call(t, route))
        for text in [p["intro"], "周末到湖滨公园，观察白鹭活动记录！", "溪谷 样本进度正常", "。。！"]:
            data = draft(initial, p, text)
            assert preview(t, route, data, 422)["error"]["code"] == "summary_unsafe"
            assert (
                call(t, route + "/summaries", "POST", 422, **data, confirm=True)["error"]["code"]
                == "summary_unsafe"
            )
        assert call(t, route) == initial


def test_legacy_summary_without_an_intro_version_fails_closed(paths):
    with clients(paths) as t:
        d, route = pair_phone(t)
        p = describe(t, project(t, "旧版项目"))
        configure(t, route, call(t, route))
        # Recreate an upgraded 0023 row whose reviewer never saw the current introduction.
        with writing(t.state.db) as db:
            db.add(
                PhoneSummary(
                    owner_id=OWNER,
                    phone_id=d.id,
                    project_id=p["id"],
                    source_version=p["version"],
                    summary="旧版核对。",
                )
            )
        assert not send(t, d)["actions"]
        assert not call(t, route)["summaries"]
        data = draft(call(t, route), p)
        confirm(t, route, data, preview(t, route, data))
    with clients(paths) as t:
        assert send(t, d)["actions"][0]["stage"] == data["summary"]


@pytest.mark.parametrize("mode", ["read", "feed"])
def test_editing_intro_blocks_in_flight_response(paths, monkeypatch, mode):
    with clients(paths) as t:
        p = project(t)
        d, route = pair_phone(t)
        share(t, route, configure(t, route, call(t, route)), p, "本周开始观察。", "projects")
        entered, release = Event(), Event()
        operation = "reading" if mode == "read" else "feed"
        original = getattr(phones, operation)

        def suspend(*args, **kwargs):
            result = original(*args, **kwargs)
            entered.set()
            assert release.wait(8)
            return result

        monkeypatch.setattr(phones, operation, suspend)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(t.phone.post, "/api/v1/reading", json=packet(d, mode))
            try:
                assert entered.wait(5)
                describe(t, p)
            finally:
                release.set()
            assert pending.result().status_code == 401


def test_research_preview_requires_live_source_and_keeps_older_clients(paths):
    with clients(paths) as t:
        d, route = pair_phone(t)
        e = upload(t, "研究样例.md", "石桥以北越冬的水鸟种类已经登记。")["entry"]
        initial = configure(t, route, call(t, route))
        data = draft(initial, e, kind="research")
        preview(t, route, dict(data, intro_version=True), 422)
        preview(t, route, dict(data, intro_version=1), 422)
        preview(t, route, dict(data, summary="记录，石桥以北越冬的水鸟种类已经登记。"), 422)
        card = preview(t, route, data)
        assert card["title"] == "研究摘要" and not send(t, d)["items"]
        call(t, "library/" + e["id"], "PATCH", **consent(e), body="修改后的调研结果。")
        confirm(t, route, data, card, 409)
        assert call(t, route) == initial
        p = project(t)
        saved = share(t, route, initial, p, "旧版仍可用。", "projects")
        assert send(t, d)["actions"][0]["stage"] == saved["summaries"][0]["summary"]


def test_closing_and_reopening_never_revives_a_pending_draft(paths):
    with clients(paths) as t:
        d, route = pair_phone(t)
        p = project(t)
        initial = call(t, route)
        preview(t, route, draft(initial, p), 409)
        enabled = configure(t, route, initial)
        data = draft(enabled, p)
        card = preview(t, route, data)
        disabled = configure(t, route, enabled, projects=False)
        enabled_again = configure(t, route, disabled)
        confirm(t, route, data, card, 409)
        confirm(t, route, draft(enabled_again, p), card, 409)
        assert not send(t, d, "feed")["items"]
        call(t, "phones/" + d.id, "DELETE", confirm=True)
        preview(t, route, draft(enabled_again, p), 409)


def test_capacity_does_not_block_replacement_or_allow_twenty_first(paths):
    with clients(paths) as t:
        d, route = pair_phone(t)
        state = configure(t, route, call(t, route))
        sources = [project(t, f"样区{i}") for i in range(21)]
        for i, p in enumerate(sources[:20]):
            state = share(t, route, state, p, f"统计进度第{i}批。", "projects")
        data = draft(state, sources[-1])
        assert preview(t, route, data, 409)["error"]["code"] == "summary_limit"
        assert call(t, route) == state
        newer = draft(state, sources[0], "正在复核。")
        card = preview(t, route, newer)
        assert card["replaces"] and len(send(t, d)["actions"]) == 20
        saved = confirm(t, route, newer, card)
        assert len(saved["summaries"]) == 20
        assert "正在复核。" in str(send(t, d)["actions"])

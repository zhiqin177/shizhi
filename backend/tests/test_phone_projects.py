"""Only hand-entered, device-specific progress may reach the independent reader."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from library_support import call, consent, project
from test_phone_scope import configure, pair_phone, share
from test_progress import progress_inputs, propose, update
from test_reading_devices import clients, packet, send
from test_reading_index import describe, timeline

from app.models.phone_scope import PhoneSummary
from app.repositories.owned import writing
from app.services import phones

FIRST = {
    "alias": "知识库检索",
    "glyph": "layers",
    "stage": "待验收",
    "updated": "2026-12-26T16:40",
    "latest": "同一版报告重复导入只保留一份。跨版本引用已通过自检。",
    "next": "核对引文能否回到正确版本和段落。",
    "due": "2026-12-28",
    "history": [
        ["12 月 26 日", "完成跨版本引用自检。"],
        ["12 月 22 日", "通过重复导入测试。"],
        ["12 月 18 日", "确定按主题和项目检索。"],
    ],
}
SECOND = {
    "alias": "访谈摘记",
    "glyph": "voice",
    "stage": "原型验证",
    "updated": "2026-12-25T14:20",
    "latest": "访谈原话与研究员的判断已分开显示。正在核对摘要是否只用了获准的版本。",
    "next": "请另一位读者找出摘要遗漏的限制。",
    "due": "",
    "history": [
        ["12 月 25 日", "开始核对授权版本。"],
        ["12 月 23 日", "分开显示原话和判断。"],
        ["12 月 17 日", "只收录本人选中的访谈。"],
    ],
}


def draft(t, route, project, progress=FIRST):
    page = timeline(t, project)
    p = page["project"]
    return dict(
        version=call(t, route)["version"],
        source_id=p["id"],
        source_version=p["version"],
        intro_version=p["intro_version"],
        scope_versions=page["scope_versions"],
        progress=progress,
    )


def preview(t, route, data, code=200):
    return call(t, route + "/progress/preview", "POST", code, **data)


def confirm(t, route, data, card, code=200):
    return call(
        t, route + "/progress", "POST", code, **data, preview_id=card["preview_id"], confirm=True
    )


def save(t, route, p, progress=FIRST):
    data = draft(t, route, p, progress)
    card = preview(t, route, data)
    assert card["progress"] == progress
    return confirm(t, route, data, card)


def items(t, d):
    body = send(t, d, "projects")
    assert set(body) == {"schema_version", "items"} and body["schema_version"] == "phone.projects.v1"
    return body["items"]


def test_only_reviewed_fields_and_no_implicit_dates_or_history(paths):
    with clients(paths) as t:
        a = project(t, "山涧私有代号", stage="私人状态", next_step="联系内部测试人", risk="私有风险")
        b = project(t, "溪谷私有代号", due="2030-12-31")
        d, route = pair_phone(t)
        x, secondary = pair_phone(t)
        assert not items(t, d)
        preview(t, route, draft(t, route, a), 409)
        configure(t, route, call(t, route))
        configure(t, secondary, call(t, secondary))
        data = draft(t, route, a)
        card = preview(t, route, data)
        assert card["progress"] == FIRST and not card["replaces"]
        assert call(t, route + "/progress")["items"] == [] and not items(t, d)
        confirm(t, secondary, data, card, 409)
        call(t, route + "/progress", "POST", 422, **data, confirm=True)
        confirm(t, route, dict(data, progress=SECOND), card, 409)
        confirm(t, route, data, card)
        save(t, route, b, SECOND)
        assert items(t, d) == [FIRST, SECOND]
        assert not items(t, x)
        assert not send(t, d)["actions"] and not send(t, d, "feed")["items"]
    with clients(paths) as t:
        assert items(t, d) == [FIRST, SECOND]
        page = call(t, route + "/progress")
        slot = next(x["id"] for x in page["items"] if x["source_id"] == a["id"])
        call(t, route + "/summaries/" + slot, "DELETE", **consent(page))
        assert items(t, d) == [SECOND]
        data = draft(t, route, b, dict(SECOND, history=[], updated="", stage=""))
        card = preview(t, route, data)
        assert card["replaces"]
        confirm(t, route, data, card)
        assert items(t, d) == [data["progress"]]
        configure(t, route, call(t, route), projects=False)
        configure(t, route, call(t, route))
        assert not items(t, d)


def test_pending_version_and_project_changes_invalidate_the_view(paths, tmp_path):
    with clients(paths) as t:
        p, main, drop = progress_inputs(t, tmp_path)
        d, route = pair_phone(t)
        configure(t, route, call(t, route))
        save(t, route, p)
        data = draft(t, route, p, SECOND)
        card = preview(t, route, data)
        propose(t, main, 12, "阶段：待决意见")
        assert timeline(t, p)["project"]["version"] == p["version"]
        confirm(t, route, data, card, 409)
        assert not items(t, d)
        save(t, route, p)
        propose(t, drop, 13, "期限：待定")
        assert not items(t, d)
        save(t, route, p)
        describe(t, p)
        assert not items(t, d)
        save(t, route, p)
        update(t, p, state="paused")
        assert not items(t, d)


def test_legacy_device_and_text_do_not_fill_progress_by_inference(paths):
    with clients(paths) as t:
        p = project(t)
        d, route = pair_phone(t, legacy=True)
        assert not items(t, d)
        preview(t, route, draft(t, route, p), 409)
        state = configure(t, route, call(t, route))
        share(t, route, state, p, "只读旧摘要。", "projects")
        assert not items(t, d)
        assert send(t, d)["actions"][0]["stage"] == "只读旧摘要。"
        assert preview(t, route, draft(t, route, p))["replaces"]
        save(t, route, p)
        assert items(t, d) == [FIRST] and not send(t, d)["actions"]
        send(t, d, "projects", 401, offset=1)
        send(t, d, "projects", 401, summary="不能写入")
        with writing(t.state.db) as db:
            item = db.query(PhoneSummary).one()
            item.progress = {**item.progress, "unexpected": "隐藏字段"}
        assert not items(t, d) and not send(t, d)["actions"]


@pytest.mark.parametrize(
    "edit",
    [
        {"alias": "项目甲"},
        {"latest": "发布链接 https://example.test"},
        {"stage": "项目甲：启动"},
        {"history": [["12 月 27 日", "打开 /Users/test/a"]]},
        {"history": [["2 月 31 日", "异常日期"]]},
        {"next": "原定合并试验材料不对外公布。"},
        {"updated": "2026-02-29T17:03"},
        {"updated": "2026-12-24T25:20"},
        {"due": "2026-2-3"},
        {"history": [["1 月 2 日", "一条", "多余"]]},
        {"source": "abc"},
        {"latest": "界" * 141},
        {"glyph": "<script>"},
        {"alias": " "},
    ],
)
def test_reject_unapproved_source_or_invalid_structure(paths, edit):
    with clients(paths) as t:
        p = project(t, next_step="原定合并试验材料不对外公布。")
        d, route = pair_phone(t)
        configure(t, route, call(t, route))
        preview(t, route, draft(t, route, p, FIRST | edit), 422)
        assert not items(t, d)


@pytest.mark.parametrize("reason", ["scope", "summary", "source", "device", "proposal"])
def test_inflight_projects_never_survive_revocation(paths, tmp_path, monkeypatch, reason):
    with clients(paths) as t:
        p, src, _ = progress_inputs(t, tmp_path)
        d, route = pair_phone(t)
        configure(t, route, call(t, route))
        saved = save(t, route, p)
        entered, release = Event(), Event()
        original = phones.encrypted_response

        def suspend(*args, **kwargs):
            value = original(*args, **kwargs)
            entered.set()
            assert release.wait(8)
            return value

        monkeypatch.setattr(phones, "encrypted_response", suspend)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(t.phone.post, "/api/v1/reading", json=packet(d, "projects"))
            try:
                assert entered.wait(4)
                if reason == "scope":
                    configure(t, route, saved, projects=False)
                elif reason == "summary":
                    call(t, route + "/summaries/" + saved["items"][0]["id"], "DELETE", **consent(saved))
                elif reason == "source":
                    describe(t, p)
                elif reason == "proposal":
                    propose(t, src, 12, "阶段：迟到的建议")
                else:
                    call(t, "phones/" + d.id, "DELETE", confirm=True)
            finally:
                release.set()
            assert pending.result().status_code == 401


def test_twenty_progress_items_with_full_width_unicode_have_a_bounded_response(paths):
    import json

    with clients(paths) as t:
        d, route = pair_phone(t)
        configure(t, route, call(t, route))
        unit = "𠀀"
        card = {
            "alias": "",
            "stage": unit * 24,
            "updated": "2026-12-26T16:40",
            "latest": unit * 140,
            "next": unit * 120,
            "due": "",
            "history": [["12 月 26 日", unit * 64]] * 5,
        }
        for n in range(20):
            p = project(t, f"样例项目{n}")
            card["alias"] = unit * 30 + str(n).zfill(2)
            save(t, route, p, card)
        result = items(t, d)
        assert len(result) == 20 and not any("glyph" in v for v in result)
        size = len(json.dumps(result, ensure_ascii=False).encode("utf-8"))
        assert size < 65536
        extra = project(t, "新增样例")
        assert preview(t, route, draft(t, route, extra), 409)["error"]["code"] == "summary_limit"
        save(t, route, p, SECOND)
        assert len(items(t, d)) == 20


def test_withdrawn_opinion_cannot_restore_stale_approval(paths, tmp_path):
    with clients(paths) as t:
        p, src, _ = progress_inputs(t, tmp_path)
        d, route = pair_phone(t)
        configure(t, route, call(t, route))
        # Establish current corroboration first, so an identical later report
        # doesn't update project provenance and mask the pending-only change.
        propose(t, src, 11, "期限：2026-08-20")
        save(t, route, p)
        original = timeline(t, p)
        old = draft(t, route, p, SECOND)
        card = preview(t, route, old)
        propose(t, src, 12, "期限：2026-08-21")
        propose(t, src, 13, "期限：2026-08-20")
        current = timeline(t, p)
        assert not current["changes"] and current["scope_versions"] == original["scope_versions"]
        assert not items(t, d)
        confirm(t, route, old, card, 409)
        save(t, route, p)
        assert items(t, d) == [FIRST]
        other = project(t, "另一项研究")
        assert preview(t, route, draft(t, route, other), 409)["error"]["code"] == "alias_taken"
        assert items(t, d) == [FIRST]

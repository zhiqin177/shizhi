"""Local ASGI calls only. Each test has a fresh trial database and synthetic public reports."""

from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_workspace import ORIGIN, PREFIX, FakeProduct, error, login

from app.models.insights import Article
from app.models.library import Entry, now_ms
from app.repositories import sessions
from app.services import library, news
from workspace_trial.web import application

API = PREFIX + "desk/"
SKILL = "model-evaluation"
DAY = "2025-11-14"


@contextmanager
def trial(root):
    producer = FakeProduct()
    with TestClient(
        application(producer, root),
        base_url=ORIGIN,
        client=("127.0.0.1", 44888),
        headers={"X-Shizhi-Action": "1"},
    ) as client:
        yield client
    # Opening the desk, viewing an excerpt or preparing an instruction does not scan a project.
    assert producer.calls == 0


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    return tmp_path.resolve() / "local-trial"


@pytest.fixture
def desk(root):
    with trial(root) as client:
        login(client)
        yield client


def get(client, path="feed", **params):
    response = client.get(API + path, params=params)
    assert response.status_code == 200, response.text[:160]
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def post(client, path, *, status=200, **payload):
    response = client.post(API + path, json={"confirm": True, **payload})
    if status == 200:
        assert response.status_code == status, response.text[:160]
        return response.json()
    error(response, status)
    return response.json()["error"]


def line(index):
    return (
        f"【官方发布】虚构读图模型第{index:04d}号｜发布日期：{DAY}｜图表新体验｜范围：中文图表｜"
        f"条件：桌面端｜对照：原先手工识别｜结果：可识别表头｜局限：不含附图{index:04d}｜"
        f"建议：核对图例｜https://paper.example.org/mock/{index}"
    )


def report(part, *rows, total=3, mode="快讯"):
    return "\n".join((f"AI 产品经理日报 {DAY} · 模型能力 · {mode} · 第{part}批/共{total}批", *rows))


def toggle(client, rev, *, skill=SKILL, enabled=False, pinned=False, status=200):
    return post(client, "toggle", id=skill, enabled=enabled, pinned=pinned, revision=rev, status=status)


def test_authentication_covers_every_desk_operation(root):
    with trial(root) as c:
        for path in ("feed", "paper/example", "skills"):
            error(c.get(API + path), 401)
        for path, args in (
            ("receive", {"text": report(1, line(1))}),
            ("mark", {"id": "example"}),
            ("toggle", {"id": SKILL, "pinned": False, "enabled": True, "revision": 0}),
            ("command", {"id": SKILL, "revision": 0}),
        ):
            post(c, path, status=401, **args)


def test_desk_shell_is_static_and_cannot_load_personal_settings(desk):
    pasted = post(desk, "receive", text=report(1, line(31), total=1))
    desk.cookies.clear()
    shell = desk.get("/desk")
    assert shell.status_code == 200
    assert "connect-src 'self'" in shell.headers["content-security-policy"]
    assert "no-store" in shell.headers["cache-control"]
    assert pasted["first"] not in shell.text and line(31) not in shell.text
    for path in ("/api/v1/library", "/api/v1/settings", "/api/v1/news", "/api/v1/sources"):
        error(desk.get(path), 404)


def test_desk_excludes_non_pasted_articles_even_for_the_same_owner(desk):
    # Synthetic origin in the same test DB. No file, cache or external producer involved.
    raw = report(1, line(75), total=1)
    t = now_ms()
    with desk.app.state.db.begin() as db:
        _, receipt = library.put(
            db,
            sessions.OWNER,
            source_id=None,
            kind="grok_daily",
            identity="test-other-source",
            locator="虚构其他来源",
            category="report",
            title="虚构其他日报",
            body=raw,
            observed=t,
            published=t,
        )
        assert news.reconcile(db, sessions.OWNER, receipt, raw, t) == 1
        invisible = db.scalar(select(Article.id))
    assert not get(desk)["imported"] and not get(desk, q="第0075号")["rows"]
    error(desk.get(API + "paper/" + invisible), 404)
    post(desk, "mark", id=invisible, note="不允许越界", status=404)


def test_no_impersonation_cross_site_or_implicit_consent(desk):
    args = {"text": report(1, line(1))}
    for invalid in ({"owner_id": "second-user"}, {"confirm": 1}, {"confirm": False}):
        post(desk, "receive", status=422, **invalid, **args)
    error(desk.post(API + "receive", json=args), 422)
    for headers in ({"Origin": "https://example.org"}, {"X-Shizhi-Action": "0"}):
        error(desk.post(API + "receive", json={**args, "confirm": True}, headers=headers), 403)
    assert get(desk)["imported"] == 0
    error(desk.get(API + "paper/unknown"), 404)
    post(desk, "mark", id="unknown", status=404)
    post(desk, "toggle", id="unknown", enabled=False, pinned=False, revision=0, status=404)


def test_out_of_order_duplicate_receipt_and_recovery_with_101_items(root):
    first = report(1, *(line(i) for i in range(1, 102)))
    with trial(root) as c:
        login(c)
        last = post(c, "receive", text=report(3, line(103)))
        assert "1、2" in last["gap"]
        assert get(c, "paper/" + last["first"])["original"] == line(103)
        reply = post(c, "receive", text=first)
        assert reply["count"] == reply["unique"] == 101
        assert not reply["duplicate"] and reply["uncertain"] == 0 and "2" in reply["gap"]
        again = post(c, "receive", text=first)
        assert again["duplicate"] and again["gap"] == reply["gap"]
        assert get(c, area="公开回报")["total"] == 102
        with c.app.state.db() as db:
            assert db.scalar(select(func.count()).select_from(Entry)) == 2
            assert db.scalar(select(Entry.id).where(Entry.body == first))
        results = get(c, q="第0101号")
        assert results["total"] == 1
        item = results["rows"][0]
        assert "original" not in item
        detail = get(c, "paper/" + item["id"])
        assert detail["original"] == line(101)
        assert detail["date"] == DAY and detail["limit"] == "不含附图0101"
        assert detail["source"] == "paper.example.org" and detail["url"].endswith("/101")
        mark = post(c, "mark", id=item["id"], saved=True, decision="待验证", note="复核表头错位")
        toggle(c, 0)
    with trial(root) as c:
        login(c)
        feed = get(c, area="已收藏")
        assert feed["saved"] == feed["total"] == feed["plans"] == 1 and len(feed["gaps"]) == 1
        assert feed["rows"][0]["mark"] == mark
        assert get(c, q="复核表头错位")["rows"][0]["id"] == item["id"]
        post(c, "command", id=SKILL, revision=1, status=409)
        completed = post(c, "receive", text=report(2, line(102)))
        assert not completed["gap"]
        ids = []
        for offset in range(0, 103, 8):
            page = get(c, area="公开回报", offset=offset)
            assert page["total"] == page["imported"] == 103 and not page["gaps"]
            assert page["offset"] == offset and len(page["rows"]) == min(8, 103 - offset)
            ids.extend(r["id"] for r in page["rows"])
        assert len(set(ids)) == 103 and item["id"] in ids and last["first"] in ids
        assert not get(c, area="公开回报", offset=103)["rows"]
        assert get(c, "paper/" + last["first"])["original"] == line(103)


def test_same_title_and_url_still_link_to_the_right_evidence(desk):
    a = line(15)
    b = a.replace("不含附图0015", "仅适用虚构中文样本")
    result = post(desk, "receive", text=report(1, a, b, total=1))
    assert result["unique"] == 2
    clips = get(desk, area="公开回报")["rows"]
    assert {get(desk, "paper/" + clip["id"])["original"] for clip in clips} == {a, b}


def test_chinese_terms_are_searchable_inside_structured_facts(desk):
    a = line(15)
    b = line(16).replace("不含附图0016", "仅适用虚构中文样本")
    post(desk, "receive", text=report(1, a, b, total=1))
    hits = get(desk, area="公开回报", q="虚构中文样本")
    assert hits["total"] == 1
    assert get(desk, "paper/" + hits["rows"][0]["id"])["original"] == b


def test_gaps_are_independent_for_quick_and_in_depth_reports(desk):
    post(desk, "receive", text=report(1, line(1), total=2))
    post(desk, "receive", text=report(2, line(2), total=2, mode="深读"))
    feed = get(desk, area="公开回报")
    assert len(feed["gaps"]) == 2
    post(desk, "receive", text=report(1, line(1), total=2, mode="深读"))
    assert len(get(desk)["gaps"]) == 1
    post(desk, "receive", text=report(2, line(2), total=2))
    feed = get(desk, area="公开回报")
    assert feed["total"] == 2 and not feed["gaps"]


def test_notes_gaps_receipts_and_switches_are_per_owner(desk, monkeypatch):
    shared = get(desk)["rows"][0]["id"]
    clip = post(desk, "receive", text=report(2, line(8)))["first"]
    original = post(desk, "mark", id=shared, saved=True, note="首位读者的独立结论", decision="待验证")
    toggle(desk, 0)
    with monkeypatch.context() as other:
        # The desktop normally only issues sessions for one account. Give another synthetic account
        # its own real local session in this temporary database, through the same login gate.
        other.setattr(sessions, "OWNER", "unrelated-reader")
        error(desk.get(API + "feed"), 401)
        desk.cookies.clear()
        login(desk)
        feed = get(desk)
        assert not feed["imported"] and not feed["gaps"] and not feed["saved"]
        assert not get(desk, "paper/" + shared)["mark"]["note"]
        assert not get(desk, q="首位读者的独立结论")["rows"]
        error(desk.get(API + "paper/" + clip), 404)
        post(desk, "mark", id=clip, note="不允许跨用户写入", status=404)
        assert get(desk, "skills")["revision"] == 0
        assert "资料研究" in post(desk, "command", id=SKILL, revision=0)["route"]
        second = post(desk, "receive", text=report(2, line(8)))
        assert second["first"] != clip and not second["duplicate"]
        post(desk, "mark", id=shared, note="其他读者")
    desk.cookies.clear()
    login(desk)
    assert get(desk, "paper/" + shared)["mark"] == original
    assert get(desk, "skills")["revision"] == 1
    assert get(desk)["imported"] == 1 and get(desk)["gaps"]


def test_marks_have_optimistic_concurrency_and_correct_filters(desk):
    key = get(desk)["rows"][0]["id"]
    initial = post(desk, "mark", id=key, saved=True, decision="待验证", note="材料核对")
    stale = post(desk, "mark", id=key, version=0, note="旧窗口", status=409)
    assert stale["code"] == "stale_preview"
    assert get(desk, "paper/" + key)["mark"] == initial
    for area in ("待验证", "有摘记", "已收藏"):
        assert get(desk, area=area)["rows"][0]["id"] == key
    updated = post(desk, "mark", id=key, version=initial["version"], decision="已验证")
    assert updated["version"] == initial["version"] + 1
    assert get(desk, area="已验证")["total"] == 1
    assert not get(desk, area="有摘记")["rows"] and not get(desk, area="待验证")["rows"]
    assert get(desk)["saved"] == 0


def test_commands_obey_switches_version_and_public_only_scope(desk):
    catalog = get(desk, "skills")
    assert catalog["revision"] == 0 and len(catalog["rows"]) == 6
    pinned = toggle(desk, 0, skill="open-technology", enabled=True, pinned=True)
    assert pinned["rows"][0]["id"] == "open-technology"
    assert toggle(desk, 0, skill="open-technology", status=409)["code"] == "stale_preview"
    off = toggle(desk, 1, skill="open-technology", pinned=True)
    assert off["rows"][-1]["id"] == "open-technology" and not off["rows"][-1]["enabled"]
    cmd = {"id": "open-technology"}
    assert post(desk, "command", **cmd, revision=1, status=409)["code"] == "stale_preview"
    assert post(desk, "command", **cmd, revision=2, status=409)["code"] == "disabled"
    deep = post(
        desk, "command", id=SKILL, revision=2, clue="虚构公开表格", step="按线索深挖", mode="只看深读"
    )
    assert "资料研究" in deep["route"] and "虚构公开表格" in deep["text"]
    assert "虚构公开表格" not in post(desk, "command", id=SKILL, revision=2)["text"]
    for key, route in (("project-progress", "Orca"), ("research-recall", "拾知本机")):
        assert route in post(desk, "command", id=key, revision=2)["route"]
        assert (
            post(desk, "command", id=key, revision=2, clue="公开资料", status=400)["code"]
            == "local_only"
        )


def test_empty_sensitive_and_truncated_input_leave_no_saved_records(desk):
    sensitive = "密码：虚构不可记录"
    key = get(desk)["rows"][0]["id"]
    for raw in (
        "",
        " " * 15,
        "普通聊天中不应保存这篇内容",
        report(1, line(1), sensitive),
        report(1, line(1), "【官方发布】"),
        report(1, line(1), total=0).replace("第1批/共0批", "第4批/共2批"),
        "文" * 120001,
    ):
        result = post(desk, "receive", text=raw, status=422)
        assert sensitive not in result["message"]
    assert post(desk, "mark", id=key, note=sensitive, status=400)["code"] == "private"
    assert not get(desk, "paper/" + key)["mark"]["note"]
    for clue in ("", "   ", sensitive, "多行\n命令"):
        problem = post(desk, "command", id=SKILL, revision=0, step="补齐缺口", clue=clue, status=400)
        assert problem["code"] in ("private", "empty")
    post(desk, "mark", id="", status=422)
    assert get(desk)["imported"] == 0
    with desk.app.state.db() as db:
        assert not db.scalar(select(Entry.id))


def test_sensitive_field_after_a_column_separator_is_not_stored(desk):
    raw = report(1, line(1).replace("图表新体验", "密码：虚构不可记录"))
    result = post(desk, "receive", text=raw, status=422)
    assert "虚构不可记录" not in result["message"]
    assert get(desk)["imported"] == 0 and not get(desk)["gaps"]

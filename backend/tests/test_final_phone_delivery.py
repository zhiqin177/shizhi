"""Scope/transport seam. No sockets, key material, paired device or model."""

import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from library_support import call, consent
from sqlalchemy import select
from test_final_device_policy import (
    CARD,
    NOTE,
    NOW,
    PRIVATE,
    A,
    B,
    approve,
    desktop,
    draft,
    enable,
    populate,
    progress,
    route,
)
from test_final_news_original import receive

from app.core.config import OWNER
from app.core.errors import AppError
from app.models.briefs import Phone
from app.models.insights import Article
from app.models.library import Entry, Origin, Source
from app.models.phone_scope import PhoneScope
from app.reader import reader_app
from app.repositories.owned import writing
from app.schemas.briefs import Command
from app.schemas.library import Decision
from app.services import phone_copies, phones

FIRST = "同一音频的转写支持回跳原句"
TEXT = "只需点击字幕就能重新播放这一句话。\n这段演示使用虚构录音。"
TAIL = "这句位于原本获准的摘录之外，不能发送到手机。"
GAP = "只有一句摘要的资讯"
LONG = "虚构专题发布完整图书目录"
FINISH = "末段校对标记：以下一版的正式目录为准。"
LONG_TEXT = "\n".join(
    [
        "这是公开图书目录的虚构资讯。每一页都给出了准确的版本号。",
        *[
            f"第{i}册列出独立校对的记录。纸质目录与电子版可相互对照，注释也按照页码归档。"
            for i in range(1, 20)
        ],
        FINISH,
    ]
)
BODY = (
    "# 虚构晚间资讯\n\n1. **"
    + FIRST
    + "**\n   - 发布时间：2026-12-27 16:19\n"
    + "".join("   - " + x + "\n" for x in TEXT.splitlines())
    + "   - 来源：https://public.example/voice\n\n"
    + "2. **"
    + GAP
    + "**\n   - 发布时间：2026-12-27 16:17\n   - 摘要：这里仅有摘要。\n\n"
    + "3. **虚构公开发布的长资讯**\n   - 发布时间：2026-12-27 16:16\n   - "
    + "这里说明试用范围。" * 46
    + TAIL
    + "\n\n4. **"
    + LONG
    + "**\n   - 发布时间：2026-12-27 16:20\n"
    + "".join("   - " + part + "\n" for part in LONG_TEXT.splitlines())
)


@pytest.fixture
def device_lab(tmp_path, monkeypatch):
    with desktop(tmp_path) as t:
        populate(t)
        receive(t, BODY, ref="authorized-copies")
        placeholder = object()

        # Replace only the sealed envelope boundary with a test-only token.
        # All policy queries (including the final race check) are production code.
        def unseal(key, sealed):
            assert key in (A, B) and sealed is None
            return placeholder

        def parse(opaque, request):
            assert opaque is placeholder
            return request.input

        def reply(key, opaque, data, iv):
            assert opaque is placeholder
            if t.on_response:
                op, t.on_response = t.on_response, None
                op()
            return json.loads(data)

        monkeypatch.setattr(phones, "command", parse)
        monkeypatch.setattr(phones, "encrypted_response", reply)
        t.on_response = None
        endpoint = SimpleNamespace(vault=SimpleNamespace(open=unseal))

        def send(operation, key=A, features=True, news_format=True, **fields):
            request = SimpleNamespace(
                id=key, input=Command(operation=operation, **fields), iv="fixture"
            )
            return phones.reader_request(
                t.state.db,
                endpoint,
                request,
                lambda: NOW,
                advertise=features and operation == "status",
                news_format=news_format and operation == "status",
            )

        t.send = send
        t.placeholder_vault = endpoint.vault
        yield t


def denied(op):
    with pytest.raises(AppError) as caught:
        op()
    assert caught.value.status == 401


def prepare_copy(t, key=A, title=LONG):
    with writing(t.state.db) as db:
        article = db.scalars(select(Article).filter_by(title=title, owner_id=OWNER)).one()
        version = db.get(PhoneScope, key).version
        data = dict(article_id=article.id, article_version=article.version, version=version)
        check = phone_copies.preview(db, OWNER, key, phone_copies.PreviewRequest(**data))
        assert check.title == title and check.text == LONG_TEXT
    return phone_copies.ConfirmRequest(**data, confirm=True, preview_id=check.preview_id)


def confirm_copy(t, decision, key=A):
    with writing(t.state.db) as db:
        return phone_copies.approve(db, OWNER, key, decision)


def test_project_consent_wire_fallback_and_approved_news(device_lab):
    t = device_lab
    assert t.send("status", features=False) == {"paired": True}
    status = t.send("status")
    assert status["capabilities"] == ["phone.feed.v1", "phone.projects.v1", "phone.news.v1"]
    assert t.send("status", news_format=False)["capabilities"] == ["phone.feed.v1", "phone.projects.v1"]
    assert t.send("projects")["items"] == []
    enable(t, A)
    approve(t, A, draft(t, A, t.entry, NOTE))
    saved = approve(t, A, progress(t, A))
    projects = t.send("projects")
    assert projects["items"] == [CARD] and t.send("projects", key=B)["items"] == []
    decision = prepare_copy(t)
    assert FINISH not in str(t.send("news"))
    confirm_copy(t, decision)
    news = t.send("news")
    assert FINISH not in str(t.send("news", key=B))
    feed = t.send("feed")
    assert news["schema_version"] == "phone.news.v1" and feed["schema_version"] == "phone.feed.v1"
    assert news["next_page"] == feed["next_page"] is None
    # Reserved .example destinations are carried by the legacy API but are
    # rejected by the reader's link contract. Account for both removals by
    # exact value and compare every other field, slot and ordering verbatim.
    expected = json.loads(json.dumps(feed["items"]))
    suppressed = []
    for slot in expected:
        record = slot["story"]
        if record.get("url"):
            suppressed.append(record["url"])
            record["url"] = ""
    assert sorted(suppressed) == ["https://public.example/voice", "https://test.example/one"]
    assert [{k: v for k, v in x.items() if k != "original"} for x in news["items"]] == expected
    indexed = {x["story"]["title"]: x for x in news["items"]}
    assert indexed[FIRST]["original"] == {
        "state": "available",
        "text": TEXT,
        "url": "",
        "source": "Grok Bot 日报",
        "position": None,
    }
    assert len(indexed[LONG]["story"]["excerpt"]) == 360
    assert indexed[LONG]["original"] == dict(
        state="available", text=LONG_TEXT, url="", source="Grok Bot 日报", position=None
    )
    assert FINISH not in str(feed) and FINISH not in str(t.send("read"))
    assert len(LONG_TEXT) > 700 and LONG_TEXT.count("\n") == 20 and LONG_TEXT.endswith(FINISH)
    assert indexed[GAP]["original"]["state"] == "missing"
    assert indexed["虚构公开发布的长资讯"]["original"]["state"] == "missing"
    assert not indexed[GAP]["original"]["text"]
    assert "original" not in indexed["研究摘要"]
    assert indexed["研究摘要"]["story"]["excerpt"] == NOTE
    for hidden in (
        TAIL,
        PRIVATE,
        "虚构晚间资讯",
        "人工资料",
        "origin_id",
        "report_id",
        "edition_id",
        "私有样本计划",
        "/api/",
    ):
        assert hidden not in json.dumps(news, ensure_ascii=False)
    with writing(t.state.db) as db:
        phone_copies.withdraw(
            db,
            OWNER,
            A,
            decision.article_id,
            Decision(version=db.get(PhoneScope, A).version, confirm=True),
        )
    assert FINISH not in str(t.send("news"))
    saved = call(t, route(A) + "/progress")
    call(t, route(A) + "/summaries/" + saved["items"][0]["id"], "DELETE", **consent(saved))
    empty = t.send("projects")
    assert empty["items"] == []
    enable(t, A, news=False, research=False, projects=False)
    assert t.send("feed")["items"] == []
    denied(lambda: t.send("news"))
    assert "phone.news.v1" not in t.send("status")["capabilities"]
    # Synthetic legacy device retains its own issue, including its prior
    # action items. It never gains a continuous-reading capability by upgrade.
    with writing(t.state.db) as db:
        db.get(PhoneScope, B).legacy = True
    old = t.send("status", key=B)
    assert old == {"paired": True}
    old_read = t.send("read", key=B)
    assert old_read["actions"] and any(v["name"] == "私有样本计划" for v in old_read["actions"])
    assert all("stated_time" not in row for row in old_read["news"])
    assert not t.send("projects", key=B)["items"]
    denied(lambda: t.send("feed", key=B))
    denied(lambda: t.send("news", key=B))
    # This opt-in, exclusive fixture export contains fake UI data only.
    if target := os.environ.get("SHIZHI_FICTIONAL_PHONE_CONTRACT"):
        path = Path(target)
        assert path.is_absolute() and path.parent.resolve() == Path(tempfile.gettempdir()).resolve()
        assert path.name.startswith("phone-contract-") and path.suffix == ".json"
        contract = {
            "fixture": "shizhi.phone.synthetic.v1",
            "status": status,
            "news": news,
            "feed": feed,
            "projects": projects,
            "empty": empty,
            "legacyStatus": old,
            "legacyRead": old_read,
        }
        with path.open("x", encoding="utf-8") as out:
            json.dump(contract, out, ensure_ascii=False)


@pytest.mark.parametrize("action", ["revoke", "shrink"])
def test_late_news_reply_rechecks_scope(device_lab, action):
    t = device_lab

    def shrink():
        if action == "revoke":
            phones.revoke(t.state.db, OWNER, A)
        else:
            enable(t, A, news=False, research=False, projects=False)

    t.on_response = shrink
    denied(lambda: t.send("news"))
    assert t.on_response is None
    assert t.send("news", key=B)["items"]


def test_removed_daily_origin_cannot_be_replaced_by_personal_edit(device_lab):
    t = device_lab
    assert FIRST in str(t.send("news"))
    with writing(t.state.db) as db:
        row = db.scalar(select(Entry).where(Entry.body == BODY))
        row.edits = {"body": "虚构的个人改写，不可发送到手机。"}
        row.touch()
    assert "个人改写" not in str(t.send("news"))
    assert FIRST not in str(t.send("news"))


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://public.example.org/voice", "https://public.example.org/voice"),
        ("https://public.example.org/voice?", ""),
    ],
)
def test_allowed_public_link_is_retained_with_original(device_lab, url, expected):
    t = device_lab
    body = BODY.replace(FIRST, "第二份可核对的资讯").replace("https://public.example/voice", url)
    receive(t, body, ref="public-link")
    item = next(x for x in t.send("news")["items"] if x["story"]["title"] == "第二份可核对的资讯")
    assert item["story"]["url"] == expected
    assert item["original"] == {
        "text": TEXT,
        "source": "Grok Bot 日报",
        "state": "available",
        "url": expected,
        "position": None,
    }


def test_original_owner_preview_is_current_device_bound_and_revocable(device_lab):
    t = device_lab
    first = prepare_copy(t)
    for key, choice in [(B, first), (A, first.model_copy(update={"preview_id": "0" * 64}))]:
        with pytest.raises(AppError) as error:
            confirm_copy(t, choice, key)
        assert error.value.status == 409
    assert FINISH not in str(t.send("news"))
    confirm_copy(t, first)
    assert FINISH in str(t.send("news"))
    with pytest.raises(AppError) as stale:
        confirm_copy(t, first)
    assert stale.value.status == 409
    enable(t, A, news=False)
    denied(lambda: t.send("news"))
    enable(t, A, news=True)
    assert FINISH not in str(t.send("news"))
    assert FINISH not in str(t.send("news", key=B))


@pytest.mark.parametrize("event", ["remove", "source", "revoke", "revision", "shrink"])
def test_full_text_cannot_leave_after_owner_withdrawal_or_source_change(device_lab, event):
    t = device_lab
    approval = prepare_copy(t)
    version = confirm_copy(t, approval)
    assert FINISH in str(t.send("news"))

    def interrupt():
        if event == "revoke":
            phones.revoke(t.state.db, OWNER, A)
        elif event == "shrink":
            enable(t, A, news=False)
        else:
            with writing(t.state.db) as db:
                if event == "remove":
                    phone_copies.withdraw(
                        db, OWNER, A, approval.article_id, Decision(version=version, confirm=True)
                    )
                else:
                    receipt = db.scalars(select(Entry).filter_by(owner_id=OWNER, body=BODY)).one()
                    if event == "source":
                        receipt.edits = {"body": "虚构的私人修订，不能投递。"}
                    receipt.touch()

    t.on_response = interrupt
    if event in ("revoke", "shrink"):
        denied(lambda: t.send("news"))
    else:
        # Discard the entire pending payload. The active device is still
        # allowed a new snapshot, never the formerly approved bytes.
        with pytest.raises(AppError) as caught:
            t.send("news")
        assert (caught.value.status, caught.value.code) == (409, "projection_changed")
        assert FINISH not in caught.value.message and LONG not in caught.value.message
        assert "phone.news.v1" in t.send("status")["capabilities"]
        assert FINISH not in str(t.send("news"))
    assert FINISH not in str(t.send("news", key=B))


@pytest.mark.parametrize("event", ["expire", "revoke", "disable_news", "other_scope"])
def test_late_change_to_the_device_is_still_a_denial(device_lab, event):
    t = device_lab
    confirm_copy(t, prepare_copy(t))
    assert FINISH in str(t.send("news"))

    def interrupt():
        if event == "expire":
            with writing(t.state.db) as db:
                db.get(Phone, A).expires_at = NOW
        elif event == "revoke":
            phones.revoke(t.state.db, OWNER, A)
        elif event == "other_scope":
            enable(t, A, research=False)
        else:
            enable(t, A, news=False)

    t.on_response = interrupt
    with pytest.raises(AppError) as caught:
        t.send("news")
    assert (caught.value.status, caught.value.code) == (401, "reader_denied")
    assert t.on_response is None
    if event != "other_scope":
        denied(lambda: t.send("news"))
    assert FINISH not in str(t.send("news", key=B))


@pytest.mark.parametrize("withdraw", [True, False])
def test_http_late_news_never_returns_an_invalidated_payload(device_lab, monkeypatch, withdraw):
    """Use a synthetic request envelope and an in-process ASGI app. No real device or keys."""
    t = device_lab
    approval = prepare_copy(t)
    version = confirm_copy(t, approval)
    origin = "http://localhost:49385"
    endpoint = SimpleNamespace(vault=t.placeholder_vault, mode="preview", origin=origin)
    wrapped = phones.encrypted_response
    packet = {"id": A, "iv": "x" * 16, "encrypted": "x" * 28}

    def intercept(key, opaque, data, iv):
        assert key == A and FINISH in data.decode()
        if withdraw:
            with writing(t.state.db) as db:
                phone_copies.withdraw(
                    db, OWNER, A, approval.article_id, Decision(version=version, confirm=True)
                )
        else:
            phones.revoke(t.state.db, OWNER, A)
        return packet

    def read(_opaque, request):
        assert request.id == A
        return Command(operation="news")

    with monkeypatch.context() as patch:
        patch.setattr(phones, "command", read)
        patch.setattr(phones, "encrypted_response", intercept)
        app = reader_app(t.state.db, endpoint, lambda: NOW)
        with TestClient(app, base_url=origin, client=("127.0.0.1", 40010)) as wire:
            response = wire.post(
                "/api/v1/reading", json=packet, headers={"origin": origin, "x-shizhi-action": "1"}
            )
        expected = (409, "projection_changed") if withdraw else (401, "reader_denied")
        assert (response.status_code, response.json()["error"]["code"]) == expected
        assert response.headers["cache-control"] == "no-store"
        assert set(response.json()) == {"error"}
        assert set(response.json()["error"]) == {"code", "message"}
        assert not any(value in response.text for value in (LONG, FINISH, PRIVATE, A, "encrypted"))
    assert phones.encrypted_response is wrapped
    if withdraw:
        assert FINISH not in str(t.send("news"))
    else:
        denied(lambda: t.send("status"))


@pytest.mark.parametrize("kind", ["grok_file", "grok_folder"])
def test_file_delivery_does_not_name_a_publisher_or_expose_the_device_path(device_lab, kind):
    t = device_lab
    old = t.send("feed")
    before = t.send("news")
    with writing(t.state.db) as db:
        source = db.scalars(
            select(Source)
            .join(Origin, Origin.source_id == Source.id)
            .join(Entry, Origin.entry_id == Entry.id)
            .where(Entry.owner_id == OWNER, Entry.body == BODY)
        ).one()
        source.kind = kind
        source.label = "虚构资料位置与账号"
    fresh = t.send("news")
    assert old == t.send("feed")
    assert len(before["items"]) == len(fresh["items"])
    row = next(x for x in fresh["items"] if x["story"]["title"] == FIRST)
    assert row["story"]["source"] == row["original"]["source"] == "每日资讯"
    assert row["original"]["text"] == TEXT
    assert not any(w in str(row) for w in ("Grok", kind, "位置", "账号", "文件"))
    assert TAIL not in str(fresh) and FINISH not in str(fresh)


def test_cannot_approve_ambiguous_or_private_content(device_lab):
    t = device_lab
    receive(t, BODY.replace(FINISH, "一处与首份资讯不同的末段。"), ref="conflicting-tail")
    news = t.send("news")
    assert (
        next(it for it in news["items"] if it["story"]["title"] == LONG)["original"]["state"]
        == "ambiguous"
    )
    with pytest.raises(AppError) as exc:
        prepare_copy(t)
    assert exc.value.status == 409
    assert FINISH not in str(news)


def test_original_tied_packet_repeated_in_one_store(tmp_path):
    """Preserve the exact initial equal-time fixture independently of the preview build."""
    import re
    from hashlib import sha256

    raw = re.sub(r"   - 发布时间：2026-12-27 16:(?:16|17|19|20)\n", "", BODY)
    assert raw != BODY and "发布时间" not in raw
    refs = {}

    def collect(t):
        with phones.snapshot(t.state.db) as db:
            phone = db.get(phones.Phone, A)
            titles = [LONG, FIRST, GAP, "虚构公开发布的长资讯"]
            rows = list(
                db.scalars(select(Article).where(Article.title.in_(titles)).order_by(Article.id))
            )
            assert len(rows) == 4 and len({row.published_at for row in rows}) == 1
            assert not refs or refs == {row.title: row.id for row in rows}
            refs.update({row.title: row.id for row in rows})
            result = {}
            for op in ["read", "news", "feed"]:
                wire, _ = phones._authorized_payload(db, phone, Command(operation=op), NOW)
                data = json.loads(wire)
                names = [
                    story["title"]
                    for story in (
                        data["news"] if op == "read" else [it["story"] for it in data["items"]]
                    )
                ]
                assert [title for title in names if title in titles] == list(refs)
                assert (FINISH in wire.decode()) == (op == "news")
                assert TAIL not in wire.decode()
                result[op] = wire
            return result

    with desktop(tmp_path) as t:
        populate(t)
        receive(t, raw, ref="authorized-copies")
        confirm_copy(t, prepare_copy(t))
        expected = collect(t)
        for _ in range(3):
            assert collect(t) == expected
    with desktop(tmp_path) as reopened:
        assert collect(reopened) == expected
    print(
        json.dumps(
            {
                "original_same_second": 4,
                "reads": 5,
                "reopen": True,
                "export": {k: sha256(v).hexdigest() for k, v in expected.items()},
            }
        )
    )

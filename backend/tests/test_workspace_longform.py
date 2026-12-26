"""Pasted public text only. Local ASGI requests, separate temporary trial databases."""

import re

import pytest
from sqlalchemy import select
from test_workspace import error, login
from test_workspace_desk import API, get, post, trial

from app.core.errors import AppError
from app.repositories import sessions
from workspace_trial import longform
from workspace_trial.desk import ReadingMark

URL = "https://example.org/research/paper"
TITLE = "怎样核对长文里的判断"
SAMPLE = {"title": TITLE, "url": URL, "text": "本文第一句。第二句只补充条件。\n\n核对图中的中文表头。"}


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    return tmp_path.resolve() / "longform-test"


@pytest.fixture
def reader(isolated):
    with trial(isolated) as client:
        login(client)
        yield client


def test_blog_endpoints_require_session_and_explicit_consent(isolated):
    key = "blog-" + "0" * 32
    with trial(isolated) as client:
        post(client, "blog", status=401, **SAMPLE)
        error(client.get(API + "blog/" + key), 401)
        post(client, f"blog/{key}/place", status=401, page=0)
        login(client)
        error(client.post(API + "blog", json=SAMPLE), 422)
        for patch in ({"confirm": 1}, {"confirm": False}, {"owner_id": "other"}):
            post(client, "blog", status=422, **SAMPLE, **patch)
        error(
            client.post(
                API + "blog",
                headers={"Origin": "https://example.org"},
                json={"confirm": True, **SAMPLE},
            ),
            403,
        )
        assert get(client, area="博客文章")["total"] == 0


@pytest.mark.parametrize(
    "patch",
    [
        {"title": "   "},
        {"text": "\r\n\t "},
        {"url": "http://example.org/some"},
        {"url": "https://127.0.0.1/"},
        {"url": "https://internal.local/doc"},
        {"url": "https://user@example.org/path"},
        {"url": "https://example.org/path?token=private-example"},
        {"title": "测试\n密钥：private-example"},
        {"text": "这是虚构正文。\n密码：private-example"},
        {"text": "不应保留的控制符\x00文本"},
        {"text": "字" * 120001},
    ],
)
def test_bad_input_is_not_persisted_or_echoed(reader, patch):
    detail = post(reader, "blog", status=422, **{**SAMPLE, **patch})
    assert "private-example" not in str(detail)
    assert get(reader, area="博客文章")["total"] == 0


def test_full_length_round_trip_preserves_whitespace_and_long_paragraph(reader):
    intro = "  第一段第一句。第一段第二句。\r\n\r\n"
    tail = "\n\n最后才提到的例外条件  \t\r\n"
    text = intro + "📊" * (120000 - len(intro + tail)) + tail
    key = post(reader, "blog", title=TITLE, text=text, url=URL)["id"]
    assert re.fullmatch(r"blog-[a-f0-9]{32}", key)
    path = f"blog/{key}"
    one = get(reader, path)
    assert one["chars"] == 120000 and one["pages"] > 1
    assert one["title"] == TITLE and one["url"] == URL and one["source"] == "example.org"
    pages = [get(reader, path, page=n) for n in range(one["pages"])]
    assert all(0 < len(view["body"]) <= 2200 and view["page"] == n for n, view in enumerate(pages))
    assert "".join(view["body"] for view in pages) == text
    assert get(reader, path)["page"] == 0
    rows = get(reader, area="博客文章", q="最后才提到的例外条件")["rows"]
    assert [item["id"] for item in rows] == [key]
    assert rows[0]["scan"] == "第一段第一句。"
    assert rows[0]["date"] == "本机收录" and "120000" in rows[0]["quality"]
    assert "最后才提到的例外条件" not in str(get(reader, "paper/" + key))
    for bad in (-1, one["pages"]):
        error(reader.get(API + path, params={"page": bad}), 422)
        post(reader, path + "/place", page=bad, status=422)
    for bad in ("1", 1.0, True):
        post(reader, path + "/place", page=bad, status=422)
    post(reader, path + "/place", page=1, confirm=False, status=422)
    assert get(reader, path)["page"] == 0


def test_pages_marks_and_revisions_are_independent_and_survive_restart(isolated):
    paragraph = "读到这里。" * 330 + "\r\n\r\n"
    text = paragraph + "修订前。" * 400
    with trial(isolated) as client:
        login(client)
        result = post(client, "blog", title=TITLE, text=text, url=URL)
        key = result["id"]
        assert not result["duplicate"]
        assert get(client, "blog/" + key)["body"] == paragraph
        assert post(client, f"blog/{key}/place", page=1) == {"page": 1}
        assert get(client, "blog/" + key, page=0)["page"] == 0
        assert get(client, "blog/" + key)["page"] == 1
        post(client, "mark", id=key, version=0, note="表头还需要复核", saved=True)
        updated = post(client, "blog", title=TITLE, text=text + "修订补充。", url=URL)
        assert updated["id"] != key and not updated["duplicate"]
        assert get(client, "blog/" + updated["id"])["page"] == 0
    with trial(isolated) as client:
        login(client)
        assert post(client, "blog", title=TITLE, text=text, url=URL) == {
            "id": key,
            "duplicate": True,
        }
        assert get(client, "blog/" + key)["body"] == text[len(paragraph) :]
        assert get(client, area="博客文章")["total"] == 2
        assert get(client, area="博客文章", q="修订补充")["total"] == 1
        for area in ("博客文章", "有摘记", "已收藏"):
            rows = get(client, area=area, q="表头还需要复核")["rows"]
            assert [item["id"] for item in rows] == [key]
            assert rows[0]["mark"]["saved"] and "读到第 2 页" in rows[0]["quality"]
        assert post(client, f"blog/{key}/place", page=0) == {"page": 0}
        assert get(client, "blog/" + key)["page"] == 0


def test_search_paging_and_all_read_paths_are_owner_scoped(reader):
    ids = set()
    for n in range(10):
        key = post(reader, "blog", title=f"虚构长文 {n}", text=f"实例第 {n} 天" + "文" * 220)["id"]
        ids.add(key)
    page = get(reader, area="博客文章")
    assert page["total"] == 10
    more = get(reader, area="博客文章", offset=len(page["rows"]))
    assert {r["id"] for r in [*page["rows"], *more["rows"]]} == ids
    assert get(reader, area="博客文章", q="%")["total"] == 0
    assert page["rows"][0]["scan"].endswith("…")
    assert get(reader, "blog/" + key)["url"] == ""
    with reader.app.state.db.begin() as db:
        other = longform.Blog(
            owner_id="another-owner",
            title="不应被显示",
            text="不应显示",
            url="",
            fingerprint="test-other",
            ends=[4],
            lead="不应显示",
        )
        db.add(other)
        db.flush()
        other_id = "blog-" + other.id
        all_subjects = select(ReadingMark.subject)
        assert longform.shelf(db, sessions.OWNER, "不应被显示", 0, 8, all_subjects) == (0, [])
        with pytest.raises(AppError) as denied:
            longform.find(db, sessions.OWNER, other_id)
        assert denied.value.status == 404
    assert get(reader, area="博客文章", q="不应被显示")["total"] == 0
    for path in ("paper/", "blog/"):
        error(reader.get(API + path + other_id), 404)
    post(reader, f"blog/{other_id}/place", page=0, status=404)
    post(reader, "mark", id=other_id, note="禁止写入", status=404)


def test_preview_skips_repeated_heading_and_keeps_the_next_lines_only_in_the_excerpt(reader):
    text = "# " + TITLE + "\n\n试读。\n这里是开头的场景。\n\n" + "中段" * 230 + "结尾照旧。"
    item = post(reader, "blog", title=TITLE, text=text)
    row = get(reader, area="博客文章")["rows"][0]
    assert row["lead"].startswith("试读。 这里是开头的场景。")
    assert TITLE not in row["lead"] and "结尾" not in row["lead"]
    assert get(reader, "blog/" + item["id"])["body"] == text

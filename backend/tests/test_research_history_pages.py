"""Only the app's normal consent API, with a fictional scanner and a temporary SQLite source."""

import json
import sqlite3
from contextlib import closing

import pytest
from library_support import call, consent, launch, sync, wait, write_export
from test_app_discovery import allow, choice, connect, sandbox, signed
from test_research_pages import weak_rows

from app.tools import histories


@pytest.fixture
def discovered(paths, tmp_path, monkeypatch):
    def only_fixture(kind):
        assert kind == "qwen_history"
        return tmp_path / "qwen.sqlite"

    monkeypatch.setattr(histories, "location", only_fixture)
    with signed(sandbox(paths, lambda _: ({"kimi": "Kimi", "qwen": "Qwen"}, False))) as user:
        allow(user)
        yield user


def open_grant(user, selection):
    source = connect(user, selection, automatic=False)["sources"][0]
    first = wait(user, source["recent"])
    return source, first


def test_generic_anonymous_no_revival_after_extra_tool_row(discovered, tmp_path):
    path = write_export(tmp_path / "weak.json", weak_rows("甲砂证据。"))
    source, first = open_grant(discovered, choice(path))
    assert first["stats"]["added"] == 1
    item = call(discovered, "library")["items"][0]
    call(discovered, "library/" + item["id"], "DELETE", **consent(item))
    write_export(path, weak_rows("甲砂证据。", padding=1))
    stats = sync(discovered, source)
    assert stats["removed"] == 1 and call(discovered, "library")["total"] == 0


def test_generic_tool_rows_do_not_lose_the_last_answer(discovered, tmp_path):
    rows = weak_rows("首端证据可查。")
    rows += [{"role": "tool", "text": "discarded data"}] * 29997
    rows += weak_rows("尾端证据可查。")
    assert len(rows) == 30001
    path = write_export(tmp_path / "full.json", rows)
    source, first = open_grant(discovered, choice(path))
    hits = [call(discovered, "library", q=term)["total"] for term in ("首端证据", "尾端证据")]
    second = wait(discovered, launch(discovered, source))
    print(
        "ai_file",
        path.stat().st_size,
        first["state"],
        first["stats"]["missing"],
        hits,
        second["stats"]["checked"],
    )
    assert hits == [1, 1]
    assert first["state"] == second["state"] == "done"
    assert first["stats"]["missing"] == second["stats"]["checked"] == 0
    assert call(discovered, "library")["total"] == 2


def index(path, count):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE chats(id TEXT,deleted_at INTEGER);
            INSERT INTO chats VALUES ('allowed',NULL),('trash',1);
            CREATE TABLE messages(id TEXT,sub_chat_id TEXT,chat_id TEXT,sequence INTEGER,
                role TEXT,parts TEXT,created_at INTEGER,updated_at INTEGER);
        """)

        def add(seq, role, text, chat="allowed", sub="s"):
            body = json.dumps([{"type": "text", "text": text}])
            db.execute(
                "INSERT INTO messages VALUES(?,?,?,?,?,?,?,?)",
                (f"row-{seq}", sub, chat, seq, role, body, 1730000000 + seq, 1730000000 + seq),
            )

        for i in range(count):
            add(2 * i, "user", f"样品{i:04}哪种耐热？")
            add(2 * i + 1, "assistant", f"陶土批号{i:04}的虚构证据。")
        add(2 * count, "user", "什么是废纸篓问题？", "trash")
        add(2 * count + 1, "tool", "什么是工具行？")
    return path


def test_existing_qwen_native_grant_is_paged_and_read_only(discovered, tmp_path):
    path = index(tmp_path / "qwen.sqlite", 1501)
    original = path.read_bytes()
    source, first = open_grant(discovered, "qwen")
    again = wait(discovered, launch(discovered, source))
    hits = [call(discovered, "library", q=f"陶土批号{i:04}")["total"] for i in (0, 1499, 1500)]
    print("qwen", first["state"], first["stats"]["added"], hits, again["stats"]["checked"])
    assert hits == [1, 1, 1]
    assert first["state"] == again["state"] == "done"
    assert first["stats"]["added"] == call(discovered, "library")["total"] == 1501
    assert not call(discovered, "library", missing=True)["total"]
    assert not call(discovered, "library", q="废纸篓")["total"]
    assert not call(discovered, "library", q="工具行")["total"]
    assert again["stats"]["checked"] == 0 and path.read_bytes() == original


def test_qwen_legacy_checkpoint_and_odd_sql_window(discovered, tmp_path, monkeypatch):
    from app.models.library import Source
    from app.repositories.owned import writing
    from app.services.research import digest

    path = index(tmp_path / "qwen.sqlite", 3)
    monkeypatch.setattr(histories, "QWEN_PAGE", 3)
    source, first = open_grant(discovered, "qwen")
    assert first["stats"]["added"] == 3
    with closing(sqlite3.connect(path)) as db, db:
        for i, role in enumerate(("user", "assistant")):
            text = ("哪种新石耐磨？", "新石结果可查。")[i]
            db.execute(
                "INSERT INTO messages VALUES(?,?,?,?,?,?,?,?)",
                (
                    "new" + str(i),
                    "s",
                    "allowed",
                    i - 2,
                    role,
                    json.dumps([{"type": "text", "text": text}]),
                    1729999990 + i,
                    1729999990 + i,
                ),
            )
    key = digest("qwen", "allowed", "s")
    with writing(discovered.state.db) as db:
        old = db.get(Source, source["id"])
        old.checkpoint = {key: digest(key, 8, 5, "1730000005"), "gaps": {key: ["incomplete"]}}
    stats = sync(discovered, source)
    assert stats["added"] == 1 and stats["duplicates"] == 3
    assert call(discovered, "library", q="新石结果")["total"] == 1
    assert sync(discovered, source)["checked"] == 0


def test_generic_legacy_incomplete_can_fill_answer_on_unchanged_file(discovered, tmp_path):
    from app.models.library import Source
    from app.repositories.owned import writing
    from app.services.research import digest
    from app.tools.conversations import signature

    path = write_export(tmp_path / "old.json", weak_rows("迟到补答。")[:1])
    source, first = open_grant(discovered, choice(path))
    assert first["stats"]["missing"] == 1
    initial = call(discovered, "library")["items"][0]
    write_export(path, weak_rows("迟到补答。"))
    key = digest(path.name)
    with writing(discovered.state.db) as db:
        old = db.get(Source, source["id"])
        old.checkpoint = {key: signature(path)[0], "gaps": {key: ["incomplete"]}}
    assert sync(discovered, source)["updated"] == 1
    assert call(discovered, "library", q="迟到补答")["items"][0]["id"] == initial["id"]
    assert sync(discovered, source)["checked"] == 0

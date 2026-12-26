"""Warm reads may reuse an exact content calculation, never the attribution decision."""

import sqlite3
from contextlib import closing

import pytest
from library_support import call, consent, upload

from app.repositories import database
from app.services.report_identity import report_digest

PREFIX = '冷杉｜雪峰🌲 "观测"\\测试\n' * 500
LOW = PREFIX + "读数为 5 mW。"
HIGH = PREFIX + "读数为 5 MW。"


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16le", "UTF-16be"])
def test_encoded_sql_digest_matches_the_writer_and_evicts_by_content(monkeypatch, encoding):
    calls = []

    def counted(text):
        calls.append(len(text))
        return report_digest(text)

    monkeypatch.setattr(database, "report_digest", counted)
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("PRAGMA encoding='" + encoding + "'")
        conn.execute("CREATE TABLE sample(body TEXT)")
        conn.execute("INSERT INTO sample VALUES (?)", (LOW,))
        name = conn.execute("PRAGMA encoding").fetchone()[0]
        check = database.report_checker(name, capacity=2)
        conn.create_function("check_report", 1, check, deterministic=True)
        for index, body in enumerate([LOW, LOW, HIGH, LOW, PREFIX, HIGH]):
            conn.execute("UPDATE sample SET body = ?", (body,))
            (value,) = conn.execute("SELECT check_report(CAST(body AS BLOB)) FROM sample").fetchone()
            assert value == report_digest(body)
            assert len(calls) == [1, 1, 2, 2, 3, 4][index]
        assert check(b"\xff") is None
        assert check(None) is None
        assert check("短记录") == report_digest("短记录")


def test_same_id_warm_filter_never_carries_forward_old_match(user):
    old = upload(user, "原版.md", "杉木甲组" * 1600 + "5 mW。")["entry"]
    url = "library/" + old["id"]

    def visible(n):
        page = call(user, "library", source="manual")
        assert page["total"] == n
        if n:
            assert page["items"][0]["id"] == old["id"]

    visible(1)
    custom = call(user, url, "PATCH", **consent(old), body=old["body"].replace("mW", "MW"))
    visible(0)
    visible(0)
    revised = upload(user, "原版.md", custom["body"])["entry"]
    assert revised["id"] == old["id"]
    visible(1)
    visible(1)
    call(user, url, "DELETE", **consent(revised))
    visible(0)

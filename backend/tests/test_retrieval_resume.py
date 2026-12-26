"""Resuming interrupted transfers differs from doing something while offline."""

import pytest
from test_library_retrieval import add, find, quote

from app.services.retrieval_segments import time_fits


def test_reconnected_transfer_is_evidence_of_resume(user):
    text = "浅湾断点续传实测，重新联网后从第六段接收。"
    add(user, "实测", text)
    add(user, "提纲", "浅湾断点续传访谈提纲，尚未实测。")
    got = find(user, "浅湾断网后怎样接着收？")
    assert got["status"] == "ok" and quote(user, got["items"][0]) == text


@pytest.mark.parametrize(
    "q,statement",
    [
        ("断网后能上传吗？", "断点续传，重新联网后才能上传。"),
        ("断网后怎样接着收？", "重新联网后从第一片接收。"),
        ("断网后如何继续下载？", "断点续传，重新联网前下载。"),
        ("断网前怎么接着收？", "断点续传，重新联网后从第三片接收。"),
        ("断网后怎么继续上传？", "断点续传，重新联网后从第三片接收。"),
        ("断网后怎样接着收？", "断点续传，重新联网后上传。"),
        ("断网后怎样接着收？", "不支持断点续传，重新联网后从第一片接收。"),
        ("断网后怎样接着收？", "计划做断点续传。另一个产品重新联网后接收。"),
        ("断网后怎样接着收？", "断点续传，重新联网后从头开始接收。"),
    ],
)
def test_reconnecting_is_not_a_general_substitute(q, statement):
    assert not time_fits(q, statement)

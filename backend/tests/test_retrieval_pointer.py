"""A pointer selects a document when two complete, named claims disagree."""

import pytest
from library_support import call, upload


def search(user, q, **scope):
    return call(user, "library/retrieve", "POST", q=q, **scope)


@pytest.mark.parametrize("suffix", ["玩法", "使用办法", "设备指南", "功能说明", "站点服务", "说明书"])
def test_explicit_edition_and_descriptive_heading(user, suffix):
    docs = []
    for n, (label, verb) in enumerate((("轻翼", "支持"), ("硬翼", "不支持"))):
        src = f"# 霁帆{label}{suffix}\n霁帆{label}版{verb}双线操控。"
        doc = upload(user, f"原件{n}.md", src)["entry"]
        docs.append(doc)
    q = "这版能双线操控吗？"
    choose = search(user, q, limit=1)
    assert choose["status"] == "clarify" and not choose["items"]
    assert {d["entry_id"] for d in choose["choices"]} == {d["id"] for d in docs}
    for d in docs:
        page = search(user, q, entry_id=d["id"], version=d["version"])
        assert page["status"] == "ok" and len(page["items"]) == 1 and page["items"][0]["id"] == d["id"]
    for q in ("各版本能双线操控吗？", "两版分别能双线操控吗？", "这两个版本都能双线操控吗？"):
        every = search(user, q)
        assert every["status"] == "ok" and not every["choices"] and len(every["items"]) == 2


@pytest.mark.parametrize(
    "tail",
    ["报告", "实验室", "旧稿", "与他款", "限会员", "改动前", "仅周六", "或其他", "试用期", "收费时"],
)
def test_weak_or_conditional_document_is_not_a_product_offer(user, tail):
    for j, (v, answer) in enumerate((("简练", "不支持"), ("写意", "支持"))):
        upload(user, f"对照{j}.md", f"# 泽兰{v}{tail}\n泽兰{v}版{answer}分层保存。")
    assert not search(user, "这版能分层保存吗？")["choices"]

"""The right names in the wrong roles cannot be used as answers."""

import pytest
from library_support import call, upload


@pytest.mark.parametrize(
    "q,source,opposite",
    (
        (
            "帮我查一下稻田合作社从竹溪苗圃采购的树苗单价是多少？",
            "稻田合作社从竹溪苗圃采购的树苗单价为 17 元。",
            "竹溪苗圃从稻田合作社采购的树苗单价为 29 元。",
        ),
        (
            "我想查查青禾社向远山社借了几台相机？",
            "青禾社向远山社借了八台相机。",
            "远山社向青禾社借了十台相机。",
        ),
        (
            "劳烦核对一下东岬港发往西原港的货轮几点启航？",
            "东岬港发往西原港的货轮上午八点启航。",
            "西原港发往东岬港的货轮下午五点启航。",
        ),
        (
            "我想知道柳石书院给晴岭小学捐了多少本绘本？",
            "柳石书院给晴岭小学捐了三十本绘本。",
            "晴岭小学给柳石书院捐了八十本绘本。",
        ),
    ),
)
def test_opposite_roles_never_supply_the_answer(user, q, source, opposite):
    upload(user, "反向.md", opposite)
    wrong = call(user, "library/retrieve", "POST", q=q)
    assert wrong["status"] != "ok"
    assert not any(x["quote"] for x in wrong["items"])
    doc = upload(user, "原件.md", source)["entry"]
    seen = call(user, "library/retrieve", "POST", q=q)
    assert seen["items"][0]["quote"] == source
    assert not any(x["quote"] == opposite for x in seen["items"])
    assert call(user, "library", q=q)["items"][0]["id"] == doc["id"]
    edition = doc["versions"][0]["id"]
    scoped = call(
        user,
        "library/retrieve",
        "POST",
        q=q,
        entry_id=doc["id"],
        version=doc["version"],
        edition_id=edition,
    )
    assert scoped["items"][0]["quote"] == source

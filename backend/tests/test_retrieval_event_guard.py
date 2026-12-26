"""An explicit conflict must not be served as an empty evidence card."""

import pytest
from library_support import call, upload


@pytest.mark.parametrize(
    "q,yes,no",
    [
        ("一路邮局取件前能改地址吗？", "一路邮局取件前可以改地址。", "一路邮局取件后可以改地址。"),
        ("海畔客栈入住以前停车收费吗？", "海畔客栈入住前停车收费。", "海畔客栈入住后停车收费。"),
        (
            "翠林影集注销账号以后照片还能保留几天吗？",
            "翠林影集注销账号后照片保留七天。",
            "翠林影集注销账号前照片保留八天。",
        ),
        ("海星客运结冰停运要几天", "海星客运结冰停运三天。", "海星客运结冰停运三小时。"),
    ],
)
def test_conflicting_event_and_unit_are_not_navigation_cards(user, q, yes, no):
    upload(user, "旧讯.md", no)
    assert call(user, "library/retrieve", "POST", q=q)["items"] == []
    assert call(user, "library", q=q)["items"] == []
    entry = upload(user, "规定.md", yes)["entry"]
    page = call(user, "library/retrieve", "POST", q=q)
    assert [hit["id"] for hit in page["items"]] == [entry["id"]]
    assert page["items"][0]["quote"] == yes
    assert [row["id"] for row in call(user, "library", q=q)["items"]] == [entry["id"]]


@pytest.mark.parametrize("condition", ["注销账号", "退出账号"])
def test_event_action_not_replaced_by_object_name(condition):
    from app.services.retrieval_segments import time_fits

    for verb in ["注销账号", "退出账号"]:
        assert time_fits(f"云台{condition}以后日记保留几天", f"云台{verb}后日记保留三天。") == (
            condition == verb
        )

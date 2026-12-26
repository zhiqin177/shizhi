"""Event conditions must not silently select a different edition."""

import pytest
from library_support import call, upload


@pytest.mark.parametrize(
    "question, target, decoy",
    (
        ("翠云剧院开演之前的退票规定", "翠云剧院开场前可以退票。", "翠云剧院开场后不可以退票。"),
        ("明石剧院开演之前能退票吗", "明石剧院开场前可以退票。", "明石剧院开场后不可以退票。"),
        ("红枫剧院开场以前的退票政策", "红枫剧院开演前不能退票。", "红枫剧院开演后可以退票。"),
        ("长滨旅店入住以前能寄存行李吗", "长滨旅店入住前可寄存行李。", "长滨旅店入住后可寄存行李。"),
        ("雨帆博物馆周日能去吗？", "雨帆博物馆星期天闭馆。", "雨帆博物馆周日休息区可以使用。"),
        ("柚木医院问诊需要几天", "柚木医院问诊需要三天。", "柚木医院问诊需要三小时。"),
        ("晴柠会员一个月多少钱", "晴柠会员每月20元。", "晴柠会员每年20元。"),
        ("灰草试验历时多久", "灰草试验历时五天。", "灰草试验共支付五万元。"),
    ),
)
def test_process_query_uses_current_evidence(user, question, target, decoy):
    upload(user, "干扰.md", decoy)
    wrong = call(user, "library/retrieve", "POST", q=question)
    assert wrong["status"] in ("empty", "no_evidence")
    assert not [h for h in wrong["items"] if h["quote"]]
    entry = upload(user, "适用.md", target)["entry"]
    out = call(user, "library/retrieve", "POST", q=question)
    assert out["intent"] == "fact"
    assert [hit["quote"] for hit in out["items"] if hit["quote"]] == [target]
    assert out["items"][0]["id"] == entry["id"]
    assert call(user, "library", q=question)["items"][0]["id"] == entry["id"]


@pytest.mark.parametrize(
    "query",
    ["云木会员以前的费用", "云木会员上次的费用", "云木会员原先的费用", "翠云剧院上一版的退票规定"],
)
def test_real_edition_selection_stays_historical(user, query):
    upload(user, "云木会员.txt", "云木会员费用为18元。")
    result = call(user, "library/retrieve", "POST", q=query)
    assert result["intent"] == "history"
    assert not result["items"]
    assert result["status"] == ("no_evidence" if query.startswith("云木") else "empty")


@pytest.mark.parametrize(
    "question,target,wrong",
    (
        (
            "想确认一下花叶农场的丝瓜种子能存几个月？",
            "花叶农场的丝瓜种子能存六个月。",
            "花叶农场的西瓜种子能存四个月。",
        ),
        (
            "可否帮忙找找蓝林实验室的烘箱校准周期是多久？",
            "蓝林实验室的烘箱校准周期为九个月。",
            "蓝林实验室的烘箱更换周期为三个月。",
        ),
        (
            "白桦球队的训练馆在哪一层来着？",
            "白桦球队的训练馆在五层。",
            "白桦球队的训练馆器材库在地下一层。",
        ),
        ("我想确认下蓝桥库房节假日能不能收货？", "蓝桥库房节假日不收货。", "蓝桥库房节假日不发货。"),
        (
            "麻烦确认下橙湾旅店的宠物押金是多少钱？",
            "橙湾旅店的宠物押金为 120 元。",
            "橙湾旅店的餐费为 150 元。",
        ),
        (
            "我想确认一下云杉车行换胎之前要先检查什么？",
            "云杉车行换胎前先检查轮毂。",
            "云杉车行换胎后先检查气压。",
        ),
        ("白榆茶馆收多少钱？", "白榆茶馆收费 10 元。", "白榆茶馆编号为10。"),
    ),
)
def test_spoken_request_keeps_the_actual_object(user, question, target, wrong):
    upload(user, "近似.txt", wrong)
    first = call(user, "library/retrieve", "POST", q=question)
    assert not [it for it in first["items"] if it["quote"] and it["kind"] == "result"]
    assert first["status"] != "ok"
    if "训练馆" in question:
        assert not first["items"]
    add = upload(user, "目标.txt", target)["entry"]
    out = call(user, "library/retrieve", "POST", q=question)
    assert out["items"] and out["items"][0]["id"] == add["id"], out
    assert out["items"][0]["quote"] == target
    assert out["status"] == "ok"

"""A direction in one long phrase must not absorb a shared subject."""

import pytest
from library_support import call, upload

from app.schemas.library_ask import Citation
from app.services import ask_passages

ASK = "library/ask"
Q = "风琴渡轮从雾杉码头发船的末班是几点，坐到松石岛要用多少分钟？"
NEEDED = "风琴渡轮每日由雾杉码头开出的最后一趟定在十九点。"
OTHER = "风琴轮船从雾杉码头至松石岛行程二十分钟。"
DOCS = [
    "风琴渡轮从雾杉码头起航的首班定在早上八点。",
    "风琴渡轮自松石岛到雾杉码头的末班定在下午五点。",
    OTHER,
    NEEDED,
]


@pytest.mark.parametrize("newer", [False, True])
def test_return_subject_when_near_matches_fill_the_window(user, newer):
    noise = [f"观景台第{i}站步行约{i}分钟，集合地点是松石岛。" for i in range(30)]
    for n, body in enumerate((noise + DOCS) if newer else (DOCS + noise)):
        upload(user, f"样例{n}.txt", body)
    local = call(user, ASK, "POST", q=Q)
    assert local["status"] == "partial"
    assert len(local["queries"]) <= 5 and len(local["items"]) <= 6
    assert NEEDED in [i["quote"] for i in local["items"]]
    preview = call(user, ASK + "/review/preview", "POST", q=Q)
    assert not preview["eligible"]
    assert NEEDED in [i["quote"] for i in preview["answer"]["items"]]
    for item in preview["answer"]["items"]:
        ref = call(user, ASK + "/reference", "POST", **item)
        assert ref["body"][item["start"] : item["end"]] == item["quote"]
    assert not user.accounts.calls and not user.calls


def test_wrong_subject_is_not_an_answer_to_the_second_request(user):
    for i, body in enumerate(DOCS):
        upload(user, f"航程{i}.txt", body)
    local = call(user, ASK, "POST", q=Q)
    assert local["status"] == "partial"
    assert NEEDED in [x["quote"] for x in local["items"]]


def test_real_conflict_on_same_route_is_still_visible():
    q = "青苔缆车从东站到达西站全程多少分钟？"
    rows = [
        Citation(
            id=str(n) * 32,
            version=1,
            edition_id="2" * 32,
            project_id=None,
            title="虚构时刻表",
            start=0,
            end=len(text),
            quote=text,
        )
        for n, text in enumerate(
            ("青苔缆车全程用时五分钟。", "青苔缆车全程用时八分钟。", "他处走路用时两分钟。"), 1
        )
    ]
    assert ask_passages.differs(q, rows)
    assert ask_passages.incomplete(q, [rows[-1]])


@pytest.mark.parametrize("limit", ["未测室外场景", "未测试弱网条件", "尚未测量低温下的表现"])
def test_keep_a_bounded_measurement_and_its_limit_together(user, limit):
    text = f"白帆 3.1 在室内完成十次测量，响应延迟中位数为 86 毫秒，{limit}。"
    upload(user, "运行记录.txt", text)
    result = call(user, ASK, "POST", q="白帆 3.1 的响应延迟是多少？")
    assert result["status"] == "partial"
    assert [item["quote"] for item in result["items"]] == [text]
    item = result["items"][0]
    body = call(user, ASK + "/reference", "POST", **item)["body"]
    assert body[item["start"] : item["end"]] == text
    assert not user.accounts.calls and not user.calls


@pytest.mark.parametrize(
    "text",
    [
        "白帆 3.1 的响应延迟未测，网络等待为 40 毫秒。",
        "白帆 3.1 的响应延迟未知，未测室外场景，另有 40 毫秒的等待。",
        "白帆 3.1 的响应延迟为 40 毫秒，未测室外场景。该结果已撤回。",
        "白帆 3.10 的响应延迟为 40 毫秒，未测室外场景。",
        "白帆 3.1 没有记录，蓝帆 2.5 的响应延迟为 40 毫秒，未测室外场景。",
        "白帆 3.1 和蓝帆 2.5 的响应延迟为 40 毫秒，未测室外场景。",
        "白帆 3.1 的响应延迟目标是 40 毫秒，未测室外场景。",
        "白帆 3.1 的功耗为 40 瓦，未测响应延迟。",
        "白帆 3.1 的响应延迟为 40 瓦，未测室外场景。",
        "白帆 3.1 的响应延迟为 40 毫秒，未测室外场景，当前记录已作废。",
    ],
)
def test_missing_or_inapplicable_measurements_stay_out(user, text):
    upload(user, "对照记录.txt", text)
    result = call(user, ASK, "POST", q="白帆 3.1 的响应延迟是多少？")
    assert not result["items"]


def test_unmeasured_condition_cannot_borrow_the_indoor_value(user):
    upload(user, "现场记录.txt", "白帆 3.1 的室内响应延迟为 86 毫秒，未测室外场景。")
    result = call(user, ASK, "POST", q="白帆 3.1 的室外响应延迟是多少？")
    assert not result["items"]


@pytest.mark.parametrize("caveat", ["", "，未测通勤环境"])
@pytest.mark.parametrize(
    ("device", "expected"),
    [
        ("NX55", False),
        ("2X55", False),
        ("X550", False),
        ("X55S", False),
        ("NX-X55", False),
        ("X55-Pro", False),
        ("X55.2", False),
        ("固件X55", True),
        ("X55", True),
        ("Model X55", True),
        ("这台（X55）", True),
        ("测试设备「X55」", True),
        ("仪器(X55)", True),
        ("仪器(NX55)", False),
    ],
)
def test_model_boundaries_in_numeric_questions(user, device, expected, caveat):
    text = f"{device} 的响应延迟为 71 毫秒{caveat}。"
    upload(user, "设备记录.txt", text)
    result = call(user, ASK, "POST", q="X55 的响应延迟是多少？")
    assert [item["quote"] for item in result["items"]] == ([text] if expected else [])
    if expected and caveat:
        assert result["status"] == "partial"


@pytest.mark.parametrize("device", ["曙光 1.4", "曙光 1.40", "曙光 1.5", "晚风 1.4"])
@pytest.mark.parametrize("limit", ["，未测其他环境", ""])
def test_a_title_cannot_supply_the_body_model(user, device, limit):
    text = (
        f"- 【实地记录】曙光 1.4 · 设备测速｜本次验证中，{device} 在室内持续运行，"
        f"显示延迟中位数为 26 毫秒{limit}。"
    )
    upload(user, "现场测量.md", text)
    result = call(user, ASK, "POST", q="曙光 1.4 的显示延迟是多少？")
    if device == "曙光 1.4":
        assert [item["quote"] for item in result["items"]] == [text]
        assert result["status"] == ("partial" if limit else "evidence")
    else:
        assert not result["items"]

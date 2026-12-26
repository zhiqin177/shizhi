"""Local ranking tests. No test treats a high score as permission to quote."""

import pytest

from app.services.recall_rank import score


@pytest.mark.parametrize(
    ("observation", "noise"),
    [
        ("输入车次只返回了同名的线路。", "输入车次后界面卡顿。"),
        ("只勾了西区却混进别区的目录。", "筛选组件调用耗时 100 毫秒。"),
        ("复测召回率到了 78%。", "召回率目标 90%。"),
        ("换个问法，前面的三条全没了。", "知识库检索计划下周试用。"),
        ("搜合同号，一条也没有。", "检索断网，没有发出请求。"),
        ("我查旧称，第一页全是别的河。", "某河导览图更新。"),
        ("搜了账号，发现少了两条。", "搜索界面刚调整。"),
        ("查了一遍只找到被撤销的那份。", "刚撤销新索引。"),
        ("检索后第三条才是修订稿。", "第三批测试即将启动。"),
        ("耗时五秒，搜到的前两条其实重复。", "只测了耗时，没看返回的内容。"),
        ("按区县查，结果页是空的。", "日报已完成。"),
        ("查一遍，发现结果里混进不符合条件的单子。", "无关的每日安排。"),
    ],
)
def test_rank_prioritizes_results(observation, noise):
    assert score(observation) > score(noise) >= 0


@pytest.mark.parametrize(
    "body",
    [
        "",
        "   ",
        "午餐食堂今天开门。",
        "第7号温室已经修好。",
        "storage and research",
        "第" + "5" * 10000,
    ],
)
def test_no_signal(body):
    assert score(body) == 0


def test_repeat_is_not_a_vote():
    assert score("检索" * 900) == score("检索")
    assert score("RECALL@5 实测 80%") == score("recall@5 实测 80%") > 0


def test_long_text_and_seams():
    report = "输入车次只返回了同名的线路。"
    assert score("木" * 635 + report + "木" * 99_000) == score(report)
    assert score("输入车次" + "木" * 700 + "只返回了同名的线路。") < score(report)

"""Match the fixed daily excerpts for demos without any subscription code."""

from __future__ import annotations

from typing import TYPE_CHECKING

from example_data import invoke

if TYPE_CHECKING:
    from app.schemas.briefs import Reading

NAMES = {
    "N1": "试用范围",
    "N2": "独立实测",
    "N3": "会议室体验",
    "N4": "地铁体验",
    "N5": "上线判断",
}
SOURCES = {
    "release": ("N1", "announcement", "弦音 2.0 · 实时字幕"),
    "test": ("N2", "benchmark", "弦音 2.0 · 转写延迟"),
    "meeting": ("N3", "feedback", "弦音 2.0 · 会议室体验"),
    "train": ("N4", "feedback", "弦音 2.0 · 地铁体验"),
    "method": ("N5", "practice", "AI 功能是否值得上线"),
}


def materials(issue: Reading):
    from app.schemas.contracts import Material
    from app.services.permissions import verified_insights

    if (
        not issue.issue
        or issue.issue.kind != "noon"
        or issue.news_total != 5
        or len(issue.news) != 5
        or issue.news_offset
        or issue.incomplete
    ):
        raise ValueError("虚构日报范围变化")
    items = {}
    for row in issue.news:
        identity = SOURCES.get(row.url.removeprefix("https://fixture.example/"))
        if not identity or not row.url.startswith("https://fixture.example/"):
            raise ValueError("来源变化")
        ref, kind, title = identity
        topic = "" if kind == "practice" else "弦音-2.0"
        if (
            row.state != "available"
            or row.kind != kind
            or row.title != title
            or row.topic != topic
            or row.late
            or row.source != "Grok Bot 日报"
            or not row.published_at
            or row.published_at >= issue.issue.cutoff
            or not row.received_at
            or row.received_at != issue.issue.cutoff - 180 * 60_000
            or ref in items
        ):
            raise ValueError("出现非预置材料")
        items[ref] = Material(ref=ref, category="public", text=row.excerpt)
    return verified_insights([items[ref] for ref in NAMES])


def snapshot(client, noon):
    from app.schemas.briefs import Reading

    issue = Reading.model_validate(invoke(client, "GET", "briefs?cutoff=" + str(noon)))
    if not issue.issue or issue.issue.cutoff != noon:
        raise ValueError("出刊时间不符")
    return materials(issue)

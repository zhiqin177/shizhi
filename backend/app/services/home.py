"""Evidence-first daily desk. Select across the whole edition, never a page of recent jobs."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import func, select

from app.models.briefs import Issue
from app.models.insights import Article, ArticleOrigin, Bookmark
from app.models.library import Entry, Origin, Project
from app.schemas.home import Agenda, Assessment, Factor, Finding, Home, Story
from app.schemas.organizer import Verdict
from app.schemas.reading_feed import ProjectSignal
from app.services import briefs, library, news, preferences, quality, research_visibility
from app.services.organizer import current_notes
from app.services.research import (
    INJECTION,
    SHANGHAI,
    Message,
    digest,
    normalized,
    pair,
    tags_for,
    usable_answer,
)
from app.services.research_content import absent_reply, answer_lead
from app.tools.daily import day, local
from app.tools.documents import private_text


@dataclass(frozen=True)
class Policy:
    """Trial weights, evaluated on the server. No learned profile or interaction history."""

    project: int = 30
    impact: int = 25
    usefulness: int = 20
    evidence: int = 15
    freshness: int = 10
    minimum: int = 55
    max_picks: int = 3
    max_findings: int = 5


POLICY = Policy()
LABELS = {
    "announcement": ("确认开放范围后，再决定是否安排试用。", "核对适用账号、地区和正式开放日期。"),
    "benchmark": (
        "可作为同条件下的对照，不能直接外推到其他场景。",
        "核对样本、测试环境和对照组，再用自己的任务复测。",
    ),
    "feedback": (
        "个人体验可以帮助补充测试场景，不能代表总体表现。",
        "寻找独立复测或更多同条件的反馈。",
    ),
    "practice": ("可用来设计一次小范围产品验证。", "确认使用条件，先选一组可复现的任务试行。"),
    "lead": (
        "日报提供了这条线索，当前证据不足以据此做决策。",
        "回看原文，核对发布方、版本、日期与适用范围。",
    ),
}
TOPIC_WORDS = ("转写", "实时字幕", "摘要", "访谈", "用户研究", "检索", "推荐", "评测", "成本", "延迟")


def trial(data):
    messages = [Message("trial", "q", "user", data.question, 1, 1)]
    messages.extend(
        Message("trial", str(i), "assistant", text, i, i) for i, text in enumerate(data.answers, 2)
    )
    rows, _, _ = pair(messages, "orca")
    if not rows:
        return Verdict(state="filtered", reason="操作、流程提示或缺少研究意图，不收录。")
    row = rows[0]
    if row.missing:
        reasons = {
            "ambiguous": "有多个不同的回答，暂不猜测哪条是结论。",
            "incomplete": "仅有进度说明或未完成的回答。",
            "unsafe_answer": "回答包含不适合收录的内容。",
        }
        return Verdict(
            state="searchable",
            title=row.title,
            reason=reasons.get(row.missing, "还没有收到回答。") + "只保留问题供搜索。",
        )
    return Verdict(
        state="paired",
        reason="找到一条对应的完整回答，可作为研究成果候选。",
        title=row.title,
        answer=library.excerpt(answer_lead(row.body), ""),
    )


def as_of_day(value):
    return int(local(value).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)


def daily_rows(db, owner, now, start=None):
    # Issue arrival date and article publication date are different. The most
    # recent delivery may consist entirely of undated leads, and is still readable.
    origins = (
        select(ArticleOrigin.article_id, Entry.published_at.label("delivery"))
        .join(Entry, Entry.id == ArticleOrigin.entry_id)
        .join(Article, Article.id == ArticleOrigin.article_id)
        .where(
            news.public_origin(owner),
            Entry.published_at <= now,
            ArticleOrigin.created_at <= now,
        )
    )
    if start is not None:
        origins = origins.where(Entry.published_at >= start)
    latest = db.scalar(select(func.max(origins.subquery().c.delivery)))
    if latest is None:
        return None, []
    chosen = origins.where(Entry.published_at >= as_of_day(latest)).subquery()
    result = list(
        db.scalars(
            select(Article)
            .where(
                Article.owner_id == owner,
                Article.id.in_(select(chosen.c.article_id)),
                Article.published_at <= now,
                Article.created_at <= now,
            )
            .order_by(Article.published_at.desc(), Article.created_at.desc(), Article.title, Article.id)
        )
    )
    return latest, result


def project_match(projects, saved, text, topic):
    for project in projects:
        if saved and saved.project_id == project.id:
            return project.name, "你已将这条资讯关联到「" + project.name + "」"
    for project in projects:
        fields = normalized(" ".join([project.name, project.stage, project.next_step]))
        terms = [
            t for t in [topic, *TOPIC_WORDS] if t and normalized(t) in fields and normalized(t) in text
        ]
        if terms:
            return project.name, "「" + project.name + "」正在关注“" + terms[0] + "”"
    return "", "没有匹配到已跟进项目的主题或本人关联"


def project_signals(db, owner, items, articles, bookmarks):
    """One local lookup per visible daily page, without model text or pending project changes."""
    if not items:
        return {}
    fields = ("name", "next_step", "stage")
    active = {
        p.id: (p.name, [normalized(getattr(p, k)) for k in fields])
        for p in db.execute(
            select(Project.id, Project.name, Project.stage, Project.next_step)
            .where(Project.owner_id == owner, Project.state == "active")
            .order_by(Project.name, Project.id)
        )
    }
    if not active:
        return {}
    result = {}
    for item in items:
        mark = bookmarks.get(item.id)
        saved_version = mark.version if mark else 0
        if mark and mark.project_id:
            # Never offer to replace an existing link, including a paused project.
            if mark.project_id in active:
                result[item.key] = ProjectSignal(
                    project_id=mark.project_id,
                    name=active[mark.project_id][0],
                    basis="linked",
                    term="",
                    saved_version=saved_version,
                )
            continue
        article = articles[item.key]
        original = item.daily_original
        text = normalized(" ".join((article.title, article.excerpt, original.text if original else "")))
        # Show only words actually shared with the public source. A stored
        # topic, a private correction or an AI inference cannot create a hit.
        terms = [
            term
            for term in (item.topic, *TOPIC_WORDS, "语音", "无障碍", "竞品分析", "可用性")
            if len(term) >= 2 and normalized(term) in text
        ]
        best = None
        for pid, (name, values) in active.items():
            title = values[0]
            if (
                len(title) >= 2
                and not title.isdecimal()
                and title in text
                and re.search(r"(?<![a-z0-9])" + re.escape(title) + r"(?![a-z0-9])", text)
            ):
                best = (pid, name, "name", name)
                break
            for term in terms:
                hit = next(
                    (k for k, v in zip(fields, values, strict=True) if normalized(term) in v), None
                )
                if hit and (best is None or len(term) > len(best[3])):
                    best = (pid, name, hit, term)
        if best:
            pid, name, basis, term = best
            result[item.key] = ProjectSignal(
                project_id=pid, name=name, basis=basis, term=term, saved_version=saved_version
            )
    return result


def evaluate(story, projects, options, now, note, policy=POLICY):
    text = normalized(
        " ".join([story.title, story.excerpt, story.topic, *story.facts.model_dump().values()])
    )
    name, matched = project_match(projects, story, text, story.topic)
    facts, kind = story.facts, story.kind
    topic = next((word for word in TOPIC_WORDS if word in text), "")
    keyword = story.topic or topic or news.LABELS[kind]
    search = text + " " + normalized(keyword) + " " + news.LABELS[kind]
    reduced = next((term for term in options.reduce if normalized(term) in search), "")
    preferred = next((term for term in options.prefer if normalized(term) in search), "")
    pref = "reduce" if reduced else "prefer" if preferred else "neutral"
    reasons = []
    factors = []

    def add(label, ratio, weight, basis):
        factors.append(Factor(name=label, points=round(ratio * weight), possible=weight, basis=basis))

    if projects:
        add("项目相关", 1 if name else 0, policy.project, matched)
        if name:
            reasons.append(matched)
    descriptive = bool(facts.task and facts.result and facts.conditions)
    impact, utility, support, basis = {
        "benchmark": (
            1,
            1,
            1 if descriptive else 0.4,
            "列有测试条件、任务和结果" if descriptive else "评测条件或结果不完整",
        ),
        "announcement": (
            0.9,
            0.6,
            0.9 if facts.scope else 0.5,
            "可核对官方开放范围" if facts.scope else "还需核对开放范围",
        ),
        "practice": (0.8, 1, 0.8, "提供可试行的产品方法"),
        "feedback": (0.35, 0.5, 0.25, "仅有个体体验"),
        "lead": (0.2, 0.2, 0.1, "来源、版本或角色未明确"),
    }[kind]
    if not story.url:
        support, basis = 0, "没有可追溯的原文链接"
    add("影响程度", impact, policy.impact, news.LABELS[kind] + "，按对产品决策的参考价值估算")
    add(
        "实用程度",
        utility,
        policy.usefulness,
        {
            "practice": "可以转成验证步骤",
            "benchmark": "可以安排同条件复测",
            "announcement": "可用于核对试用范围",
            "feedback": "可补充测试场景",
            "lead": "需要先核实再决定用途",
        }[kind],
    )
    add("证据质量", support, policy.evidence, basis)
    age = (local(now).date() - local(story.published_at).date()).days
    add(
        "时效",
        max(0, 1 - age / 7) if story.stated_date else 0.5,
        policy.freshness,
        ("今天发布" if age == 0 else f"{age} 天前发布")
        if story.stated_date
        else "日报未注明原始发布日期，按半分计",
    )
    score = round(100 * sum(f.points for f in factors) / sum(f.possible for f in factors))
    exclusion = ""
    if not story.url or kind in ("lead", "feedback") or (kind == "benchmark" and not descriptive):
        exclusion = basis + "，只在日报中展示。"
    elif note and note.lens != kind:
        exclusion = "整理判断与来源类别不一致，暂不推荐。"
    elif age > 7:
        exclusion = "原文超过一周，仅供回看。"
    elif reduced:
        exclusion = "你已选择少看“" + reduced + "”。"
    elif score < policy.minimum:
        exclusion = "综合分未达到本轮推荐线。"
    if preferred:
        reasons.append("你关注了“" + preferred + "”")
    if name and kind == "benchmark" and descriptive:
        reasons.append("可用这组数据作复测对照")
    elif name and kind == "practice":
        reasons.append("可直接借用文中的验证方法")
    elif kind == "announcement" and facts.scope:
        reasons.append("先确认是否属于开放范围（" + facts.scope[:28] + "），再安排试用")
    else:
        reasons.append(basis)
    return Assessment(
        score=score,
        factors=factors,
        reason="，".join(reasons) + "。",
        exclusion=exclusion,
        preference=pref,
        keyword=keyword[:32],
    )


def research_rows(db, owner, start, end):
    # Scope by the original question date rather than a recent mass-import or favourite.
    # Rank before taking a visible subset, keeping full bodies out of the response.
    return db.scalars(
        select(Entry)
        .where(
            Entry.owner_id == owner,
            Entry.category == "question",
            Entry.published_at >= start,
            Entry.published_at <= end,
            Entry.created_at <= end,
            ~select(Origin.id)
            .where(Origin.owner_id == owner, Origin.entry_id == Entry.id, Origin.kind == "grok_daily")
            .exists(),
        )
        .order_by(Entry.published_at.desc(), Entry.id)
        .execution_options(yield_per=100)
    )


def valid_finding(row):
    data = library.effective(row)
    title, answer = data["title"], data["body"]
    if (
        not title
        or quality.noise(title)
        or not research_visibility.readable(
            title, answer[: research_visibility.HEAD + 1] if answer else ""
        )
        or quality.agent_mail(title)
        or quality.coordination(title)
        or INJECTION.search(title)
        or private_text(title)
        or data["category"] != "question"
    ):
        return "excluded"
    if not answer or absent_reply(answer) or (row.missing and not row.edits.get("body")):
        return "searchable"
    if (
        quality.agent_mail(answer)
        or quality.coordination(answer)
        or not usable_answer(Message("", "", "assistant", answer, 0, 0))[0]
    ):
        return "excluded"
    if (
        len(answer.strip()) < 12
        or re.fullmatch(r"(?i)(?:已完成|已处理|已通过|完成了|done)[。！! ]*", answer)
        or re.fullmatch(r"(?:举个例子|再详细一点|展开|补充|继续|具体呢)[？?。 ]*", title)
    ):
        return "excluded"
    return "candidate"


def finding_candidates(db, owner, start, at, options, projects):
    skipped = searchable = duplicates = 0
    seen, pool = set(), []
    for row in research_rows(db, owner, start, at):
        state = valid_finding(row)
        if state == "excluded":
            skipped += 1
            continue
        if state == "searchable":
            searchable += 1
            continue
        data = library.effective(row)
        fingerprint = digest("a", normalized(data["body"]))
        if fingerprint in seen or (row.group_id and row.group_id in seen):
            duplicates += 1
            continue
        seen.update((fingerprint, row.group_id))
        text = normalized(data["title"] + " " + data["body"][:500])
        priority = (
            not any(normalized(x) in text for x in options.reduce),
            any(normalized(x) in text for x in options.prefer),
            bool(project_match(projects, None, text, "")[0]),
            row.favorite,
            bool(re.search(r"结论|因为|因此|建议|相比|对比|[0-9]", text)),
            row.published_at,
        )
        pool.append((priority, row))
    return sorted(pool, key=lambda p: p[0], reverse=True), skipped, searchable, duplicates


def takeaway(row, note):
    """Use a cited title, otherwise complete source wording. Never splice off a negation."""
    if note:
        return note.headline
    if row.kind == "benchmark" and row.facts.result:
        return "，".join(filter(None, (row.facts.result, row.facts.limitation)))
    if row.kind == "practice":
        # Retain a self-contained conditional recommendation including its consequence.
        match = re.search(r"[。，；]((?:若|如果).{5,26}。)$", row.excerpt)
        if match:
            return match[1].rstrip("。")
    if len(row.excerpt) <= 46:
        return row.excerpt.rstrip("。")
    return row.title


def home(db, owner, now, *, demonstration=False, selected=None):
    if selected is not None:
        start = int(datetime.combine(selected, datetime.min.time(), SHANGHAI).timestamp() * 1000)
        at = min(now, start + int(timedelta(days=1).total_seconds() * 1000) - 1)
    else:
        start, at = as_of_day(now), now
    followed = list(
        db.scalars(
            select(Project)
            .where(
                Project.owner_id == owner,
                Project.state == "active",
            )
            .order_by(Project.due.is_(None), Project.due, Project.name)
        )
    )
    agenda = [
        Agenda.model_validate(item, from_attributes=True)
        for item in followed
        if item.next_step or item.due or item.risk
    ]
    options = preferences.current(db, owner)
    latest, articles = daily_rows(db, owner, at, start if selected else None)
    pool, skipped, searchable, duplicates = finding_candidates(db, owner, start, at, options, followed)
    records = {row.id: row for row in articles}
    records.update({row.id: row for _, row in pool})
    notes = current_notes(db, owner, records)
    marks = {
        m.article_id: m
        for m in db.scalars(
            select(Bookmark).where(
                Bookmark.owner_id == owner, Bookmark.article_id.in_([a.id for a in articles])
            )
        )
    }
    stories, seen = [], set()
    sources = news.source_labels(db, owner, articles, at)
    for row in articles:
        note, model = notes.get(row.id, (None, ""))
        if (
            quality.noise(row.title)
            or quality.noise(row.excerpt)
            or INJECTION.search(row.excerpt)
            or private_text(row.excerpt)
            or (note and note.lens == "noise")
            or (not demonstration and urlsplit(row.url).hostname == "fixture.example")
        ):
            skipped += 1
            continue
        evidence = news.evidence(row, marks.get(row.id), db, source=sources[row.id])
        key = digest(evidence.topic, evidence.kind, normalized(evidence.excerpt), row.facts)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        assessment = evaluate(evidence, followed, options, at, note)
        # A daily lead remains a lead even when the model suggests a more
        # specific reading. Preserve its cited explanation without promoting it.
        trusted_note = (
            note if note and (note.lens == evidence.kind or evidence.kind == "lead") else None
        )
        why, check = LABELS[evidence.kind]
        stories.append(
            Story(
                evidence=evidence,
                note=trusted_note,
                model=model if trusted_note else "",
                assessment=assessment,
                headline=trusted_note.headline if trusted_note else evidence.title,
                takeaway=takeaway(evidence, trusted_note),
                summary=trusted_note.summary if trusted_note else evidence.excerpt,
                why=trusted_note.why if trusted_note else why,
                check=trusted_note.check if trusted_note else check,
            )
        )
    stories.sort(
        key=lambda s: (
            bool(s.assessment.exclusion),
            s.assessment.preference == "reduce",
            s.assessment.preference != "prefer",
            -s.assessment.score,
            -s.evidence.published_at,
            s.headline,
        )
    )
    findings = []
    for _, row in pool:
        note, model = notes.get(row.id, (None, ""))
        if note and note.lens != "research":
            skipped += 1
            continue
        data = library.effective(row)
        findings.append(
            Finding(
                id=row.id,
                version=row.version,
                title=data["title"],
                answer=library.excerpt(data["body"], ""),
                published_at=row.published_at,
                tags=data["tags"] or tags_for(data["title"], ""),
                favorite=row.favorite,
                note=note,
                model=model,
            )
        )
        if len(findings) == POLICY.max_findings:
            break
    picks = [story.evidence.id for story in stories if not story.assessment.exclusion][
        : POLICY.max_picks
    ]
    focus = picks.copy() if latest and latest >= start else []
    if len(focus) < 3:
        focus.extend(row.id for row in findings[: 3 - len(focus)])
    history = [
        briefs.issue_time(item)
        for item in db.scalars(
            select(Issue)
            .where(Issue.owner_id == owner, Issue.cutoff <= now)
            .order_by(Issue.cutoff.desc())
            .limit(14)
        )
    ]
    return Home(
        as_of=now,
        daily_at=latest,
        selected_day=day(start),
        demonstration=demonstration,
        daily=stories,
        focus=focus,
        recommended=picks,
        findings=findings,
        agenda=agenda,
        history=history,
        preferences=preferences.view(preferences.get(db, owner)),
        threshold=POLICY.minimum,
        query_only=searchable,
        excluded=skipped,
        duplicates=duplicates,
        active_projects=len(followed),
        prepared=sum(bool(s.note) for s in stories) + sum(bool(f.note) for f in findings),
    )

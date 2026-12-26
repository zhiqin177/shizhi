"""Local read-only topic planning on one owner's authorized, current snapshots."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

SCHEMA = "topics.v1"
_FIELDS = ("risk", "next_step", "stage", "due")
_LABELS = {"risk": "风险", "next_step": "下一步", "stage": "阶段"}
_STATES = ("candidate", "hidden", "active", "paused", "completed")
_ID = re.compile(r"[a-zA-Z0-9_-]{1,96}")
_OMIT = re.compile(
    r"不做|无需|不再|不考虑|不涉及|不研究|暂不|暂缓|暂停|取消|已解决|已排除|已停用"
    r"|不(?:需要|必|用|打算|要)|^\s*(?:先)?(?:排除|跳过)"
)
# A constraint on the implementation, or an instruction to keep a task, is not a veto.
_KEEP = re.compile(
    r"(?:无需|不需要|不用|不必|不要)\s*(?:联网|上网|登录|注册|付费|安装插件)的"
    r"|(?:不要|不能|不可|别)\s*(?:漏掉|遗漏|忽略|忘记|放弃|取消|跳过|排除|暂停)"
)
# Keep exclusions local to the clause. “不但…还…” introduces two positive tasks.
_SPLIT = re.compile(
    r"[，,。；;！!？?\n]|改为|转为|而是|(?<!不)但(?:是)?|不过(?=要|需|仍|先|得)"
    r"|(?:并且|并|且|同时)(?=\s*(?:暂不|不|无需|取消|暂停|暂缓|排除|跳过"
    r"|验证|核对|复查|测试|检查|评估|比较|研究|继续|需要|必须|还要))"
)
_RELEASE = re.compile(r"(?<![0-9.])(?:[vV]|版本\s*)([0-9]+(?:\.[0-9]+){1,3})(?![0-9.])")
_CHECK = re.compile(r"验收|发布|上线|投产|回归|复测|灰度")
_TEST = re.compile(r"验证|复现|评测|实测|测试|试用|试读|开发|联调|实现|接入|部署|试验")
_COMPARE = re.compile(r"选型|比较|对比|方案|原型|选用|替换")


@dataclass(frozen=True, slots=True)
class _Rule:
    key: str
    technology: str
    terms: tuple[str, ...]
    question: str
    test: str

    def matches(self, text: str) -> bool:
        return _PATTERNS[self.key].search(text) is not None


# A match proposes a question. It never asserts a capability or resolves a risk.
_RULES = (
    _Rule(
        "retrieval",
        "知识库检索与重排",
        (
            "检索",
            "召回",
            "重排",
            "知识库",
            "RAG",
            "Embedding",
            "Rerank",
            "向量搜索",
            "语义搜索",
            "搜不到",
            "找不到原文",
            "错引",
            "引文定位",
        ),
        "漏掉依据发生在收录、召回、排序还是引用环节？",
        "比较原词和改写问法，记录前五命中、引用版本及等待时间",
    ),
    _Rule(
        "vision",
        "图文理解与定位",
        ("OCR", "图表", "图像", "图片", "识图", "截图", "多模态", "文字识别", "视觉模型"),
        "任务要识字、读懂布局，还是理解无字图并指出依据？",
        "分别核对文字、跨栏图表和无字图，记录定位偏差与误读",
    ),
    _Rule(
        "privacy",
        "权限隔离与本机处理",
        ("权限", "隐私", "越权", "外发", "脱敏", "授权", "泄露", "泄漏", "访问控制", "撤销配对"),
        "哪些内容允许读取和发送，撤销后怎样阻止继续访问？",
        "分开验证本人、其他用户和授权撤销后的可见范围",
    ),
    _Rule(
        "agent",
        "工具调用与任务恢复",
        ("智能体", "Agent", "工具调用", "派单", "委托", "工作流", "错投", "重复发送", "MCP", "Skill"),
        "谁能接收任务，目标不清或任务中断时如何停止和核对？",
        "对比正常、错投和中断重试，核对收件人和重复执行次数",
    ),
    _Rule(
        "capacity",
        "并发处理与响应速度",
        (
            "并发",
            "延迟",
            "性能",
            "响应时间",
            "超时",
            "卡顿",
            "吞吐",
            "大批量",
            "批量导入",
            "等待时间",
            "积压",
        ),
        "后台负载增加时，前台等待主要花在哪一步？",
        "对照空闲和批量写入期间的首段、完整响应时间与失败次数",
    ),
    _Rule(
        "ingest",
        "增量收取与版本恢复",
        (
            "去重",
            "续收",
            "乱序",
            "续传",
            "断点",
            "漏收",
            "重复导入",
            "补片",
            "分片",
            "恢复数据",
            "数据恢复",
            "数据迁移",
        ),
        "如何识别相同材料和修订，避免重复或覆盖本人修改？",
        "用乱序、重放、中断后续收和手改样例核对最终版本",
    ),
    _Rule(
        "model",
        "模型能力与使用成本",
        (
            "模型选型",
            "大模型",
            "成本",
            "语言模型",
            "模型替换",
            "模型评测",
            "模型能力",
            "费用",
            "计费",
            "按量",
            "订阅",
            "LLM",
        ),
        "目标任务需要哪种输入和输出，当前版本的可用条件与单次成功成本是什么？",
        "在相同任务上核对不同版本的成功率、人工复核和费用边界",
    ),
    _Rule(
        "discovery",
        "需求验证与产品试验",
        ("需求验证", "访谈", "竞品分析", "需求分析", "用户研究", "可用性测试", "留存率", "用户反馈"),
        "哪些用户在什么步骤遇到问题，现有证据能否支持改变流程？",
        "用相同任务对照原流程，记录完成、失败和需要人工接手的情况",
    ),
)


def search_terms(key: str) -> tuple[str, ...]:
    """Ordered, literal alternatives for a bounded, project-scoped local lookup.

    These constants contain no project text. An unknown key cannot trigger a
    broader search. The caller remains responsible for owner and link checks.
    """
    return next((rule.terms for rule in _RULES if rule.key == key), ())


def _pattern(rule: _Rule) -> re.Pattern[str]:
    # English abbreviations must not match inside a different word, e.g. RAG in storage.
    words = [
        rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])" if term.isascii() else re.escape(term)
        for term in rule.terms
    ]
    return re.compile("|".join(words), re.IGNORECASE)


_PATTERNS = {rule.key: _pattern(rule) for rule in _RULES}
_FRONTIER_LABEL = {
    "unverified": "线索未核实，先核对原始说法",
    "announced": "仅有发布方说法，独立实测待补",
    "supported": "有独立实测支持，限所测条件",
    "refuted": "已有独立反例，核对适用条件",
    "disputed": "证据有争议，需核对不同结论",
    "pending": "记录有冲突或缺少修订，待核对",
}


def _identifier(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _version(value):
    return type(value) is int and value > 0


def _iso(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError
    return date.fromisoformat(value)


def _scope(detail, single_project):
    """A complete Detail carries project links. Never equate a workspace id with a link.

    Production callers adapt cards to Project.id after authorization. The original
    single-card projection may supply a pre-scoped detail without project_ids.
    In a batch every passage must explicitly identify its linked projects.
    """
    if "project_ids" not in detail:
        return single_project
    links = detail["project_ids"]
    if not isinstance(links, list) or not all(_identifier(link) for link in links):
        return frozenset()
    return frozenset(links)


def _materials(rows, review, rules, active, *, single_card, reviewed=False):
    """Validate current references once, then index each distinct passage by topic."""
    newest, bodies, scopes = {}, {}, {}
    default_scope = active if single_card else frozenset()
    ambiguous = set()
    for pair in rows:
        detail = pair.get("current") if isinstance(pair, dict) else None
        if not isinstance(detail, dict):
            continue
        key, version = detail.get("id"), detail.get("version")
        if _identifier(key) and _version(version):
            newest[key] = max(newest.get(key, 0), version)
            signature = (
                detail.get("body"),
                detail.get("missing"),
                any(detail.get(flag) for flag in ("withdrawn", "removed", "deleted")),
            )
            token = key, version
            scope = _scope(detail, default_scope)
            if (
                scopes.setdefault(token, scope) != scope
                or bodies.setdefault(token, signature) != signature
            ):
                ambiguous.add(token)
    for key, version in ambiguous:
        if newest.get(key) == version:
            del newest[key]

    passages, editions = {}, {}
    conflicting = set()
    skipped = 0
    for pair in rows:
        ref = _reference(pair, newest)
        if ref is None:
            skipped += 1
            continue
        # Two passages can differ, but the current body and its provenance cannot.
        doc = ref["id"], ref["version"]
        body_ref = ref["edition_id"], ref["kind"]
        if editions.setdefault(doc, body_ref) != body_ref:
            conflicting.add(doc)
        key = (doc, ref["start"], ref["end"])
        passages[key] = ref
    by_rule = defaultdict(dict)
    for key, ref in passages.items():
        doc = key[0]
        scoped = scopes[doc] & active
        if doc in conflicting or not scoped:
            skipped += 1
            continue
        for rule in rules:
            if (rule.key == "retrieval" and reviewed and ref["kind"] == "original") or rule.matches(
                ref["quote"]
            ):
                for project_id in scoped:
                    by_rule[project_id, rule.key][key] = ref
    if skipped:
        review.append({"code": "materials_excluded", "count": skipped})
    return {key: [refs[k] for k in sorted(refs)] for key, refs in by_rule.items()}


def _reference(pair, newest):
    if not isinstance(pair, dict):
        return None
    detail, hit = pair.get("current"), pair.get("hit")
    if not isinstance(detail, dict) or not isinstance(hit, dict):
        return None
    proof = hit.get("evidence")
    if not isinstance(proof, dict) or proof.get("edition_id", False) is not None:
        return None  # An explicit history request may carry the current entry version.
    key = detail.get("id")
    if not _identifier(key):
        return None
    for obj in (detail, hit, proof):
        if (
            obj.get("id") != key
            or not _version(obj.get("version"))
            or obj["version"] != newest.get(key)
        ):
            return None
        if any(obj.get(flag) for flag in ("withdrawn", "removed", "deleted")):
            return None
    field = proof.get("body")
    edition = hit.get("edition_id")
    if not isinstance(field, dict) or not _identifier(edition) or field.get("edition_id") != edition:
        return None
    origin = field.get("kind")
    if origin not in ("manual", "original") or detail.get("missing") != "":
        return None
    if origin == "original":
        sources = proof.get("sources")
        if not isinstance(sources, list) or not any(
            isinstance(s, dict) and s.get("relation") == "supports" for s in sources
        ):
            return None
    if hit.get("kind") != "result" or hit.get("match") not in (
        "literal",
        "semantic",
        "both",
    ):
        return None
    start, end, quote, body = (
        hit.get("start"),
        hit.get("end"),
        hit.get("quote"),
        detail.get("body"),
    )
    if not (
        type(start) is int
        and type(end) is int
        and isinstance(body, str)
        and isinstance(quote, str)
        and 0 <= start < end <= len(body)
        and end - start <= 320
        and quote.strip()
        and body[start:end] == quote
    ):
        return None
    return {
        "id": key,
        "version": hit["version"],
        "edition_id": edition,
        "start": start,
        "end": end,
        "quote": quote,
        "kind": origin,
    }


def _frontier(rows, review):
    groups = defaultdict(set)
    for row in rows:
        if not isinstance(row, dict) or not _identifier(row.get("id")):
            review.append({"code": "invalid_breakthrough"})
            continue
        version, title, status = row.get("version"), row.get("title"), row.get("status")
        if not isinstance(version, str) or not version.strip() or len(version) > 128:
            review.append({"code": "invalid_breakthrough"})
            continue
        group = groups[row["id"], version]
        if status == "withdrawn":
            group.add(("", status))
        elif isinstance(title, str) and title.strip() and len(title) <= 300:
            if not isinstance(status, str) or status not in _FRONTIER_LABEL:
                status = "pending"
            group.add((title, status))
        else:
            review.append({"code": "invalid_breakthrough"})
    result = []
    for (key, version), members in sorted(groups.items()):
        if not members or ("", "withdrawn") in members:
            continue
        title, status = min(members)
        if len(members) != 1:
            status = "pending"
            if len({t for t, _ in members}) > 1:
                title = "名称待核对"
        result.append(
            {
                "id": key,
                "version": version,
                "title": title,
                "status": status,
                "label": _FRONTIER_LABEL[status],
            }
        )
    return result


def _portfolio_filter(request):
    """WorkspaceCard.id is NOT a portfolio area id. Never join on the displayed name."""
    if "portfolio" not in request and "area_by_project" not in request:
        return None
    portfolio = request.get("portfolio")
    mapping = request.get("area_by_project", {})
    if not isinstance(portfolio, dict) or not isinstance(mapping, dict) or portfolio.get("issue"):
        return set()
    if not all(isinstance(portfolio.get(k), list) for k in ("selected", "unavailable", "milestones")):
        return set()
    allowed = {}
    for area in portfolio["selected"]:
        if not isinstance(area, dict) or not _identifier(area.get("id")):
            return set()
        if area.get("group") is not None and not _identifier(area["group"]):
            return set()
        if (
            not area.get("hidden")
            and not area.get("archived")
            and area["id"] not in portfolio["unavailable"]
        ):
            allowed[area["id"]] = area.get("group")
    areas, groups = set(), set()
    for mark in portfolio["milestones"]:
        if not isinstance(mark, dict) or not _identifier(mark.get("area")):
            return set()
        if _version(mark.get("resumed_at")):
            confirmed = mark.get("confirmed_at", 0)
            if type(confirmed) is int and 0 <= confirmed <= mark["resumed_at"]:
                continue
        if mark.get("group") is None:
            areas.add(mark["area"])
        elif _identifier(mark["group"]):
            groups.add(mark["group"])
        else:
            return set()
    return {
        project
        for project, area in mapping.items()
        if _identifier(area) and area in allowed and area not in areas and allowed[area] not in groups
    }


def _snapshot(card):
    status, saved, facts = card.get("status"), card.get("saved"), card.get("facts")
    pending = card.get("pending")
    if status not in _STATES or not isinstance(saved, dict) or not isinstance(facts, dict):
        raise ValueError
    conflicts = facts.get("conflicts")
    if not isinstance(conflicts, list) or not isinstance(pending, list):
        raise TypeError
    if any(not isinstance(change, dict) for change in pending):
        raise ValueError
    proposed = [change.get("field") for change in pending]
    if any(f not in _FIELDS for f in conflicts + proposed):
        raise ValueError
    progress = {}
    for field, limit in (("stage", 140), ("next_step", 800), ("risk", 500)):
        value = saved.get(field, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError
        progress[field] = value.strip() if field not in conflicts else ""
    due = saved.get("due") if "due" not in conflicts else None
    if due is not None:
        _iso(due)
    progress["due"] = due
    return {
        "status": status,
        "progress": progress,
        "error": bool(card.get("error")),
        "conflicts": sorted(set(conflicts)),
        "pending": sorted(set(proposed)),
    }


def _current_cards(rows, review):
    versions = defaultdict(list)
    invalid = set()
    for row in rows:
        if not isinstance(row, dict) or not _identifier(row.get("id")):
            review.append({"code": "invalid_card"})
            continue
        if row.get("mode") == "example":
            continue
        key = row["id"]
        if row.get("mode") != "current" or not _version(row.get("version")):
            invalid.add(key)
            continue
        versions[key].append(row)
    for key in sorted(versions.keys() | invalid):
        if key in invalid:
            review.append({"code": "invalid_card", "id": key})
            continue
        version = max(c["version"] for c in versions[key])
        try:
            views = [_snapshot(c) for c in versions[key] if c["version"] == version]
        except (TypeError, ValueError):
            review.append({"code": "invalid_card", "id": key})
            continue
        first = views[0]
        if any(v != first for v in views[1:]):
            review.append({"code": "snapshot_conflict", "id": key})
        elif first["status"] == "active":
            if first["error"]:
                review.append({"code": "source_error", "id": key})
            else:
                yield key, version, first


def _urgency(due, today, horizon):
    if due is None:
        return "undated"
    days = (_iso(due) - today).days
    if days < 0:
        return "overdue"
    if days == 0:
        return "today"
    return "upcoming" if days <= horizon else "later"


def _active_values(saved):
    values = {}
    for name in _LABELS:
        clauses = _SPLIT.split(_KEEP.sub(" ", saved.get(name, "")))
        values[name] = " ".join(s for s in clauses if not _OMIT.search(s))
    return values


def _targets(rule, fields, values):
    # Technical releases are separate from a project delivery phase.
    return {
        version
        for field in fields
        if field in ("risk", "next_step") and rule.matches(values[field])
        for version in _RELEASE.findall(values[field])
    }


def retrieval_versions(saved):
    rule = next(r for r in _RULES if r.key == "retrieval")
    return _targets(rule, _LABELS, _active_values(saved))


def matches_version(target, body, start=0, stop=None):
    if not target:
        return True
    if stop is None:
        stop = len(body)
    # A window ending at v2.1 inside v2.10 must not invent a release.
    # finditer retains lookbehind at start. Include one lookahead character.
    return target.issubset(m[1] for m in _RELEASE.finditer(body, start, stop + 1) if m.end() <= stop)


def _topic(rule, fields, values, urgency, refs):
    primary = fields[0]
    decision = values["stage"] + " " + values["next_step"]
    near = urgency in ("today", "overdue", "upcoming")
    if _CHECK.search(decision):
        level, why = 3, "即将作出验收或发布判断"
    elif "risk" in fields:
        level, why = 2, "已记录相关风险"
    elif _TEST.search(decision):
        level, why = 2, "下一步需要验证实际效果"
    elif near:
        level, why = 2, "期限已到或临近，优先验证关键样例"
    elif _COMPARE.search(decision):
        level, why = 1, "需要比较可选方案"
    else:
        level, why = 0, "先了解能力范围"
    if (
        values["next_step"]
        and "next_step" not in fields
        and any(p.search(values["next_step"]) for p in (_CHECK, _TEST, _COMPARE))
    ):
        fields.append("next_step")
    if values["stage"] and "stage" not in fields:
        fields.append("stage")
    if near:
        fields.append("due")
    target = _targets(rule, fields, values)
    if target:
        refs = [r for r in refs if matches_version(target, r["quote"])]
    missing = []
    if not any(r["kind"] == "original" for r in refs):
        missing.append("补可回查的原始依据，区分发布方说法与实测")
    missing.append("核对当前版本、适用条件和本任务的限制")
    if level >= 1:
        missing.append("列出当前做法与候选方案在同一任务下的差异")
    if level >= 2:
        missing.append(rule.test)
    if level >= 3:
        missing.append("记录失败反例、不可接受的结果和恢复原流程的条件")
    return {
        "key": rule.key,
        "technology": rule.technology,
        "question": rule.question,
        "depth": ("了解适用条件", "对比选型", "样例验证", "验收与回退验证")[level],
        "reason": f"已采纳的{_LABELS[primary]}涉及{rule.technology}。{why}。",
        "fields": fields,
        "materials": refs,
        "missing": missing,
        "gap": rule.test if level >= 2 else rule.question,
    }


def _plan(request, today, horizon, *, reviewed=False):
    review = []
    frontier = _frontier(request.get("breakthroughs", []), review)
    allowed = _portfolio_filter(request)
    prepared = []
    needed = set()
    for key, version, view in _current_cards(request["projects"], review):
        if allowed is not None and key not in allowed:
            review.append({"code": "portfolio_not_active", "id": key})
            continue
        saved = view["progress"]
        due = saved["due"]
        urgency = _urgency(due, today, horizon)
        values = _active_values(saved)
        matches = []
        for rule in _RULES:
            fields = [field for field in _LABELS if rule.matches(values[field])]
            if fields:
                needed.add(rule)
                matches.append((rule, fields))
        prepared.append((key, version, view, due, urgency, values, matches))

    index = (
        _materials(
            request.get("materials", []),
            review,
            [r for r in _RULES if r in needed],
            frozenset(item[0] for item in prepared),
            single_card=len(request["projects"]) == 1,
            reviewed=reviewed,
        )
        if needed
        else {}
    )
    projects = []
    for key, version, view, due, urgency, values, matches in prepared:
        topics = [
            _topic(rule, fields, values, urgency, index.get((key, rule.key), []))
            for rule, fields in matches
        ]
        topics.sort(key=lambda t: _FIELDS.index(t["fields"][0]))
        if not topics:
            review.append({"code": "needs_context", "id": key})
        projects.append(
            {
                "id": key,
                "version": version,
                "due": due,
                "urgency": urgency,
                "review_fields": sorted(set(view["pending"] + view["conflicts"])),
                "conflicts": view["conflicts"],
                "pending": view["pending"],
                "topics": topics,
            }
        )
    projects.sort(key=lambda p: (p["due"] is None, p["due"], p["id"]))
    return {
        "schema": SCHEMA,
        "today": today.isoformat(),
        "projects": projects,
        "breakthroughs": frontier,
        "review": review,
    }


def plan_topics(request: dict, *, reviewed: bool = False) -> dict:
    """Pure local projection. Nothing in its result grants permission to send or act."""
    if not isinstance(request, dict) or request.get("schema") != SCHEMA:
        return {"error": {"code": "unsupported_schema", "message": "选题接口版本不匹配。"}}
    try:
        today = _iso(request.get("today"))
        horizon = request.get("horizon_days", 7)
        if type(horizon) is not int or horizon < 0 or not isinstance(request.get("projects"), list):
            raise ValueError
        if not all(isinstance(request.get(k, []), list) for k in ("materials", "breakthroughs")):
            raise ValueError
    except ValueError:
        return {
            "error": {
                "code": "invalid_request",
                "message": "请核对本地日期、临期天数和列表格式。",
            }
        }
    return _plan(request, today, horizon, reviewed=reviewed)

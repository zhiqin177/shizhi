"""Reproducible fictional inputs for the isolated demo, browser tests and optional summary check."""

import json
import time
from pathlib import Path

QA = "在同一段录音上，甲模型首字延迟 220 毫秒，乙模型为 310 毫秒。尚未比较识别准确率。"
COMPETITOR = "竞品甲支持离线转写，竞品乙支持多人协作。两款产品都没有公布团队版价格。"
STUDY = (
    "访谈 8 位参与者，其中 5 位希望在静音时仍能看到说话人标签。结论仅适用于本轮访谈。"
)
QUESTION = "对比两款语音模型的首字延迟，再把表格发给同事。"
OTHER = "哪种材料更适合做书挡？分别有什么缺点？"
MISSING = "户外录音遇到风噪时，如何评估转写效果？"
A = "语音笔记"
B = "书桌材料卡"
C = "无障碍指南"
FIRST = {
    "stage": "小范围试用",
    "next_step": "复核 12 段录音的说话人标签",
    "due": "2026-12-25",
}
SECOND = {"stage": "访谈整理", "next_step": "归纳字幕可读性的反馈"}
REPORT_NAME = "语音笔记竞品分析.md"
STUDY_NAME = "无障碍字幕项目调研.md"
PENDING = "2026-12-27"


def write_json(path, doc):
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def files(root: Path):
    root.mkdir(exist_ok=False, mode=0o700)

    # This isolated positive fixture includes independent project files.
    # Only their metadata is exported; conversations alone cannot create candidates.
    def inventory(name):
        folder = root / name
        folder.mkdir()
        source = folder / "example.py"
        count = source.write_bytes(b"def describe():\n    return 'fictional project'\n")
        return [
            {
                "folder": name,
                "files": [
                    {"path": f"{name}/example.py", "kind": "source", "bytes": count}
                ],
            }
        ]

    def row(turn, role, text, hint="", seq=1):
        return {
            "role": role,
            "session_id": "fiction",
            "request_id": turn,
            "text": text,
            "project_hint": hint,
            "seq": seq,
            "timestamp": f"2026-12-22T11:{seq:02}:00+08:00",
        }

    orca = write_json(
        root / "语音研究.json",
        {
            "project_inventory": inventory(A),
            "messages": [
                row("1", "user", QUESTION, A),
                row("1", "assistant", QA, seq=2),
                row("2", "user", "打开文件、修改按钮颜色、重新打包。", seq=3),
                row("3", "user", "我的应用只用来管理日程和收集资讯。", seq=4),
                row("4", "user", MISSING, seq=5),
            ],
        },
    )
    grok = write_json(
        root / "选材研究.json",
        {
            "project_inventory": inventory(B),
            "value": {
                "entries": [
                    {
                        "id": "a",
                        "kind": "message",
                        "requestId": "88",
                        "role": "user",
                        "project_hint": B,
                        "message": {"type": "text", "content": OTHER},
                        "seq": 1,
                        "timestamp": "2026-12-22T15:20:00+08:00",
                    },
                    {
                        "id": "b",
                        "kind": "message",
                        "requestId": "88",
                        "role": "assistant",
                        "seq": 2,
                        "message": {
                            "type": "text",
                            "content": "木制书挡轻便，但需要防潮。陶瓷易清洁，受到撞击时可能破裂。",
                        },
                        "timestamp": "2026-12-22T15:21:00+08:00",
                    },
                ]
            },
        },
    )
    box = root / "研究报告"
    box.mkdir()
    (box / REPORT_NAME).write_text(
        "# 语音笔记竞品分析\n" + COMPETITOR, encoding="utf-8"
    )
    (box / STUDY_NAME).write_text("# 无障碍字幕项目调研\n" + STUDY, encoding="utf-8")
    (root / "范围外报告.txt").write_text("不应出现在资料库中的样例", encoding="utf-8")
    primary = root / "试用进度.md"
    primary.write_text(
        "项目名称："
        + A
        + "\n当前阶段："
        + FIRST["stage"]
        + "\n下一步："
        + FIRST["next_step"]
        + "\n截止日："
        + FIRST["due"],
        encoding="utf-8",
    )
    drop = root / "项目进度"
    drop.mkdir()
    write_json(drop / "回访安排.json", {"name": A, "due": PENDING})
    return {
        "reports": box,
        "orca_export": orca,
        "grok_export": grok,
        "progress_file": primary,
        "progress_drop": drop,
    }


def invoke(client, method, path, **payload):
    response = client.request(
        method, "/api/v1/" + path, **({"json": payload} if method != "GET" else {})
    )
    if not response.is_success:
        raise RuntimeError(f"虚构样例请求未通过，状态码 {response.status_code}")
    return response.json()


def seed(client, root):
    """Build the five cards via the normal import, confirmation, and source APIs. Requires a fresh DB."""

    def call(method, path, **payload):
        return invoke(client, method, path, **payload)

    def save(path, method="POST", **payload):
        return call(method, path, confirm=True, **payload)

    if (
        call("GET", "sources")
        or call("GET", "library")["total"]
        or call("GET", "projects")["projects"]
    ):
        raise RuntimeError("只可在空的隔离数据目录添加虚构样例")
    fixture = files(root)

    def load(kind, project_id=None):
        src = save(
            "sources", kind=kind, location=str(fixture[kind]), project_id=project_id
        )
        task = save("sources/" + src["id"] + "/sync", version=src["version"])
        until = time.monotonic() + 12
        while time.monotonic() < until:
            result = call("GET", "sync-runs/" + task["id"])
            if result["state"] == "done":
                return
            if result["state"] not in ("queued", "running"):
                raise RuntimeError("虚构数据未完整入库")
            time.sleep(0.025)
        raise RuntimeError("等待虚构数据同步超时")

    for kind in ("grok_export", "orca_export", "reports"):
        load(kind)
    candidates = {p["name"]: p for p in call("GET", "projects")["projects"]}
    if set(candidates) != {A, B}:
        raise RuntimeError("候选项目不符合预期")
    a = candidates[A]
    if "folder_check" in a:
        from project_fixture import fictional_picker

        for name in (A, B):
            row = candidates[name]
            with fictional_picker(client):
                candidates[name] = save(
                    f"reading/projects/{row['id']}/verify", version=row["version"]
                )["project"]
        a = candidates[A]
    first = save(
        "projects/" + a["id"],
        "PATCH",
        version=a["version"],
        state="active",
        progress=FIRST,
    )
    if "folder_check" in a:
        with fictional_picker(client):
            second = save("projects", name=C, follow=True, verify_folder=True, **SECOND)
    else:
        second = save("projects", name=C, follow=True, **SECOND)
    for kind in ("progress_file", "progress_drop"):
        load(kind, first["id"])
    items = call("GET", "library")["items"]
    if len(items) != 5:
        raise RuntimeError("样例数不符")
    for item in items:
        if item["title"] == OTHER or item["missing"]:
            continue
        target = second if item["category"] == "investigation" else first
        updated = save(
            "library/" + item["id"] + "/project",
            "PUT",
            version=item["version"],
            project_id=target["id"],
            linked=True,
        )
        if item["category"] == "competitor":
            save(
                "library/" + item["id"],
                "PATCH",
                favorite=True,
                version=updated["version"],
            )
    live = call("GET", "projects/" + a["id"])
    if (
        live["due"] != FIRST["due"]
        or live["pending"] != 1
        or live["changes"][0]["fields"] != {"due": PENDING}
    ):
        raise RuntimeError("需要本人确认的日期不正确")
    return first["id"], second["id"]

"""Offline desktop-to-reader integration, with optional synthetic fixtures for UI tests.

Run backend/.venv/bin/python -IB scripts/check_device_integration_api.py
or add --output /path/to/a/new-file.json. Uses in-process HTTP and disposable SQLite.
"""

import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import traceback
from itertools import product
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
RESEARCH = "参与观察的各组已分别核对。"
PLAIN = "本周开始复查交付清单。"
BLOCKED = {
    "socket.connect",
    "socket.getaddrinfo",
    "socket.sendto",
    "socket.bind",
    "subprocess.Popen",
    "os.system",
    "os.exec",
    "os.posix_spawn",
}


def offline(event, _):
    if event in BLOCKED:
        raise RuntimeError("offline only")


def capture(folder, checks):
    os.environ["SHIZHI_INSTANCE_DIR"] = str(folder)
    sys.path[:0] = [str(BACKEND), str(BACKEND / "tests")]
    import pytest
    import test_phone_projects as progress
    import test_phone_summary_preview as summary
    from library_support import call, consent, project, upload
    from test_phone_continuity import endpoints, project_clock
    from test_phone_scope import configure
    from test_progress import progress_inputs, propose
    from test_reading_devices import approve, approve_migrated, begin, decrypt, send
    from test_reading_index import describe, timeline
    from test_reading_project_decisions import submit
    from test_reading_time import stamp
    from test_topic_frontier import seed

    from app.core.config import OWNER, Paths

    paths = Paths.local()
    assert paths.data.parent == folder and paths.env.parent == folder
    out = {}

    def pair(t, label, legacy=False):
        invitation = call(t, "phones/code", "POST", confirm=True, label=label)
        device = begin(t, invitation)
        device.digits = decrypt(device, device.response, "pair")["digits"]
        send(t, device, "projects", 401)
        # Only this existing migration fixture seeds the legacy grant directly.
        (approve_migrated if legacy else approve)(t, device)
        return device, "phones/" + device.id + "/scope"

    def approve_text(t, route, row, value, kind):
        data = summary.draft(call(t, route), row, value, kind)
        card = summary.preview(t, route, data)
        assert call(t, route)["version"] == data["version"]
        summary.confirm(t, route, data, card)
        return card

    def projected(t, d):
        return send(t, d), send(t, d, "feed"), send(t, d, "projects")

    with pytest.MonkeyPatch.context() as patch:
        moment = project_clock(patch)
        moment.now = stamp("2026-12-27T08:30")
        with endpoints(paths, moment, patch) as t:
            seed(
                t.state.db,
                [
                    "【官方发布】溪畔笔记 2.0 增加检索｜支持按题目定位原文。｜2026-12-27 08:20｜https://news.example/notes",
                ],
                OWNER,
                moment.now,
            )
            moment.now = stamp("2026-12-27T12:00")
            t.state.scheduler.publish()
            entry = upload(t, "松林观察.md", "在电脑保留原始记录，北坡有三类乔木。")[
                "entry"
            ]
            a = describe(
                t,
                project(t, "山野甲组", stage="核对材料", due="2026-12-28"),
                "先检查两种版次中的出处。",
            )
            b = project(t, "山野乙组", stage="设计复核", due="2030-12-31")
            c = project(t, "山野丙组", next_step="桌面专用的执行步骤。")
            legacy, old = pair(t, "旧版示例设备", legacy=True)
            out["legacyId"] = legacy.id
            out["legacyScope"] = call(t, old)
            assert out["legacyScope"]["legacy"] and send(t, legacy)["actions"]
            assert not send(t, legacy, "projects")["items"]
            out["convertedScope"] = configure(
                t, old, out["legacyScope"], research=False, projects=False
            )
            assert (
                not out["convertedScope"]["legacy"] and not send(t, legacy)["actions"]
            )
            configure(t, old, out["convertedScope"], 422, legacy=True)
            moment.now += 60000
            d, route = pair(t, "新版示例设备")
            out["deviceId"] = d.id
            out["initialScope"] = call(t, route)
            out["emptyProjects"] = send(t, d, "projects")
            assert out["initialScope"] == out["legacyScope"] | {"legacy": False}
            assert not out["emptyProjects"]["items"]
            assert [r["section"] for r in send(t, d, "feed")["items"]] == ["news"]
            checks.append("新设备仅公开，旧配对转换后不再显示旧内容")

            matrix = []
            for public, research, projects in product([False, True], repeat=3):
                flags = {
                    "public_news": public,
                    "research": research,
                    "projects": projects,
                }
                cfg = configure(t, route, call(t, route), **flags)
                assert (
                    all(cfg[k] == v for k, v in flags.items()) and not cfg["summaries"]
                )
                matrix.append(cfg)
                for row, value, kind, enabled in (
                    (entry, RESEARCH, "research", research),
                    (c, PLAIN, "projects", projects),
                ):
                    if enabled:
                        approve_text(t, route, row, value, kind)
                    else:
                        summary.preview(
                            t,
                            route,
                            summary.draft(call(t, route), row, value, kind),
                            409,
                        )
                if projects:
                    progress.save(t, route, a, progress.FIRST)
                else:
                    progress.preview(t, route, progress.draft(t, route, a), 409)
                read, feed, cards = projected(t, d)
                assert [x["stage"] for x in read["actions"]] == (
                    [PLAIN] if projects else []
                )
                assert [x["excerpt"] for x in read["items"]] == (
                    [RESEARCH] if research else []
                )
                assert cards["items"] == ([progress.FIRST] if projects else [])
                expected = {
                    k
                    for k, v in (
                        ("news", public),
                        ("research", research),
                        ("product", projects),
                    )
                    if v
                }
                assert {x["section"] for x in feed["items"]} == expected
                assert (
                    not send(t, legacy)["items"]
                    and not send(t, legacy, "projects")["items"]
                )
                configure(
                    t,
                    route,
                    call(t, route),
                    public_news=False,
                    research=False,
                    projects=False,
                )
            out["scopeMatrix"] = matrix
            checks.append("八种真实开关组合逐项验证 read、feed、projects 和跨设备隔离")

            configure(t, route, call(t, route))
            out["researchPreview"] = approve_text(t, route, entry, RESEARCH, "research")
            moment.now += 60000
            out["projectPreview"] = approve_text(t, route, c, PLAIN, "projects")
            moment.now += 60000
            data = progress.draft(t, route, a)
            card = out["progressPreview"] = progress.preview(t, route, data)
            assert not card["replaces"] and not send(t, d, "projects")["items"]
            progress.confirm(t, route, data, card)
            progress.save(t, route, b, progress.SECOND)
            changed = progress.draft(
                t, route, a, dict(progress.FIRST, latest="重新核对后的简要进度。")
            )
            replacement = out["replacementPreview"] = progress.preview(
                t, route, changed
            )
            assert replacement["replaces"]
            out["phones"] = call(t, "phones")
            assert out["phones"]["grant"] is None
            out["phones"]["url"] = None
            out["scope"] = call(t, route)
            out["progress"] = call(t, route + "/progress")
            assert out["progress"]["version"] == out["scope"]["version"]
            assert len(out["scope"]["summaries"]) == len(out["progress"]["items"]) == 2
            out["research"] = entry
            out["library"] = call(t, "library")
            out["portfolio"] = call(t, "reading/projects")
            out["timeline"], out["secondTimeline"] = timeline(t, a), timeline(t, b)
            assert out["timeline"]["project"] in out["portfolio"]["projects"]
            assert out["secondTimeline"]["project"] in out["portfolio"]["projects"]
            out["phoneRead"], out["phoneFeed"], out["phoneProjects"] = projection = (
                projected(t, d)
            )
            assert projection[2]["items"] == [progress.FIRST, progress.SECOND]
            assert projection[2]["items"][1]["due"] == "" and b["due"] == "2030-12-31"
            for value in (
                "山野",
                "电脑保留",
                "北坡",
                "桌面专用",
                "2030-12-31",
                a["id"],
                b["id"],
                c["id"],
                entry["id"],
            ):
                assert value not in str(projection)
            assert not t.state.accounts.calls
            checks.append(
                "同一时刻读取两条授权摘要、两份结构化进度和桌面项目，期限留空不回填"
            )

        with endpoints(paths, moment, patch) as t:
            assert (
                call(t, route) == out["scope"]
                and call(t, route + "/progress") == out["progress"]
            )
            assert projected(t, d) == projection
            assert call(t, old) == out["convertedScope"]
            checks.append("重启后配对、授权范围、结构化进度和两种原阅读入口一致")
            progress.confirm(t, route, changed, replacement)
            assert progress.items(t, d)[0] == changed["progress"]
            progress.confirm(t, route, changed, replacement, 409)
            plain = summary.draft(call(t, route), a, "该项已改成精简说明。")
            review = summary.preview(t, route, plain)
            assert review["replaces"]
            summary.confirm(t, route, plain, review)
            assert progress.items(t, d) == [progress.SECOND]
            assert plain["summary"] in str(send(t, d)["actions"])
            progress.save(t, route, a)
            assert plain["summary"] not in str(send(t, d)["actions"])
            assert progress.items(t, d) == [progress.FIRST, progress.SECOND]
            checks.append("替换进度、拒绝重放、文字与结构化进度双向替换")

            stale = progress.draft(t, route, a)
            old_preview = progress.preview(t, route, stale)
            describe(t, a, "重新记录各版出处。", a["intro_version"])
            assert progress.items(t, d) == [progress.SECOND]
            progress.confirm(t, route, stale, old_preview, 409)
            progress.save(t, route, a)
            p = timeline(t, a)
            step = submit(
                t, p, "record", "progress", progress={"stage": "检查材料日期"}
            )
            assert step["project"]["due"] == p["project"]["due"] and progress.items(
                t, d
            ) == [progress.SECOND]
            progress.save(t, route, a)
            due = submit(t, step, "record", "due", progress={"due": None})
            assert (
                due["project"]["stage"] == step["project"]["stage"]
                and due["project"]["due"] is None
            )
            assert progress.items(t, d) == [progress.SECOND]
            call(
                t,
                "library/" + entry["id"],
                "PATCH",
                **consent(entry),
                body="研究记录重新整理。",
            )
            assert not send(t, d)["items"]
            checks.append("简介、进度、期限和研究原件变化分别使关联授权失效")

            page = call(t, route + "/progress")
            slot = page["items"][0]["id"]
            call(t, old + "/summaries/" + slot, "DELETE", 404, **consent(call(t, old)))
            call(t, route + "/summaries/" + slot, "DELETE", **consent(page))
            assert not progress.items(t, d)
            progress.save(t, route, b, progress.SECOND)
            out["revokedScope"] = configure(
                t,
                route,
                call(t, route),
                public_news=False,
                research=False,
                projects=False,
            )
            out["reopenedScope"] = configure(t, route, out["revokedScope"])
            assert not out["reopenedScope"]["summaries"] and not progress.items(t, d)
            assert not send(t, d)["actions"]
            checks.append("只可撤下本设备单条授权，关掉再开不会恢复旧内容")

            p, src, _ = progress_inputs(t, folder)
            progress.save(t, route, p)
            before = timeline(t, p)
            propose(t, src, 12, "阶段：待核对意见")
            assert before["project"]["version"] == timeline(t, p)["project"]["version"]
            assert not progress.items(t, d)
            send(t, d, "projects", 401, confirm=True)
            call(t, "phones/" + d.id, "DELETE", confirm=True)
            for action in ("read", "feed", "projects"):
                send(t, d, action, 401)
            assert not t.state.accounts.calls
            checks.append("迟到意见撤下进度，手机拒绝写入，撤销配对后拒绝三种读取")
        with endpoints(paths, moment, patch) as t:
            send(t, d, "projects", 401)
            new, new_route = pair(t, "重新配对示例")
            assert (
                call(t, new_route) == out["initialScope"]
                and send(t, new, "projects") == out["emptyProjects"]
            )
            assert not t.state.accounts.calls
            checks.append("再重启后撤销仍有效，重新配对不继承旧权限")
    return out


def serialize(data, folder):
    forbidden = {
        "cookie",
        "authorization",
        "invite",
        "invite_code",
        "encrypted",
        "public_key",
        "digits",
        "sealed",
        "proof",
        "access_token",
        "api_key",
        "location",
        "path",
        "iv",
    }

    def walk(value):
        if isinstance(value, dict):
            assert forbidden.isdisjoint(value)
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, str):
            assert not any(
                s in value
                for s in (
                    str(folder),
                    str(BACKEND),
                    "/Users/",
                    "/private/",
                    "/home/",
                    "#pair=",
                    "file://",
                )
            )

    walk(data)
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def main():
    parser = argparse.ArgumentParser(
        description="验证设备授权和只读投影，使用虚构数据。"
    )
    parser.add_argument("--output", type=Path, help="可选的新建 JSON 文件")
    args = parser.parse_args()
    if not __debug__:
        parser.error("需要启用断言")
    sys.dont_write_bytecode = True
    sys.addaudithook(offline)
    checks = []

    def safe_failure(exc_type, _error, trace):
        # Let the process fail normally without revealing fixture paths, credentials or payloads.
        line = next(
            (
                f.lineno
                for f in reversed(traceback.extract_tb(trace))
                if f.filename == __file__
            ),
            0,
        )
        print(
            f"核对未通过。已完成 {len(checks)} 组，脚本第 {line} 行，{exc_type.__name__}。",
            file=sys.stderr,
        )

    sys.excepthook = safe_failure
    with tempfile.TemporaryDirectory(prefix="fictional-devices-") as tmp:
        root = Path(tmp).resolve()
        tempfile.tempdir = str(root)
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            output = serialize(capture(root, checks), root)
    if args.output:
        fd = os.open(args.output, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(output)
    for n, label in enumerate(checks, 1):
        print(f"{n:02} {label}")
    print(f"{len(checks)} 组通过，临时应用启动 3 次，未使用外部连接、模型或真实设备。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

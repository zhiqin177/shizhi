"""A question, session or task cannot grant access or establish a project."""

import pytest
from library_support import call, grant, project, sync, user_message, write_export


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_messages_alone_never_create_candidates(user, tmp_path, kind):
    saved = project(user, "手工保留")
    pending = project(user, "待核对", follow=False)
    before = call(user, "projects")
    messages = [
        user_message("什么是海水淡化？", "1", project_hint="海水淡化"),
        user_message("这个人叫什么名字？", "2", project_hint="名字查询"),
        user_message("怎样记录潮汐？", "3", project_hint="海水淡化", session_id="another"),
        user_message("Orca 发给 Codex 的任务请求是什么？", "4", project_hint="执行任务"),
        user_message("如何写代码？", "5", project_hint="伪造", folder="伪造", files=["main.py"]),
    ]
    source = grant(user, kind, write_export(tmp_path / "chat.json", messages))
    sync(user, source)
    assert call(user, "projects") == before
    assert {saved["id"], pending["id"]} == {p["id"] for p in before["projects"]}
    items = call(user, "library")["items"]
    assert {"什么是海水淡化？", "怎样记录潮汐？"} <= {item["title"] for item in items}
    assert all(not item["project_ids"] for item in items)


def manifest(folder="潮汐", **overrides):
    file = {"path": f"{folder}/src/reading.py", "kind": "source", "bytes": 20, **overrides}
    return {"folder": folder, "files": [file]}


def test_malformed_metadata_is_not_evidence_and_does_not_suppress_questions(user, tmp_path):
    inventory = [
        None,
        {"folder": "空资料夹", "files": []},
        {"folder": "只有名字", "files": ["app.py"]},
        {"folder": "只有说明", "files": [{"path": "只有说明/PRD.md", "kind": "document", "bytes": 50}]},
        manifest(path="潮汐/PRD.md"),
        manifest(path="潮汐/README"),
        manifest(path="别的项目/main.py"),
        manifest(path="潮汐/../main.py"),
        manifest(path="潮汐/.secret/app.js"),
        manifest(path="潮汐/node_modules/other/index.js"),
        manifest(path="潮汐/build/index.min.js"),
        manifest(path="潮汐\\app.py"),
        manifest(path="https://example.invalid/source.py"),
        manifest(folder="未授权/子目录"),
        manifest(folder=".."),
        manifest(kind="link"),
        manifest(symlink=True),
        manifest(generated=True),
        manifest(content="不是可信的文件声明"),
        manifest(bytes=0),
        manifest(bytes=True),
        manifest(bytes="20"),
    ]
    messages = [
        user_message(
            "如何预测潮汐？",
            project_hint="潮汐",
            project_inventory=[manifest()],
            project_id="hint",
            session_id="single",
        )
    ]
    path = write_export(tmp_path / "untrusted.json", messages, inventory=inventory)
    sync(user, grant(user, "orca_export", path))
    assert not call(user, "projects")["projects"]
    assert call(user, "library")["total"] == 1


def test_inventory_is_independent_of_conversations_and_preserves_decisions(user, tmp_path):
    from library_support import consent

    inventory = [manifest(), manifest(), manifest("试验", path="试验/client/main.tsx")]
    path = write_export(tmp_path / "observations.json", [], inventory=inventory)
    source = grant(user, "orca_export", path)
    sync(user, source)
    cards = call(user, "projects")["projects"]
    assert len(cards) == 2 and {p["name"] for p in cards} == {"潮汐", "试验"}
    for card in cards:
        assert card["state"] == "candidate" and not card["bucket"] and not card["linked"]
        detail = call(user, "projects/" + card["id"])
        (event,) = detail["events"]
        (proof,) = event["evidence"]
        assert event["action"] == "candidate" and proof["source_id"] == source["id"]
        assert "清单" in proof["label"] and "尚未核实" in proof["label"]
        assert "reading.py" not in str(detail) and "main.tsx" not in str(detail)
    call(
        user,
        "projects/" + cards[0]["id"],
        "PATCH",
        **consent(cards[0]),
        state="active",
        name="自己改名",
    )
    before = call(user, "projects")
    write_export(
        path,
        [user_message("怎样预测潮汐？", project_hint="别名", session_id="new")],
        inventory=list(reversed(inventory)),
    )
    sync(user, source)
    assert call(user, "projects") == before
    assert call(user, "library")["total"] == 1
    assert not user.calls and not user.accounts.calls


def test_paged_inventory_once_and_only_for_authorized_export(user, tmp_path, monkeypatch):
    from app.tools import conversations

    messages = [user_message(f"怎样核对第{i}次潮汐记录？", str(i)) for i in range(5)]
    path = write_export(tmp_path / "paged.json", messages, inventory=[manifest()])
    monkeypatch.setattr(conversations, "EXPORT_PAGE_ROWS", 2)
    # In the absence of an export grant, a parser reading a native cache must
    # ignore even correctly shaped top-level project metadata.
    rows = conversations.parse_export(
        path.read_bytes(), path, "grok", "test", 100, pytest.fail, research_active=lambda: True
    )
    assert not rows.folders
    source = grant(user, "grok_export", path)
    assert sync(user, source)["added"] == len(messages)
    assert sync(user, source)["checked"] == 0
    (candidate,) = call(user, "projects")["projects"]
    assert candidate["state"] == "candidate" and candidate["name"] == "潮汐"
    assert not candidate["linked"] and not candidate["bucket"]

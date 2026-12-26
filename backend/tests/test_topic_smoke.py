"""Only inspect local guards. Never enter the model branch or read a previous real receipt."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def offline(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import smoke_topics as run

    def deny(*args, **kwargs):
        pytest.fail("account, transport, model and evidence calls are prohibited")

    for module, attrs in (
        (run, ("once", "subscription", "append_record")),
        (run.accounts, ("probe",)),
        (run.providers, ("probe", "chatgpt", "client", "executable")),
    ):
        for attr in attrs:
            monkeypatch.setattr(module, attr, deny)
    root = tmp_path.resolve()
    for file in ("选题五问.json", "虚构材料与五问预览.md"):
        (root / file).write_bytes((run.FOLDER / file).read_bytes())
    monkeypatch.setattr(run, "FOLDER", root)
    monkeypatch.setattr(run, "FLOW", root / "flow.txt")
    monkeypatch.setattr(run, "EVIDENCE", root / "test-only")
    monkeypatch.setattr(run, "application", lambda: "a" * 64)
    run.FLOW.write_text("阶段=阶段2-10\n状态=自检没过\n")
    run.EVIDENCE.mkdir()
    rows = [f"是否表第 {n} 项：通过" for n in (2, 4, 5, 6, 10)] + ["是否表第 3 项：待验（缺冒烟记录）"]
    log = run.EVIDENCE / "verify-输出.txt"
    log.write_text("\n".join(rows) + "\n")
    cases = run.load_local(root / "选题五问.json")["cases"]
    projects = []
    for i, (c, depth) in enumerate(zip(cases, run.DEPTHS, strict=True), 1):
        ref = {
            "id": f"{i + 10:032x}",
            "version": 2,
            "edition_id": f"{i + 20:032x}",
            "title": "离线测试标题",
            "kind": "original",
            "quote": c["report"],
            "start": 0,
            "end": len(c["report"]),
        }
        topic = {
            "key": c["key"],
            "technology": "离线技术",
            "depth": depth,
            "question": "虚构问题？",
            "fields": ["next_step", "stage"],
            "reason": "本机原因",
            "gap": "离线缺口",
            "missing": ["本机关联"],
            "materials": [ref],
        }
        projects.append(
            {
                "id": f"{i:032x}",
                "version": 1,
                "topics": [topic],
                **{k: c[k] for k in ("name", "stage", "next_step", "risk")},
            }
        )
    data = {"signature": {"app": "a" * 64}, "projects": projects, "verified": [True] * 5}
    path = root / "选题回查.json"
    write(path, data)
    expected = [("P3", "2篇"), ("P5", "3处"), ("P1", "1份"), ("P4", "4次"), ("P2", "5片")]
    reply = {
        "points": [
            {"key": f"Q{i}", "ref": ref, "answer": ans, "quote": c["report"]}
            for i, ((ref, ans), c) in enumerate(zip(expected, cases, strict=True), 1)
        ]
    }
    return SimpleNamespace(run=run, log=log, data=data, path=path, reply=reply)


def test_only_fixed_wire_and_no_account_on_check(offline, monkeypatch, capsys):
    r = offline.run
    monkeypatch.setattr(sys, "argv", ["smoke_topics.py", "--check"])
    r.main()
    assert "未访问账户" in capsys.readouterr().out
    instruction, materials, selection = r.payload(live=True)
    assert len(materials) == 10 and all(x.category == "public" for x in materials)
    assert len(selection) == 64
    system, user = r.providers.messages(r.providers.SubscriptionBatch("", materials), instruction)
    wire = system["content"] + "\n材料数组\n" + user["content"]
    assert r.checksum(wire) == r.TRANSPORT
    assert "离线测试标题" not in wire and "本机原因" not in wire
    assert r.checked_points(json.dumps(offline.reply), materials) == offline.reply["points"]
    assert not (r.FOLDER / "data").exists() and not (r.FOLDER / r.OUTPUT).exists()


@pytest.mark.parametrize(
    "field",
    [
        "verified",
        "app",
        "count",
        "name",
        "stage",
        "risk",
        "next_step",
        "key",
        "depth",
        "fields",
        "missing",
        "topics",
        "materials",
        "edition_id",
        "version",
        "kind",
        "quote",
        "start",
        "end",
        "same_entry",
        "same_project",
        "same_edition",
    ],
)
def test_weak_or_changed_selection_cannot_pass(offline, field):
    r = offline.run
    data = offline.data
    p, other = data["projects"][:2]
    t = p["topics"][0]
    ref = t["materials"][0]
    if field == "verified":
        data["verified"][-1] = 1
    elif field == "app":
        data["signature"]["app"] = "b" * 64
    elif field == "count":
        data["projects"].pop()
    elif field in ("name", "stage", "risk", "next_step"):
        p[field] = "变更"
    elif field == "topics":
        p[field].append(t)
    elif field in ("key", "depth", "fields", "missing", "materials"):
        t[field] = []
    elif field == "same_project":
        p["id"] = other["id"]
    elif field in ("same_entry", "same_edition"):
        k = "id" if field == "same_entry" else "edition_id"
        ref[k] = other["topics"][0]["materials"][0][k]
    else:
        ref[field] = {
            "edition_id": None,
            "version": True,
            "kind": "manual",
            "quote": "另一段。",
            "start": False,
            "end": 1,
        }[field]
    write(offline.path, data)
    with pytest.raises(r.Stop):
        r.payload(live=True)


@pytest.mark.parametrize("file", ["虚构材料与五问预览.md", "选题五问.json", "选题回查.json"])
def test_no_file_redirection(offline, file):
    r = offline.run
    src = r.FOLDER / file
    elsewhere = src.rename(src.with_suffix(".copy"))
    src.symlink_to(elsewhere)
    with pytest.raises(r.Stop):
        r.payload(live=True)


@pytest.mark.parametrize("change", ["preview", "sample", "schema", "wire", "duplicate"])
def test_reviewed_bytes_are_frozen(offline, monkeypatch, change):
    r = offline.run
    if change in ("preview", "sample"):
        path = r.FOLDER / ("虚构材料与五问预览.md" if change == "preview" else "选题五问.json")
        path.write_bytes(path.read_bytes() + b" ")
    elif change == "schema":
        monkeypatch.setattr(r, "SHAPE", {"type": "string"})
    elif change == "wire":
        monkeypatch.setattr(r.providers, "messages", lambda *args: [{"content": "a"}, {"content": "b"}])
    else:
        offline.path.write_text('{"verified":[],"verified":[]}')
    with pytest.raises((r.Stop, ValueError)):
        r.payload(live=True)


@pytest.mark.parametrize(
    "case",
    [
        "old_approval",
        "stage",
        "state",
        "old_result",
        "prior_marker",
        "no_log",
        "fail2",
        "fail4",
        "fail5",
        "fail6",
        "fail10",
        "already_checked",
        "duplicate",
    ],
)
def test_authorization_and_stage_guards(offline, case):
    r = offline.run
    approval = r.DOCUMENT
    if case == "old_approval":
        approval = "0" * 64
    elif case == "stage":
        r.FLOW.write_text("阶段=阶段2-9\n状态=自检没过\n")
    elif case == "state":
        r.FLOW.write_text("阶段=阶段2-10\n状态=通过\n")
    elif case == "prior_marker":
        (r.EVIDENCE / "冒烟记录.md").touch()
    elif case == "old_result":
        (r.FOLDER / r.OUTPUT).touch()
    elif case == "no_log":
        offline.log.unlink()
    elif case == "already_checked":
        offline.log.write_text(offline.log.read_text().replace("待验（缺冒烟记录）", "通过"))
    elif case == "duplicate":
        offline.log.write_text("是否表第 4 项：未通过\n" + offline.log.read_text())
    else:
        n = case[4:]
        offline.log.write_text(offline.log.read_text().replace(f"{n} 项：通过", f"{n} 项：不通过"))
    with pytest.raises(r.Stop):
        r.preflight(approval)
    assert not (r.FOLDER / "data").exists()


def test_exclusive_batch_and_selection_rechecked_without_dispatch(offline):
    r = offline.run
    checked = r.preflight(r.DOCUMENT)
    area = r.FOLDER / "data"
    area.mkdir()
    job = SimpleNamespace(id="offline-job", provider=r.Provider.CHATGPT)
    r.reserve(area, r.BATCH, job)
    r.check_reservation(area, job, checked)
    with pytest.raises(SystemExit):
        r.reserve(area, r.BATCH, job)
    with pytest.raises(r.Stop):
        r.check_reservation(area, SimpleNamespace(id="other", provider=job.provider), checked)
    # Identical outgoing words do not excuse a change of local reference.
    offline.data["projects"][0]["version"] += 1
    write(offline.path, offline.data)
    with pytest.raises(r.Stop):
        r.check_reservation(area, job, checked)


@pytest.mark.parametrize(
    "field,wrong",
    [
        ("key", "Q5"),
        ("ref", "P5"),
        ("quote", "删改。"),
        ("answer", "2份"),
        ("answer", "2篇。"),
        ("answer", "2篇 "),
        ("extra", "另一个字段"),
    ],
)
def test_exact_answers_only(offline, field, wrong):
    r = offline.run
    _, materials, _ = r.payload()
    offline.reply["points"][0][field] = wrong
    with pytest.raises((r.Stop, ValueError)):
        r.checked_points(json.dumps(offline.reply), materials)


@pytest.mark.parametrize("bad", ['{"points":[],"points":[]}', "{}", "malformed", "x" * 6501])
def test_duplicate_or_malformed_output(offline, bad):
    r = offline.run
    with pytest.raises((r.Stop, ValueError)):
        r.checked_points(bad, r.payload()[1])


def test_readback_binds_this_selection_and_never_contacts_model(offline):
    r = offline.run
    fake = {
        "model": "offline-test",
        "stage": r.STAGE,
        "provider": "chatgpt",
        "batch": r.BATCH,
        "sample_digest": r.SAMPLE,
        "document_digest": r.DOCUMENT,
        "selection_digest": r.payload()[2],
        "usage": {"attempted": True, "structure": "valid", "retries": 0},
        **offline.reply,
    }
    path = r.FOLDER / r.OUTPUT
    write(path, fake)
    assert r.replay() == fake
    for key in ("stage", "batch", "provider", "sample_digest", "document_digest", "selection_digest"):
        write(path, {**fake, key: "stale"})
        with pytest.raises(r.Stop):
            r.replay()
    for key, value in (("attempted", False), ("structure", "invalid"), ("retries", 1)):
        write(path, {**fake, "usage": {**fake["usage"], key: value}})
        with pytest.raises(r.Stop):
            r.replay()

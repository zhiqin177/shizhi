"""The supplemental receipt-interrogation batch can be verified locally without any account."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def replay(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import smoke_receipt_replay as review
    import smoke_skill_tasks as first

    def deny(*args, **kwargs):
        pytest.fail("No account, request, model, or real evidence writer in offline checks.")

    for src, funcs in [
        (review, ("subscription", "once", "append_record")),
        (review.accounts, ("probe",)),
        (review.providers, ("probe", "chatgpt", "client", "executable")),
    ]:
        for func in funcs:
            monkeypatch.setattr(src, func, deny)
    assert review.DOCUMENT != first.DOCUMENT and review.SAMPLE != first.SAMPLE
    assert review.OUTPUT != first.OUTPUT and review.BATCH != first.BATCH
    assert review.FOLDER.parent == first.FOLDER
    root = tmp_path.resolve()
    for file in ("虚构重传与五问预览.md", "重传五问.json"):
        (root / file).write_bytes((review.FOLDER / file).read_bytes())
    monkeypatch.setattr(first, "application", lambda: "b" * 64)
    monkeypatch.setattr(review, "PRODUCT", root)
    monkeypatch.setattr(review, "FLOW", root / "flow.txt")
    monkeypatch.setattr(review, "EVIDENCE", root / "test-only")
    monkeypatch.setattr(review, "FOLDER", root)
    review.FLOW.write_text("阶段=阶段2-12\n状态=自检没过\n")
    review.EVIDENCE.mkdir()
    prior = review.EVIDENCE / "冒烟记录.md"
    prior.write_bytes(b"single synthetic offline record")
    prior_hash = sha256(prior.read_bytes()).hexdigest()
    monkeypatch.setattr(review, "PRIOR_LOG", prior_hash)
    log = review.EVIDENCE / "verify-输出.txt"
    rows = [f"是否表第 {i} 项：通过" for i in (2, 4, 5, 6, 10)] + [
        "是否表第 3 项：待验（记录早于最近代码改动）"
    ]
    log.write_text("\n".join(rows) + "\n")
    mats = review.load_local(root / "重传五问.json")["materials"]
    parts = [{"part": i, "ref": m["ref"], "quote": m["text"]} for i, m in enumerate(mats[:5], 1)]
    data = {"app": "b" * 64, "task_id": "a" * 32, "restart": True, "items": parts}
    path = root / "重传回查.json"
    write(path, data)
    points = [
        dict(
            key=f"Q{i}",
            ref=f"P{n}",
            quote=mats[n - 1]["text"],
            answer=mats[n - 1]["text"].split("「")[1].split("」")[0],
        )
        for i, n in enumerate((4, 1, 5, 3, 2), 1)
    ]
    yield SimpleNamespace(
        review=review, first=first, data=data, path=path, points=points, log=log, prior=prior
    )


def test_exact_new_wire_only_and_offline_readback(replay, monkeypatch, capsys):
    r = replay.review
    monkeypatch.setattr(sys, "argv", ["smoke_receipt_replay.py", "--check"])
    r.main()
    assert "未访问账户" in capsys.readouterr().out
    instruction, materials, selection = r.preflight(r.DOCUMENT)
    assert len(materials) == 10 and all(m.category == "public" for m in materials)
    system, user = r.providers.messages(r.providers.SubscriptionBatch("", materials), instruction)
    wire = system["content"] + "\n材料数组\n" + user["content"]
    assert r.checksum(wire) == r.TRANSPORT and wire in (r.FOLDER / "虚构重传与五问预览.md").read_text()
    assert replay.data["task_id"] not in wire and "task_id" not in wire
    assert r.checked_points(json.dumps({"points": replay.points}), materials) == replay.points
    snapshot = dict(
        stage=r.STAGE,
        batch=r.BATCH,
        sample_digest=r.SAMPLE,
        document_digest=r.DOCUMENT,
        selection_digest=selection,
        provider="chatgpt",
        model="offline-test",
        usage=dict(attempted=True, structure="valid", retries=0),
        points=replay.points,
    )
    write(r.FOLDER / r.OUTPUT, snapshot)
    monkeypatch.setattr(sys, "argv", ["smoke_receipt_replay.py", "--read-back"])
    r.main()
    assert json.loads(capsys.readouterr().out)["verified"] == 5
    for change in [
        dict(batch=replay.first.BATCH),
        dict(document_digest=replay.first.DOCUMENT),
        dict(sample_digest=replay.first.SAMPLE),
        dict(provider="api"),
        dict(extra=True),
        dict(selection_digest="different"),
        dict(usage={**snapshot["usage"], "retries": 1}),
    ]:
        write(r.FOLDER / r.OUTPUT, snapshot | change)
        with pytest.raises(r.Stop):
            r.replay()
    assert not (r.FOLDER / "data").exists()
    assert sha256(replay.prior.read_bytes()).hexdigest() == r.PRIOR_LOG


@pytest.mark.parametrize(
    "case",
    [
        "used_approval",
        "wrong_stage",
        "confirmed",
        "missing_record",
        "tampered",
        "repeat",
        "symlink",
        "hardlink",
        "first_batch_gate",
        "passed",
        "duplicate",
        "extra",
        "missing_log",
        "old_code",
        "receipt",
        "fail_2",
        "fail_4",
        "fail_5",
        "fail_6",
        "fail_10",
    ],
)
def test_no_implicit_renewal_or_incomplete_gate(replay, case):
    r = replay.review
    auth = r.DOCUMENT
    log, prior = replay.log, replay.prior
    if case == "used_approval":
        auth = replay.first.DOCUMENT
    elif case == "wrong_stage":
        r.FLOW.write_text("阶段=阶段2-11\n状态=自检没过")
    elif case == "confirmed":
        r.FLOW.write_text("阶段=阶段2-12\n状态=等验收")
    elif case == "missing_record":
        prior.unlink()
    elif case == "tampered":
        prior.write_bytes(b"other")
    elif case == "repeat":
        prior.write_bytes(prior.read_bytes() * 2)
    elif case == "symlink":
        prior.symlink_to(prior.rename(prior.with_suffix(".copy")))
    elif case == "hardlink":
        prior.with_suffix(".copy").hardlink_to(prior)
    elif case == "first_batch_gate":
        log.write_text(log.read_text().replace("记录早于最近代码改动", "缺冒烟记录"))
    elif case == "passed":
        log.write_text(log.read_text().replace("待验（记录早于最近代码改动）", "有记录"))
    elif case in ("duplicate", "extra"):
        index = 4 if case == "duplicate" else 99
        log.write_text(log.read_text() + f"是否表第 {index} 项：通过\n")
    elif case == "missing_log":
        log.unlink()
    elif case == "old_code":
        import os

        fake = r.PRODUCT / "backend/app/test.py"
        fake.parent.mkdir(parents=True)
        fake.touch()
        later = log.stat().st_mtime_ns + 2_000_000_000
        os.utime(fake, ns=(later, later))
    elif case == "receipt":
        (r.FOLDER / r.OUTPUT).touch()
    else:
        number = case.split("_")[-1]
        log.write_text(log.read_text().replace(f"{number} 项：通过", f"{number} 项：不通过"))
    with pytest.raises(r.Stop):
        r.preflight(auth)
    assert not (r.FOLDER / "data").exists()


@pytest.mark.parametrize(
    "field",
    [
        "app",
        "task_id",
        "restart",
        "extra",
        "count",
        "order",
        "old",
        "part",
        "quote",
        "sender",
        "duplicate",
    ],
)
def test_replay_checks_this_task_and_frozen_parts(replay, field):
    r = replay.review
    data = replay.data
    if field == "count":
        data["items"].pop()
    elif field == "order":
        data["items"].reverse()
    elif field == "old":
        data["items"][0]["quote"] = "旧批次的材料。"
    elif field == "part":
        data["items"][0]["part"] = True
    elif field == "quote":
        data["items"][0]["quote"] += "额外内容"
    elif field == "sender":
        data["items"][0]["recipient"] = "other"
    elif field == "duplicate":
        data["items"][1] = data["items"][0]
    else:
        data[field] = {"app": "0" * 64, "task_id": "", "restart": 1, "extra": "X"}[field]
    write(replay.path, data)
    with pytest.raises(r.Stop):
        r.payload(live=True)


@pytest.mark.parametrize("file", ["重传五问.json", "虚构重传与五问预览.md", "重传回查.json"])
def test_no_file_redirect(replay, file):
    r = replay.review
    path = r.FOLDER / file
    path.symlink_to(path.rename(path.with_suffix(".copy")))
    with pytest.raises(r.Stop):
        r.payload(live=True)


@pytest.mark.parametrize("change", ["sample", "preview", "format", "transport", "extra_field"])
def test_materials_wire_and_format_immutable(replay, monkeypatch, change):
    r = replay.review
    if change in ("sample", "preview"):
        path = r.FOLDER / ("重传五问.json" if change == "sample" else "虚构重传与五问预览.md")
        path.write_bytes(path.read_bytes() + b" ")
    elif change == "format":
        monkeypatch.setattr(r, "SHAPE", {"type": "string"})
    elif change == "extra_field":
        replay.data["email"] = "extra"
        write(replay.path, replay.data)
    else:
        original = r.providers.messages

        def changed(*args):
            system, user = original(*args)
            return system, user | {"role": "system"}

        monkeypatch.setattr(r.providers, "messages", changed)
    with pytest.raises(r.Stop):
        r.preflight(r.DOCUMENT)


@pytest.mark.parametrize(
    "index,wrong", [(0, "暂停收齐"), (1, "5片"), (2, "直接覆盖"), (3, "2片"), (4, "增加一片")]
)
def test_wrong_answer_even_with_right_source(replay, index, wrong):
    r = replay.review
    _, materials, _ = r.payload()
    replay.points[index]["answer"] = wrong
    with pytest.raises(r.Stop):
        r.checked_points(json.dumps({"points": replay.points}), materials)


@pytest.mark.parametrize("field", ["ref", "key", "quote", "extra"])
def test_wrong_citation(replay, field):
    r = replay.review
    _, materials, _ = r.payload()
    replay.points[0][field] = {"ref": "P1", "key": "Q5", "quote": "有删改。", "extra": "其他"}[field]
    with pytest.raises((r.Stop, ValueError)):
        r.checked_points(json.dumps({"points": replay.points}), materials)


@pytest.mark.parametrize("change", ["prior", "task", "provider", "submission"])
def test_reservation_and_guard_are_rechecked(replay, change):
    r = replay.review
    checked = r.preflight(r.DOCUMENT)
    area = r.FOLDER / "data"
    area.mkdir()
    job = SimpleNamespace(id="offline-job", provider=r.Provider.CHATGPT)
    r.reserve(area, r.BATCH, job)
    with pytest.raises(SystemExit):
        r.reserve(area, r.BATCH, job)
    with r.accounts.guard_dispatch(lambda: r.check_reservation(area, job, checked)):
        r.accounts.check_dispatch()
        if change == "prior":
            replay.prior.write_text("changed")
        elif change == "task":
            replay.data["task_id"] = "c" * 32
            write(replay.path, replay.data)
        elif change == "provider":
            job.provider = r.Provider.API
        else:
            job.id = "different"
        with pytest.raises(r.Stop):
            r.accounts.check_dispatch()

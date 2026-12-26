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
    import smoke_news_updates as run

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
    for file in ("快讯五问.json", "虚构快讯与五问预览.md"):
        (root / file).write_bytes((run.FOLDER / file).read_bytes())
    monkeypatch.setattr(run, "FOLDER", root)
    monkeypatch.setattr(run, "FLOW", root / "flow.txt")
    monkeypatch.setattr(run, "EVIDENCE", root / "test-only")
    monkeypatch.setattr(run, "application", lambda: "a" * 64)
    run.FLOW.write_text("阶段=阶段2-11\n状态=自检没过\n")
    run.EVIDENCE.mkdir()
    rows = [f"是否表第 {n} 项：通过" for n in (2, 4, 5, 6, 10)] + ["是否表第 3 项：待验（缺冒烟记录）"]
    log = run.EVIDENCE / "verify-输出.txt"
    log.write_text("\n".join(rows) + "\n")
    materials = run.load_local(root / "快讯五问.json")["materials"]
    statuses = ["superseded", "current", "withdrawn", "current", "current"]
    items = [
        {
            "ref": m["ref"],
            "topic": "弦音-2.2" if n == 2 else "弦音-2.1",
            "status": statuses[n - 1],
            "article_id": f"{n:032x}",
            "article_version": 2,
            "quote": m["text"],
        }
        for n, m in enumerate(materials[:5], 1)
    ]
    data = {"app": "a" * 64, "restart": True, "items": items}
    path = root / "快讯回查.json"
    write(path, data)
    expected = [(4, "330毫秒"), (1, "220毫秒"), (5, "150毫秒"), (3, "410毫秒"), (2, "180毫秒")]
    reply = {
        "points": [
            {"key": f"Q{n}", "ref": f"P{ref}", "answer": ans, "quote": materials[ref - 1]["text"]}
            for n, (ref, ans) in enumerate(expected, 1)
        ]
    }
    return SimpleNamespace(run=run, log=log, data=data, path=path, reply=reply)


def test_only_fixed_wire_and_no_account_on_check(offline, monkeypatch, capsys):
    r = offline.run
    monkeypatch.setattr(sys, "argv", ["smoke_news_updates.py", "--check"])
    r.main()
    assert "未访问账户" in capsys.readouterr().out
    instruction, materials, selection = r.payload(live=True)
    assert len(materials) == 10 and all(x.category == "public" for x in materials)
    assert len(selection) == 64
    system, user = r.providers.messages(r.providers.SubscriptionBatch("", materials), instruction)
    wire = system["content"] + "\n材料数组\n" + user["content"]
    assert r.checksum(wire) == r.TRANSPORT
    assert all(row["article_id"] not in wire for row in offline.data["items"])
    assert all(word not in wire for word in ("article_version", "superseded", "withdrawn"))
    assert not (r.EVIDENCE / "冒烟记录.md").exists()
    assert r.checked_points(json.dumps(offline.reply), materials) == offline.reply["points"]
    assert not (r.FOLDER / "data").exists() and not (r.FOLDER / r.OUTPUT).exists()


@pytest.mark.parametrize(
    "field",
    [
        "extra",
        "restart",
        "app",
        "count",
        "duplicate",
        "order",
        "version_bool",
        "zero",
        "negative",
        "float",
        "extra_item_field",
        "topic",
        "wrong_status",
        "withdrawn",
        "changed_ref",
        "changed_quote",
        "mixed_version",
        "id_size",
        "id_case",
        "missing_field",
        "blank",
    ],
)
def test_local_readback_is_strict_and_cannot_supply_new_content(offline, field):
    r = offline.run
    data = offline.data
    items = data["items"]
    if field == "extra":
        data["unreviewed"] = "no"
    elif field == "restart":
        data["restart"] = 1
    elif field == "app":
        data["app"] = "f" * 64
    elif field == "count":
        items.pop()
    elif field == "duplicate":
        items[4]["article_id"] = items[1]["article_id"]
    elif field == "order":
        items.reverse()
    elif field in ("version_bool", "zero", "negative", "float"):
        items[0]["article_version"] = {"version_bool": True, "zero": 0, "negative": -1, "float": 1.0}[
            field
        ]
    elif field == "extra_item_field":
        items[1]["debug"] = "ignored?"
    elif field == "topic":
        items[1]["topic"] = "弦音-2.1"
    elif field == "mixed_version":
        items[4]["topic"] = "弦音-2.2"
    elif field == "wrong_status":
        items[0]["status"] = "current"
    elif field == "withdrawn":
        items[2]["status"] = "current"
    elif field == "changed_ref":
        items[1]["ref"] = "P3"
    elif field == "changed_quote":
        items[0]["quote"] = items[3]["quote"]
    elif field == "id_size":
        items[0]["article_id"] = "a" * 31
    elif field == "id_case":
        items[0]["article_id"] = "A" * 32
    elif field == "missing_field":
        items[0].pop("quote")
    else:
        items[3] = None
    write(offline.path, data)
    with pytest.raises(r.Stop):
        r.payload(live=True)


@pytest.mark.parametrize("file", ["虚构快讯与五问预览.md", "快讯五问.json", "快讯回查.json"])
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
        path = r.FOLDER / ("虚构快讯与五问预览.md" if change == "preview" else "快讯五问.json")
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
        r.FLOW.write_text("阶段=阶段2-11\n状态=通过\n")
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
    offline.data["items"][0]["article_version"] += 1
    write(offline.path, offline.data)
    with pytest.raises(r.Stop):
        r.check_reservation(area, job, checked)


@pytest.mark.parametrize(
    "field,wrong",
    [
        ("key", "Q5"),
        ("ref", "P5"),
        ("quote", "删改。"),
        ("answer", "220毫秒"),
        ("answer", "330毫秒。"),
        ("answer", "330毫秒 "),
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


def test_readback_binds_this_selection_and_never_contacts_model(offline, monkeypatch, capsys):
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
    monkeypatch.setattr(sys, "argv", ["smoke_news_updates.py", "--read-back"])
    r.main()
    assert json.loads(capsys.readouterr().out)["verified"] == 5
    assert not (r.EVIDENCE / "冒烟记录.md").exists()
    for obj in (
        {**fake, "extra": "unexpected"},
        {**fake, "usage": {**fake["usage"], "request_id": "x"}},
    ):
        write(path, obj)
        with pytest.raises(r.Stop):
            r.replay()
    for key in ("stage", "batch", "provider", "sample_digest", "document_digest", "selection_digest"):
        write(path, {**fake, key: "stale"})
        with pytest.raises(r.Stop):
            r.replay()
    for key, value in (("attempted", False), ("structure", "invalid"), ("retries", 1)):
        write(path, {**fake, "usage": {**fake["usage"], key: value}})
        with pytest.raises(r.Stop):
            r.replay()


@pytest.mark.parametrize("i", range(5))
def test_correct_quote_but_wrong_history_or_vendor_answer(offline, i):
    r = offline.run
    materials = r.payload()[1]
    rows = offline.reply["points"]
    wrong = rows[(i + 1) % 5]
    rows[i] = {**wrong, "key": rows[i]["key"]}
    with pytest.raises(r.Stop):
        r.checked_points(json.dumps(offline.reply), materials)


def test_role_change_even_with_identical_text_blocks_request(offline, monkeypatch):
    r = offline.run
    original = r.providers.messages

    def swapped(*args):
        system, user = original(*args)
        system["role"] = "user"
        return system, user

    monkeypatch.setattr(r.providers, "messages", swapped)
    with pytest.raises(r.Stop):
        r.payload(live=True)

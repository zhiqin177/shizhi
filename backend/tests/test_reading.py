"""End-to-end local API: do not infer a pin's position from text or image equality."""

import json
from hashlib import sha256

import pytest
from library_support import call, consent, upload
from sqlalchemy import delete, select, update
from test_project_topics import active, link, locate, selected
from test_reading_png import GOOD, encode
from test_research_replay import offline

from app.api.routes import logged_in
from app.core.config import OWNER
from app.models.library import Edition, Entry, Origin, ProjectLink
from app.models.reading import ReadingFigure, ReadingPin
from app.repositories.owned import writing

ROOT = "reading/pins"
BODY = "🧭一号\n  原句。\n甲图\n二号\n  原句。\n乙图"
PNG = dict(filename="图例.png", content=encode(GOOD), mime="image/png", rect=[0, 0, 1, 1])
VERSION = dict(version=1, pin_version=1)


def row_ref(t, row):
    proof = call(t, "library/" + row["id"] + "/evidence", version=row["version"])
    return dict(
        id=row["id"],
        version=row["version"],
        edition_id=proof["body"]["edition_id"],
        start=0,
        end=len(BODY),
    )


def prepare(t):
    return row_ref(t, upload(t, "样例.txt", BODY)["entry"])


def save(t, ref, **extra):
    if "project_id" not in ref:
        extra.setdefault("expected_quote", BODY)
    card = call(t, ROOT, "POST", 201, confirm=True, reference=ref, **extra)
    assert set(card) == {"id", "version", "created_at"} and card["version"] == 1
    return ROOT + "/" + card["id"]


def attach(t, pin, status=201, **extra):
    data = call(t, pin + "/figures", "POST", status, **(PNG | dict(confirm=True, version=1) | extra))
    if status == 201:
        return pin + "/figures/" + data["id"]


def pair(t, ref, n):
    start = (BODY.index if n == 0 else BODY.rindex)("  原句。")
    pin = save(t, ref, selection_utf16=[start + 1, start + 6], expected_quote="  原句。")
    a = BODY.index(("甲图", "乙图")[n])
    image = attach(t, pin, caption_range=[a, a + 2], expected_caption=BODY[a : a + 2])
    return pin, image


def test_two_identical_selections_and_images_survive_then_revoke_independently(paths):
    with offline(paths) as t:
        ref = prepare(t)
        a, x = pair(t, ref, 0)
        b, y = pair(t, ref, 1)
        assert a != b and x != y
        assert set(call(t, ROOT)[0]) == {"id", "created_at", "version"}
        assert [row["id"] for row in call(t, ROOT, offset=1, limit=1)] == [a.split("/")[-1]]
    with offline(paths) as t:
        assert len(call(t, ROOT)) == 2
        for n, (pin, figure) in enumerate(((a, x), (b, y))):
            view = call(t, pin, version=1)
            assert view["reference"] == ref and view["kind"] == "original"
            assert not view["span"]["before"] and not view["span"]["after"]
            assert view["span"]["quote"] == "  原句。"
            assert set(view["figures"][0]) == {"id", "created_at", "version"}
            assert "caption" not in view and "content" not in view
            answer = call(t, figure, **VERSION, context=3)
            assert answer["association"] == "user_confirmed"
            assert answer["content"] == encode(GOOD) and answer["sha256"] == sha256(GOOD).hexdigest()
            assert answer["caption"] == ("甲图", "乙图")[n]
            span = answer["pin"]["span"]
            assert span["before"] == ("一号\n", "二号\n")[n]
            assert span["after"] == "\n" + answer["caption"]
            assert span["utf16_start"] == span["start"] + 1
            assert span["utf16_end"] == span["end"] + 1
            assert call(t, pin, version=1, figure_offset=1)["figures"] == []
        call(t, y.replace(b, a), status=404, **VERSION)
        call(t, x, "DELETE", confirm=True, **VERSION)
        call(t, x, status=404, **VERSION)
        assert call(t, a, version=1)["figures"] == []
        assert call(t, y, **VERSION)["caption"] == "乙图"
        call(t, b, "DELETE", confirm=True, version=1)
        call(t, y, status=404, **VERSION)
        assert call(t, "library/" + ref["id"])["body"] == BODY


@pytest.mark.parametrize(
    "changes,status",
    [
        (dict(selection_utf16=[1, 5], expected_quote="任意"), 422),
        (dict(selection_utf16=[2, 4]), 422),
        (dict(selection_utf16=[2, 4], expected_quote="😃"), 409),
        (dict(expected_quote="无关"), 409),
        (dict(selection_utf16=[True, 3]), 422),
        (dict(selection_utf16=[0, 1234]), 422),
        (dict(confirm=1), 422),
        (dict(owner_id="other"), 422),
        (dict(body=BODY), 422),
        (dict(url="https://example.com"), 422),
    ],
)
def test_no_false_associations(user, changes, status):
    call(user, ROOT, "POST", status, **(dict(confirm=True, reference=prepare(user)) | changes))
    assert call(user, ROOT) == []


@pytest.mark.parametrize(
    "changes,status",
    [
        (dict(rect=[0, 0, 2, 1]), 422),
        (dict(rect=[-1, 0, 1, 1]), 422),
        (dict(rect=[0, 1, 1, 0]), 422),
        (dict(rect=[0, 0, 0, 0]), 422),
        (dict(rect=[0, 0, True, 1]), 422),
        (dict(filename="../原图.png"), 422),
        (dict(filename=" 原图.png"), 422),
        (dict(mime="image/jpeg"), 422),
        (dict(content=encode(GOOD) + " "), 422),
        (dict(content=encode(b"invalid")), 422),
        (dict(content="A" * 2_796_208), 413),
        (dict(caption_range=[0, 1], expected_caption="假"), 409),
        (dict(caption_range=[0, 1]), 422),
        (dict(expected_caption="甲图"), 422),
        (dict(caption_range=[0, 999], expected_caption="甲图"), 422),
        (dict(caption="假"), 422),
        (dict(version=2), 409),
        (dict(confirm=False), 422),
    ],
)
def test_png_import_is_atomic(user, changes, status):
    pin = save(user, prepare(user))
    attach(user, pin, status, **changes)
    assert call(user, pin, version=1)["figures"] == []


def test_canonical_body_uses_imported_newlines_and_rejects_file_coordinates(user):
    incoming = BODY.replace("\n", "\n\n")
    ref = row_ref(user, upload(user, "原始.txt", incoming)["entry"])
    assert call(user, "library/" + ref["id"])["body"] == BODY
    wrong = incoming.index("原句。") + 1
    call(
        user,
        ROOT,
        "POST",
        409,
        reference=ref,
        confirm=True,
        selection_utf16=[wrong, wrong + 3],
        expected_quote="原句。",
    )
    pin = save(user, ref, selection_utf16=[wrong - 1, wrong + 2], expected_quote="原句。")
    assert call(user, pin, version=1)["span"]["start"] == BODY.index("原句。")


def test_manual_changes_are_distinct_even_if_original_sentence_is_unmodified(user):
    ref = prepare(user)
    pin, fig = pair(user, ref, 1)
    entry = call(user, "library/" + ref["id"], "PATCH", **consent(ref), body=BODY + "补记")
    call(user, pin, status=409, version=1)
    call(user, fig, status=409, **VERSION)
    attach(user, pin, 409)
    manual = row_ref(user, entry)
    call(user, ROOT, "POST", 409, reference=manual | {"edition_id": ref["edition_id"]}, confirm=True)
    new = save(user, manual)
    assert call(user, new, version=1)["kind"] == "manual"
    call(user, pin, "DELETE", confirm=True, version=1)
    call(user, "library/" + ref["id"], "DELETE", **consent(entry))
    call(user, new, status=404, version=1)
    assert not call(user, ROOT)
    with user.state.db() as db:
        assert not db.scalar(select(ReadingFigure.id))


@pytest.mark.parametrize("damage", ["pin", "origin", "edition", "body", "missing", "new_owner"])
def test_change_without_version_bump_does_not_reuse_earlier_proof(user, damage):
    ref = prepare(user)
    pin, fig = pair(user, ref, 1)
    with writing(user.state.db) as db:
        if damage == "pin":
            db.execute(update(ReadingPin).values(binding="{}"))
        if damage == "origin":
            db.execute(delete(Origin))
        if damage == "edition":
            db.execute(update(Edition).values(body="错版"))
        if damage == "body":
            db.execute(update(Entry).values(body=BODY + "新增"))
        if damage == "missing":
            db.execute(update(Entry).values(missing="缺答"))
        if damage == "new_owner":
            db.execute(update(Entry).values(owner_id="other"))
    status = 404 if damage == "new_owner" else 409
    call(user, pin, status=status, version=1)
    call(user, fig, status=status, **VERSION)
    call(user, pin, "DELETE", confirm=True, version=1)


@pytest.mark.parametrize(
    "field,value", [("original", GOOD + b"X"), ("binding", "{}"), ("fingerprint", "0" * 64)]
)
def test_broken_image_cannot_replace_original(user, field, value):
    pin, fig = pair(user, prepare(user), 0)
    with writing(user.state.db) as db:
        db.execute(update(ReadingFigure).values(**{field: value}))
    call(user, fig, status=409, **VERSION)
    assert call(user, pin, version=1)["span"]["quote"] == "  原句。"
    call(user, fig, "DELETE", confirm=True, **VERSION)


def test_lost_session_wrong_owner_and_stale_delete(user):
    ref = prepare(user)
    pin, img = pair(user, ref, 1)
    call(user, img, "DELETE", 409, confirm=True, version=2, pin_version=1)
    call(user, pin, "DELETE", 409, confirm=True, version=2)
    call(user, pin, status=422, version=1, context=97)
    call(user, pin, status=422)
    call(user, img, status=422, version=1)
    call(user, img, status=409, version=1, pin_version=2)
    call(user, img, status=409, version=2, pin_version=1)
    for route, args in ((pin, dict(version=1)), (img, VERSION)):
        accounts = iter([OWNER, "other"])
        user.client.app.dependency_overrides[logged_in] = accounts.__next__
        call(user, route, status=401, **args)
    user.client.app.dependency_overrides[logged_in] = lambda: "other"
    assert call(user, ROOT) == []
    call(user, pin, status=404, version=1)
    call(user, img, status=404, **VERSION)
    attach(user, pin, 404)
    call(user, pin, "DELETE", 404, confirm=True, version=1)
    call(user, ROOT, "POST", 404, reference=ref, confirm=True)
    user.client.app.dependency_overrides.clear()
    assert call(user, img, **VERSION)["caption"] == "乙图"
    user.client.cookies.clear()
    call(user, pin, status=401, version=1)
    call(user, img, status=401, **VERSION)


@pytest.mark.parametrize("mode", ["pause", "replace", "unlink"])
def test_topic_pin_is_bound_to_the_project_link(user, mode):
    p = active(user)
    link(user, p)
    ref = locate(selected(user, p))
    call(user, ROOT, "POST", 409, confirm=True, reference=ref | {"start": 1})
    pin = save(user, ref)
    assert call(user, pin, version=1)["reference"] == ref
    if mode == "pause":
        call(user, "projects/" + p["id"], "PATCH", state="paused", **consent(p))
    else:
        with writing(user.state.db) as db:
            db.execute(delete(ProjectLink))
            if mode == "replace":
                db.add(ProjectLink(owner_id=OWNER, project_id=p["id"], entry_id=ref["id"]))
    call(user, pin, status=409, version=1)


def test_protection_does_not_expand_image_limit_to_other_endpoints(user):
    pin = save(user, prepare(user))
    call(user, ROOT, "POST", 413, content="A" * 8193)
    attach(user, pin, 413, content="A" * 3_000_000)
    assert not user.calls and not user.accounts.calls
    response = user.client.get("/api/v1/" + pin, params={"version": 1})
    assert response.headers["Cache-Control"] == "no-store"
    assert "content" not in json.dumps(call(user, ROOT))
    user.state.demonstration = True
    attach(user, pin, 403)
    call(user, ROOT, status=401)


@pytest.mark.parametrize("selected", ["first", "second"])
def test_direct_position_cannot_skip_or_mismatch_exact_text(user, selected):
    text = BODY.replace("\n", "\n\n", 1)
    ref = row_ref(user, upload(user, "清理空行.txt", text)["entry"])
    start = (BODY.index if selected == "first" else BODY.rindex)("原句。")
    input_start = (text.index if selected == "first" else text.rindex)("原句。")
    assert start != input_start
    wrong = dict(ref, start=input_start, end=input_start + 3)
    call(user, ROOT, "POST", 422, confirm=True, reference=wrong)
    call(user, ROOT, "POST", 409, confirm=True, reference=wrong, expected_quote="原句。")
    assert call(user, ROOT) == []
    correct = dict(ref, start=start, end=start + 3)
    pin = save(user, correct, expected_quote="原句。")
    assert call(user, pin, version=1)["span"]["start"] == start


def test_favoriting_without_content_change_keeps_saved_position_only(paths):
    with offline(paths) as t:
        ref = prepare(t)
        pin, fig = pair(t, ref, 0)
        current = ref
        for flag in (True, False, True):
            current = call(t, "library/" + ref["id"], "PATCH", **consent(current), favorite=flag)
            assert current["version"] > ref["version"]
            call(t, ROOT, "POST", 409, confirm=True, reference=ref, expected_quote=BODY)
    with offline(paths) as t:
        active = call(t, pin, version=1)
        assert active["reference"] == ref and active["current_version"] == current["version"]
        assert call(t, fig, **VERSION)["caption"] == "甲图"
        entry = call(t, "library/" + ref["id"], "PATCH", **consent(current), body="不同的开头" + BODY)
        call(t, "library/" + ref["id"], "PATCH", **consent(entry), favorite=False)
        call(t, pin, status=409, version=1)
        call(t, fig, status=409, **VERSION)


@pytest.mark.parametrize("patch", [dict(title="换标题"), dict(tags=["再读"]), dict(body=BODY)])
def test_favorite_mixed_with_an_edit_cannot_resume_a_pin(user, patch):
    ref = prepare(user)
    pin, fig = pair(user, ref, 1)
    entry = call(user, "library/" + ref["id"], "PATCH", **consent(ref), favorite=True, **patch)
    call(user, "library/" + ref["id"], "PATCH", **consent(entry), favorite=False)
    call(user, pin, status=409, version=1)
    call(user, fig, status=409, **VERSION)

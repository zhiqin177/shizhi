"""Shared helpers. Exercise the HTTP surface with independent local test instances."""

import base64
import json
import time

import pytest
from conftest import PREFIX


def call(user, route, method="GET", status=200, **data):
    result = user.client.request(
        method, PREFIX + route, **({"params": data} if method == "GET" else {"json": data})
    )
    assert result.status_code == status, (method, route, result.text[:300])
    body = result.json()
    if status >= 400:
        assert set(body) == {"error"} and set(body["error"]) == {"code", "message"}
    return body


def consent(row):
    return dict(version=row["version"], confirm=True)


def upload(user, name, data, category=None, status=200):
    raw = data.encode() if isinstance(data, str) else data
    return call(
        user,
        "library/import",
        "POST",
        status,
        confirm=True,
        filename=name,
        category=category,
        content=base64.b64encode(raw).decode(),
    )


def project(user, name="项目甲", follow=True, **data):
    return call(user, "projects", "POST", 201, confirm=True, name=name, follow=follow, **data)


def grant(user, kind, path=None, project_id=None, automatic=False, status=201):
    return call(
        user,
        "sources",
        "POST",
        status,
        kind=kind,
        confirm=True,
        location=str(path.absolute()) if path else "",
        project_id=project_id,
        automatic=automatic,
    )


def launch(user, source, status=202):
    return call(user, "sources/" + source["id"] + "/sync", "POST", status, **consent(source))


def wait(user, task):
    limit = time.monotonic() + 15
    while time.monotonic() < limit:
        result = call(user, "sync-runs/" + task["id"])
        if result["state"] not in ("queued", "running"):
            return result
        time.sleep(0.015)
    pytest.fail("sync timed out")


def sync(user, source, expected="done"):
    result = wait(user, launch(user, source))
    assert result["state"] == expected, result
    return result["stats"]


def write_export(path, rows, *, inventory=None):
    data = {"messages": rows}
    if inventory is not None:
        data["project_inventory"] = inventory
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def user_message(text, turn="T1", **extra):
    return dict(role="user", text=text, request_id=turn, **extra)


def answer_message(text, turn="T1", **extra):
    return dict(role="assistant", text=text, request_id=turn, **extra)

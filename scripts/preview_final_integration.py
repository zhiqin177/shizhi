"""Offline request policy and adapter for disposable, synthetic fixtures.

Supply an in-process test client bound to fictional data only. This module does
not open a socket or choose a database. It is independent of the personal app
and the more restrictive public demo launchers.
"""

import re
import sys
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.web import HEADERS, error
from app.services import methods as method_catalog
from fastapi import FastAPI, Request, Response

ID = r"[0-9a-f]{32}"
READS = {
    "health",
    "session",
    "session/status",
    "workspace",
    "projects",
    "library",
    "briefs",
    "jobs",
    "news",
    "methods",
    "bookmarks",
    "preferences",
    "phones",
    "settings",
    "sources",
    "materials",
    "discovery/profiles",
    "settings/models",
    "settings/skills",
    "reading/projects",
    "reading/notes",
    "reading/space/settings",
    "reading/space/permissions",
    "reading/space/sessions/current",
    "reading/space/sessions/topics",
}
ACTIONS = {
    "POST": {
        "reading/feed",
        "reading/feed/detail",
        "reading/feed/days",
        "reading/history",
        "reading/history/locate",
        "reading/pins",
        "reading/notes",
        "reading/space/sessions/input",
        "reading/space/sessions/open",
        "library/ask",
        "library/ask/reference",
        "reading/space/settings/preview",
    },
    "PUT": {"reading/history", "reading/space/settings"},
}


def allowed(method, name, body, *, fictional_writer=False):
    if method == "GET":
        return name in READS or bool(
            re.fullmatch(
                rf"(?:projects|library|jobs|news|reading/(?:pins|notes)|sync-runs)/{ID}|library/{ID}/versions(?:/{ID})?",
                name,
            )
        )
    if not isinstance(body, dict):
        return False
    if name in ("preferences", "preferences/pause"):
        keys = {
            ("PUT", "preferences"): {"version", "confirm", "prefer", "reduce", "days"},
            ("DELETE", "preferences"): {"version", "confirm"},
            ("POST", "preferences/pause"): {"paused", "version", "confirm"},
        }
        return body.get("confirm") is True and set(body) == keys.get((method, name))
    if method == "PUT" and re.fullmatch(
        "settings/models/(text|vision|retrieval|rerank)", name
    ):
        return (
            body.get("confirm") is True
            and set(body) == {"choice", "version", "confirm"}
            and body.get("choice") in ("local", "off")
        )
    if name == "settings/skills" or name.startswith("settings/skills/"):
        if body.get("confirm") is not True:
            return False
        fields = {
            "skill",
            "name",
            "description",
            "question",
            "constraints",
            "report_format",
            "confirm",
        }
        if name == "settings/skills/assist":
            return (
                method == "POST"
                and (
                    body.get("mode") == "template"
                    or (
                        fictional_writer
                        and body.get("mode") == "assistant"
                        and body.get("skill") == "research-recall"
                        and body.get("confirm") is True
                        and type(body.get("skill_version")) is int
                    )
                )
                and set(body) <= {"mode", "brief", "confirm", "skill", "skill_version"}
            )
        if name == "settings/skills":
            return method == "POST" and set(body) == fields
        if re.fullmatch(rf"settings/skills/{ID}/preview", name):
            return method == "POST" and set(body) <= {
                "version",
                "confirm",
                "project_id",
                "project_version",
            }
        if re.fullmatch(rf"settings/skills/{ID}", name):
            return (method == "PUT" and set(body) == fields | {"version"}) or (
                method == "DELETE" and set(body) == {"version", "confirm"}
            )
        return False
    if name in ACTIONS.get(method, set()):
        return True
    if method == "POST":
        if re.fullmatch(rf"reading/projects/{ID}/decision", name):
            return body.get("confirm") is True and body.get("action") in (
                "accept",
                "ignore",
                "record",
                "edit",
                "follow",
                "status",
            )
        return bool(re.fullmatch(rf"reading/projects/{ID}/timeline", name))
    if method == "PUT" and re.fullmatch(rf"reading/projects/{ID}/intro", name):
        return body.get("confirm") is True
    if method == "PATCH" and re.fullmatch(rf"projects/{ID}", name):
        return body.get("confirm") is True and set(body) == {
            "name",
            "version",
            "confirm",
        }
    if method == "PATCH" and re.fullmatch(f"library/{ID}", name):
        return set(body) == {"version", "confirm", "favorite"} and isinstance(
            body.get("favorite"), bool
        )
    if method in ("PUT", "DELETE"):
        # Only the bundled method catalogue of this in-memory fictional client.
        # Never accept arbitrary method slugs, recipes or source/model operations.
        if (
            name.startswith("bookmarks/")
            and name.removeprefix("bookmarks/") in method_catalog.builtins()
        ):
            if body.get("confirm") is not True or type(body.get("version")) is not int:
                return False
            if method == "DELETE":
                return set(body) == {"confirm", "version"} and body["version"] > 0
            return (
                body["version"] >= 0
                and set(body)
                in (
                    {"confirm", "version", "project_id"},
                    {"confirm", "version", "project_id", "article_version"},
                )
                and body.get("article_version") is None
                and (
                    body["project_id"] is None
                    or (
                        isinstance(body["project_id"], str)
                        and bool(re.fullmatch(ID, body["project_id"]))
                    )
                )
            )
        return bool(re.fullmatch(rf"(?:bookmarks|reading/notes)/{ID}", name))
    return False


def safe_browser(request):
    host = request.headers.get("host", "")
    return (
        request.client
        and request.client.host == "127.0.0.1"
        and re.fullmatch(r"(?:localhost|127\.0\.0\.1):\d{1,5}", host)
        and request.headers.get("origin") in (None, "http://" + host)
        and request.headers.get("sec-fetch-site") in (None, "same-origin", "none")
    )


def fixture_proxy(client, *, fictional_writer=False):
    adapter = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @adapter.api_route(
        "/api/v1/{name:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE"]
    )
    async def dispatch(request: Request, name: str):
        if not safe_browser(request):
            return error(403, "invalid_origin", "仅允许本机访问。")
        method = request.method
        opts = {}
        if method != "GET":
            if (
                request.headers.get("x-shizhi-action") != "1"
                or request.headers.get("origin") != "http://" + request.headers["host"]
                or request.headers.get("content-type") != "application/json"
                or not re.fullmatch(
                    r"[1-9]\d{0,4}", request.headers.get("content-length", "0")
                )
                or "transfer-encoding" in request.headers
            ):
                return error(403, "demo_only", "请从本机预览页面操作。")
            try:
                opts["json"] = await request.json()
            except ValueError:
                return error(422, "invalid_input", "请重新填写。")
        if not allowed(
            method, name, opts.get("json"), fictional_writer=fictional_writer
        ):
            return error(
                403, "demo_only", "虚构预览已关闭授权、设备、导入、模型和任务操作。"
            )
        # The only upstream is the in-memory TestClient. Never forward request
        # headers, cookies or a user-chosen URL. No auth cookie leaves this process.
        res = client.request(
            method, "/api/v1/" + name, params=request.query_params.multi_items(), **opts
        )
        return Response(
            res.content,
            status_code=res.status_code,
            headers=HEADERS,
            media_type="application/json",
        )

    return adapter

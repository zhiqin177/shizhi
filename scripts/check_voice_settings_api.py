"""Cross the production HTTP gateway twice in a disposable, fictional workspace.

Run with the existing backend test interpreter in a clean checkout after a local
production build. No arguments. No GUI, device enrollment, external service,
installer, reader relay, real application discovery or speech engine is used.
"""

import base64
import json
import os
import secrets
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import httpx

ROOT = Path(__file__).resolve().parents[1]


def only_local(event, args):
    if event == "socket.connect":
        address = args[1]
        if (
            not isinstance(address, tuple)
            or address[0] != "127.0.0.1"
            or address[1] in (8421, 8423)
        ):
            raise RuntimeError("Only the temporary loopback instance is allowed")


def exercise(folder):
    # Do not import app.main, or the test utilities, before isolating the process.
    sys.path[:0] = [
        str(ROOT / "scripts"),
        str(ROOT / "backend"),
        str(ROOT / "backend/tests"),
    ]
    from app.core.config import Paths
    from app.main import create_app
    from app.services import model_choices
    from app.services.desktop_entry import DesktopEntry
    from app.tools import qwen_voice, sentence_vectors
    from app.tools.providers import Reply
    from conftest import FakeAccounts
    from desk_host import api_server, web_server
    from test_authoring_runtime import BRIEF, DRAFT
    from test_library_ask import QUESTION, A, B
    from test_reading_space import question
    from test_voice_permissions import wave

    paths = Paths.local()
    assert paths.data == folder / "data" and paths.env == folder / ".env"
    assert not paths.data.exists() and not paths.env.exists()
    speech = []
    jobs = []
    scanner = Mock(side_effect=RuntimeError("unexpected scan"))
    marker = "虚构问题的原文在哪里？"
    audio = wave(640000)
    voice = "settings/voice"
    transcript = "reading/voice/transcribe"
    meter = "settings/metered"
    author = "settings/skills/model/"
    credential = secrets.token_hex(16)
    qwen_key = secrets.token_hex(20)
    cloud_turns = []
    explanations = []

    def cloud(kind, key, value, check):
        check()
        assert key == qwen_key
        cloud_turns.append(kind)
        if kind == "transcribe":
            assert base64.b64decode(value) == audio[44:]
            return {"text": marker}
        assert kind == "speak" and value == "模拟第一段。\n这里是最后一句。"
        return {"audio": base64.b64encode(b"\x04\x00" * 4800).decode(), "text": value}

    requests = 0
    seen = []

    def recognize(pcm):
        if pcm is None:
            speech.append(0)
            return "ready"
        assert pcm == audio[44:]
        speech.append(len(pcm))
        return marker

    vectors = []

    def distance(mode, raw=b""):
        sample = {"revision": 3, "dimension": 512}
        if mode == "--check":
            assert not raw
            return sample
        data = json.loads(raw)
        assert mode == "--distances" and set(data) == {
            "dimension",
            "revision",
            "query",
            "rows",
        }
        assert data["query"] == QUESTION and set(data["rows"]) == {A, B}
        vectors.append(len(data["rows"]))
        return dict(sample, distances=[0.8, 0.02])

    def generate(job, cfg, usage):
        jobs.append(job.provider)
        assert job.provider == "chatgpt"
        return Reply(json.dumps(DRAFT, ensure_ascii=False), usage)

    def call(path, method="GET", body=None, status=200, *, raw=False):
        nonlocal requests
        uri = "/api/v1/" + ("" if raw else "desk/") + path
        response = client.request(method, uri, json=body)
        if response.status_code != status:
            raise AssertionError((path, method, status, response.status_code))
        requests += 1
        assert (
            credential not in response.text
            and invite not in response.text
            and qwen_key not in response.text
        )
        result = response.json()
        if status >= 400:
            assert result["error"]["code"]
        return result

    def setting(key, previous, value):
        return call(
            key,
            "PUT",
            {"enabled": value, "confirm": True, "revision": previous["revision"]},
        )

    off = packet = final = saved_style = None
    for first in (True, False):
        accounts = FakeAccounts()
        app = create_app(
            paths,
            accounts=accounts,
            generate=generate,
            discoverer=scanner,
            legacy_ui=False,
        )
        with ExitStack() as stack:
            stack.enter_context(
                patch.object(sentence_vectors, "_request", side_effect=distance)
            )
            stack.enter_context(
                patch.object(model_choices, "ocr_available", return_value=False)
            )
            stack.enter_context(patch.object(qwen_voice, "run", side_effect=cloud))
            api = stack.enter_context(api_server(app, 0))
            assert urlsplit(api).port not in (8421, 8423)
            stack.enter_context(
                patch.object(app.state.mac_speech, "run", side_effect=recognize)
            )
            address, _ = stack.enter_context(web_server(api, demo=False, port=0))
            assert urlsplit(address).port not in (8421, 8423)
            app.state.desktop_entry = DesktopEntry(api, address, demo=False)
            stack.callback(app.state.desktop_entry.close)
            invite = app.state.config.read().invite
            client = stack.enter_context(
                httpx.Client(
                    base_url=address,
                    trust_env=False,
                    timeout=12,
                    headers={
                        "Origin": address,
                        "Sec-Fetch-Site": "same-origin",
                        "X-Shizhi-Action": "1",
                    },
                )
            )
            call(voice, status=401)
            call("settings/models/summary", status=401)
            call("session", "POST", {"invite_code": invite}, raw=True)
            config = call("settings")
            grant = call(voice)
            scan = call("discovery")
            assert not scan["scan_enabled"] and not scan["apps"]
            assert not config["metered_allowed"] and not config["enabled"]
            if not first:
                assert packet is not None and off is not None and final is not None
                assert call("reading/space/sessions/current") == final
                assert grant == off and not grant["enabled"]
                assert scan["scan_locations"] == ["personal"] and config["has_key"]
                call(transcript, "POST", packet, 403)
                assert call("settings/skills")["model_authoring"]["state"] == "ready"
                assert not scanner.called and not accounts.calls
                qs = call("settings/voice/qwen")
                assert not qs["enabled"] and not qs["has_key"] and not qs["metered"]
                assert saved_style == call("reading/space/settings")
                restored = call("settings/models/summary")
                assert (
                    next(i for i in restored["items"] if i["task"] == "vision")[
                        "selected"
                    ]
                    == "local"
                )
                seen.extend(
                    ["restart-preserves-revocations", "restart-style-and-models"]
                )
                continue

            assert not grant["enabled"] and not config["has_key"]
            # Verify the deployed document headers without a browser or microphone.
            for page, allowed in (("/today", True), ("/library", False)):
                result = client.get(page)
                assert result.status_code == 200
                expected = "microphone=(self)" if allowed else "microphone=()"
                assert expected in result.headers["permissions-policy"]
                assert "connect-src 'self'" in result.headers["content-security-policy"]
            seen.append("document-policy")
            # Exercise the actual deployed routes. After saving the whole form,
            # the previous form must be rejected without invoking any provider.
            models = "settings/models"
            overview = call(models + "/summary")
            assert all(row["selected"] == "off" for row in overview["items"])
            catalog = call(models)
            assert config["revision"] == catalog["revision"]
            batch = {
                "confirm": True,
                "revision": catalog["revision"],
                "items": [
                    {"task": row["task"], "choice": "local", "version": row["version"]}
                    for row in catalog["items"]
                ],
            }
            assert len(batch["items"]) == 4
            saved_models = call(models, "PUT", batch)
            assert all(i["selected"] == "local" for i in saved_models["items"])
            call(models, "PUT", batch, 409)
            assert call(models) == saved_models and call("settings") == config
            assert not accounts.calls and not jobs and not cloud_turns and not vectors
            style = "reading/space/settings"
            original = call(style)
            wanted = dict(
                original["preferences"],
                paper="night",
                theme="dark",
                font="kai",
                font_size=23,
                line_height=1.74,
            )
            saved_style = call(
                style,
                "PUT",
                {
                    "confirm": True,
                    "version": original["version"],
                    "preferences": wanted,
                },
            )
            assert saved_style["preferences"] == wanted
            assert saved_style["preview"]["background"] == "#363B42"
            assert call(style) == saved_style
            seen.extend(["model-summary-and-batch-conflict", "reader-style-roundtrip"])
            granted = setting(voice, grant, True)
            assert granted == call(voice) and granted["enabled"]
            form = {"confirm": True, "revision": granted["revision"]}
            assert call("reading/voice/check", "POST", form)["engine"] == "mac-local"
            packet = {**form, "wav": base64.b64encode(audio).decode()}
            assert call(transcript, "POST", packet) == {
                "revision": granted["revision"],
                "engine": "mac-local",
                "text": marker,
            }
            assert "recording" in {
                row["key"] for row in call("reading/space/permissions")["allowed"]
            }
            assert not jobs
            qs_path = "settings/voice/qwen"
            qt = "reading/voice/qwen/"
            qs = call(qs_path)
            assert not qs["enabled"] and not qs["metered"] and not qs["has_key"]
            qs = call(
                qs_path,
                "PUT",
                {
                    "confirm": True,
                    "enabled": True,
                    "revision": qs["revision"],
                    "key": qwen_key,
                },
            )
            record = {
                "kind": "transcribe",
                "wav": packet["wav"],
                "microphone": granted["revision"],
            }
            call(qt + "preview", "POST", dict(record, revision=qs["revision"]), 403)
            cfg = setting(meter, qs, True)
            record["revision"] = cfg["revision"]
            scheduled = call(qt + "preview", "POST", record)
            assert (
                scheduled["milliseconds"] == 20000
                and not scheduled["text"]
                and not cloud_turns
            )
            assert call(qt + "cancel", "POST", {"id": scheduled["id"]})["cancelled"]
            call(
                qt + "confirm",
                "POST",
                {"id": scheduled["id"], "confirm": True, "accept_metered": True},
                409,
            )
            assert not cloud_turns
            scheduled = call(qt + "preview", "POST", record)
            consent = {"id": scheduled["id"], "confirm": True, "accept_metered": True}
            call(qt + "confirm", "POST", dict(consent, accept_metered=False), 403)
            assert not cloud_turns
            answer = call(qt + "confirm", "POST", consent)
            assert answer["transcript"] == marker and not answer["audio"]
            call(qt + "confirm", "POST", consent, 409)
            say = {
                "kind": "speak",
                "text": "模拟第一段。\n这里是最后一句。",
                "revision": cfg["revision"],
            }
            proposed = call(qt + "preview", "POST", say)
            assert proposed["text"] == say["text"]
            out = call(qt + "confirm", "POST", dict(consent, id=proposed["id"]))
            assert (
                base64.b64decode(out["audio"]) == b"\x04\x00" * 4800
                and not out["transcript"]
            )
            stale = call(qt + "preview", "POST", say)
            cfg = setting(meter, cfg, False)
            call(qt + "confirm", "POST", dict(consent, id=stale["id"]), 409)
            assert cloud_turns == ["transcribe", "speak"]
            call(
                qs_path,
                "PUT",
                {
                    "confirm": True,
                    "enabled": False,
                    "revision": cfg["revision"],
                    "clear": True,
                },
            )
            config = call("settings")
            assert not config["metered_allowed"] and not config["has_key"]
            assert call("home/organizer/latest") == {"latest": None}
            assert call("settings/skills/receivers") == [] and call("skill-tasks") == []
            seen.extend(
                [
                    "qwen-20s-explicit-one-turn",
                    "qwen-readback-newline",
                    "qwen-revoke-cancel-clear",
                    "empty-installed-recipients",
                    "public-organizer-empty",
                ]
            )
            current = "reading/space/sessions/current"
            initial = call(current)
            assert initial["dialogue"] is None
            for index, content in enumerate((A, B)):
                call(
                    "library/import",
                    "POST",
                    {
                        "confirm": True,
                        "filename": f"虚构纸艺{index}.md",
                        "content": base64.b64encode(content.encode()).decode(),
                        "category": None,
                    },
                )
            before = call("library/ask", "POST", {"q": QUESTION})
            assert len(before["items"]) == 2 and not vectors
            order = next(
                i for i in call("settings/models")["items"] if i["task"] == "rerank"
            )
            preference = call(
                "settings/models/rerank",
                "PUT",
                {"choice": "embedding", "version": order["version"], "confirm": True},
            )
            assert preference["selected"] == "embedding" and not vectors
            sorted_result = call("library/ask", "POST", {"q": QUESTION})
            assert sorted_result == dict(
                before, items=list(reversed(before["items"]))
            ) and vectors == [2]
            seen.append("synthetic-vectors-with-verified-source")

            item = sorted_result["items"][0]
            ref = {k: item[k] for k in ("id", "version", "edition_id", "start", "end")}
            target = call(
                "reading/pins",
                "POST",
                {"reference": ref, "expected_quote": item["quote"], "confirm": True},
                201,
            )
            draft = question(
                {"pin_id": target["id"], "pin_version": target["version"]},
                initial["version"],
                question=QUESTION,
                scope="selection",
                mode="transcript",
                transcript_confirmed=True,
            )
            assert draft["question"] == QUESTION != marker
            submit = "reading/space/sessions/input"
            call(submit, "POST", dict(draft, transcript_confirmed=False), 422)
            assert call(current) == initial
            final = call(submit, "POST", draft)
            assert final["dialogue"]["processing"] == "local"
            turn = final["dialogue"]["turns"][0]
            assert (
                turn["question"] == QUESTION
                and turn["citation"]["quote"] == item["quote"]
            )
            assert marker not in json.dumps(final, ensure_ascii=False)
            call(submit, "POST", draft, 409)
            seen.append("edited-confirmed-transcript-only-and-verified-citation")
            off = setting(voice, granted, False)
            call(transcript, "POST", packet, 403)
            call(voice, "PUT", {**form, "enabled": True}, 409)
            assert {"recording", "upload"} <= {
                row["key"] for row in call("reading/space/permissions")["blocked"]
            }
            seen.extend(
                [
                    "grant-and-check",
                    "20s-pcm-via-proxy",
                    "no-automatic-question",
                    "stale-denied",
                ]
            )

            saved = call(
                "discovery/locations",
                "PUT",
                {
                    "version": scan["version"],
                    "confirm": True,
                    "locations": ["personal"],
                },
            )
            assert (
                not scanner.called
                and not saved["scan_enabled"]
                and saved["scan_locations"] == ["personal"]
            )
            seen.append("location-without-scan")

            address_fields = {
                "base_url": "https://fictional.example.com/v1",
                "model": "sample-model",
            }
            cfg = call(
                "settings/api",
                "PUT",
                dict(
                    address_fields,
                    enabled=True,
                    revision=config["revision"],
                    api_key=credential,
                ),
            )
            assert cfg["has_key"] and cfg["enabled"] and not cfg["metered_allowed"]
            cfg = setting(meter, cfg, True)
            assert cfg["metered_allowed"]
            cfg = setting(meter, cfg, False)
            assert not cfg["metered_allowed"]
            cfg = call(
                "settings/api",
                "PUT",
                dict(address_fields, enabled=False, revision=cfg["revision"]),
            )
            assert not cfg["enabled"] and cfg["has_key"] and not jobs
            seen.append("independent-api-and-paid-permission")

            skill = "open-technology"
            category = next(
                r for r in call("settings/skills")["builtin"] if r["skill"] == skill
            )
            enabled = call(
                "skills/" + skill,
                "PUT",
                {"version": category["version"], "enabled": True, "confirm": True},
            )
            assert enabled["enabled"]
            preview = call(
                "settings/skills/builtin/preview",
                "POST",
                {
                    "version": enabled["version"],
                    "skill": skill,
                    "subject": "虚构项目的公开许可",
                    "public_only": True,
                    "confirm": True,
                },
            )
            assert not preview["sent"] and not jobs
            seen.append("builtin-local-preview")
            option = next(
                m for m in call("settings/models")["items"] if m["task"] == "text"
            )
            pref = call(
                "settings/models/text",
                "PUT",
                {"choice": "chatgpt", "confirm": True, "version": option["version"]},
            )
            data = {"skill": skill, "skill_version": enabled["version"], "brief": BRIEF}
            plan = call(author + "preview", "POST", data)
            assert plan["preference_version"] == pref["version"] and not jobs
            data["id"] = plan["id"]
            consent = {
                **data,
                "confirm": True,
                "public_only": True,
                "accept_metered": False,
            }
            call(
                author + "confirm", "POST", {**consent, "brief": "另一条虚构需求"}, 409
            )
            assert not jobs
            call(author + "confirm", "POST", consent, 202)
            for _ in range(60):
                reply = call(author + "result", "POST", data)
                if reply["status"] != "pending":
                    break
                time.sleep(0.02)
            assert reply["status"] == "done" and reply["proposal"]["draft"] == dict(
                skill=skill, **DRAFT
            )
            call(author + "confirm", "POST", consent, 409)
            assert len(jobs) == 1 and not accounts.calls and not scanner.called
            seen.append("skill-one-confirmation-one-simulated-response")
            source = {
                "kind": "turn",
                "session_version": final["version"],
                "dialogue_id": final["dialogue"]["id"],
                "dialogue_version": final["dialogue"]["version"],
                "turn_id": turn["id"],
                "number": 1,
                "entry_version": item["version"],
            }
            model_path = "reading/companion/model/"
            check = call(model_path + "preview", "POST", {"source": source})
            assert check["materials"] == [
                {"ref": "Q", "text": QUESTION},
                {"ref": "E1", "text": item["quote"]},
            ]

            def interpret(job, cfg, usage, exact=item["quote"]):
                from app.tools.providers import CompanionBatch

                assert isinstance(job, CompanionBatch)
                explanations.append(job.provider)
                return Reply(
                    json.dumps(
                        {
                            "answer": "虚构解读。",
                            "citations": [{"ref": "E1", "quote": exact}],
                        }
                    ),
                    usage,
                )

            app.state.agent.generate = interpret
            token = {k: check[k] for k in ("id", "binding")}
            consent = dict(token, confirm=True, public_only=True, accept_metered=False)
            call(model_path + "confirm", "POST", consent, 202)
            for _ in range(80):
                reply = call(model_path + "result", "POST", token)
                if reply["status"] != "pending":
                    break
                time.sleep(0.025)
            assert (
                reply["status"] == "done"
                and reply["interpretation"]["citations"][0]["quote"] == item["quote"]
            )
            call(model_path + "confirm", "POST", consent, 409)
            assert explanations == ["chatgpt"]
            seen.append("companion-explicit-quote-and-one-simulated-response")

    assert (
        speech == [0, 640000]
        and len(jobs) == 1
        and not scanner.called
        and vectors == [2]
    )
    for p in paths.data.rglob("*"):
        if p.is_file():
            raw = p.read_bytes()
            assert (
                marker.encode() not in raw
                and audio[:1100] not in raw
                and qwen_key.encode() not in raw
                and credential.encode() not in raw
            )
    seen.append("no-raw-speech-in-database")
    print(
        json.dumps(
            {
                "cases": seen,
                "api_requests": requests,
                "account_calls": 0,
                "simulated_model": len(jobs),
                "simulated_qwen": cloud_turns,
                "simulated_interpretations": len(explanations),
                "simulated_speech_pcm_bytes": speech,
                "scans": scanner.call_count,
                "device": False,
            },
            ensure_ascii=False,
        )
    )


def main():
    if (
        len(sys.argv) != 1
        or not __debug__
        or not (ROOT / "frontend/.next/shizhi-ready").is_file()
    ):
        raise SystemExit(
            "Run after building an isolated checkout, without arguments or -O."
        )
    sys.addaudithook(only_local)
    with TemporaryDirectory(prefix="shizhi-voice-api-") as tmp:
        base = Path(tmp).resolve()
        for name in ("home", "instance", "tmp"):
            (base / name).mkdir(mode=0o700)
        isolated = {
            "HOME": str(base / "home"),
            "TMPDIR": str(base / "tmp"),
            "SHIZHI_INSTANCE_DIR": str(base / "instance"),
            "PATH": os.environ["PATH"],
            "LANG": "en_US.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "CI": "1",
            "NEXT_TELEMETRY_DISABLED": "1",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        }
        with patch.dict(os.environ, isolated, clear=True):
            exercise(base / "instance")


if __name__ == "__main__":
    main()

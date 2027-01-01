"""Reduce approved local transcripts to speaker turns. Never fall back to whole event bodies."""

import io
import json
import re
from collections.abc import Iterable
from itertools import islice

from app.services.research import Message, digest, timestamp
from app.services.research_permissions import approval_event, assessment_event
from app.tools.documents import ReadIssue


def string(value):
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        text = str(value)[:256]
        return "" if re.search(r"[\ud800-\udfff]", text) else text
    return ""


def block_text(content, role):
    """Only public text blocks. Reasoning, files, tools, URLs in metadata and control rows stay out."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, dict):
        if content.get("content_type") in ("text", "multimodal_text") and isinstance(
            content.get("parts"), list
        ):
            content = content["parts"]
        elif "content_type" in content:
            return ""
        else:
            content = [content]
    if not isinstance(content, list):
        return ""
    pieces = []
    allowed = {
        "text",
        "plain_text",
        "input_text" if role == "user" else "output_text",
        "PROMPT" if role == "user" else "RESPONSE",
    }
    if len(content) > 512:
        return ""
    for b in content:
        if isinstance(b, str):
            pieces.append(b)
        elif isinstance(b, dict) and string(b.get("type", b.get("kind", "text"))) in allowed:
            if any(
                b.get(k)
                for k in (
                    "thought",
                    "thinking",
                    "reasoning",
                    "toolCallId",
                    "tool_use_id",
                    "tool_call_id",
                    "functionCall",
                    "functionResponse",
                    "hidden",
                    "is_hidden",
                )
            ):
                continue
            val = b.get("text", b.get("content"))
            if isinstance(val, str):
                pieces.append(val)
    return "\n".join(pieces).strip()


def decoded(raw):
    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8-sig")
        return json.loads(raw)
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise ReadIssue("history_format") from None


def speaker(row):
    author = row.get("author")
    if isinstance(author, dict):
        author = author.get("role", author.get("kind"))
    explicit = row.get("role", row.get("sender"))
    alias = {
        "human": "user",
        "user": "user",
        "assistant": "assistant",
        "bot": "assistant",
        "ai": "assistant",
        "model": "assistant",
        "agent": "assistant",
        "gemini": "assistant",
    }
    if (
        explicit
        and author
        and isinstance(author, str)
        and alias.get(string(author).lower()) != alias.get(string(explicit).lower())
    ):
        return None
    return alias.get(string(explicit or author or row.get("type")).lower())


def envelopes(doc, namespace):
    """Traverse known conversation containers, never arbitrary nested data."""
    if isinstance(doc, dict) and isinstance(doc.get("conversations"), list):
        doc = doc["conversations"]
    groups = (
        doc
        if isinstance(doc, list)
        and any(
            isinstance(x, dict) and any(k in x for k in ("mapping", "messages", "chat_messages"))
            for x in doc
        )
        else [doc]
    )
    if len(groups) > 1500:
        raise ReadIssue("too_large")
    for i, group in enumerate(groups):
        if isinstance(group, list):
            yield namespace, group
            continue
        if not isinstance(group, dict):
            continue
        thread = digest(
            namespace, string(group.get("conversation_id") or group.get("uuid") or group.get("id")) or i
        )
        mapping = group.get("mapping")
        if isinstance(mapping, dict):
            # Follow only the active branch; never pair two branches by display order.
            cursor = string(group.get("current_node"))
            if not cursor:
                parents = {string(x.get("parent")) for x in mapping.values() if isinstance(x, dict)}
                leaves = set(mapping) - parents
                if len(leaves) != 1:
                    raise ReadIssue("history_format")
                cursor = next(iter(leaves))
            seen = set()
            rows = []
            while cursor:
                if cursor in seen or len(seen) >= 15000:
                    raise ReadIssue("history_format")
                seen.add(cursor)
                node = mapping.get(cursor)
                if not isinstance(node, dict):
                    raise ReadIssue("history_format")
                msg = node.get("message")
                if isinstance(msg, dict):
                    rows.append({**msg, "id": msg.get("id") or cursor})
                cursor = string(node.get("parent"))
            yield thread, reversed(rows)
        else:
            rows = group.get("messages", group.get("chat_messages", group.get("entries")))
            if isinstance(rows, list):
                yield thread, rows
            elif speaker(group):
                yield thread, [group]


CONTROL_EVENTS = (
    "system",
    "developer",
    "tool",
    "tool_result",
    "tool_use",
    "tool_call",
    "reasoning",
    "thinking",
    "summary",
    "instructions",
    "function_call",
    "function_call_output",
    "function",
    "tool_output",
    "commentary",
    "thought",
    "metadata",
    "analysis",
    "system_prompt",
    "agent_progress",
)


def control(event):
    metadata = event.get("metadata")
    return (
        event.get("type") in CONTROL_EVENTS
        or any(
            event.get(k)
            for k in (
                "isMeta",
                "isSidechain",
                "isCompactSummary",
                "isError",
                "is_hidden",
                "hidden",
                "tool_calls",
                "tool_call_id",
                "function_call",
                "is_tool_result",
                "is_thought",
            )
        )
        or event.get("phase") not in (None, "final_answer", "final")
        or event.get("channel") in ("analysis", "commentary", "tool", "reasoning")
        or event.get("recipient") not in (None, "all", "user", "assistant")
        or event.get("stop_reason") in ("tool_use", "tool_calls", "max_tokens")
        or (
            isinstance(metadata, dict)
            and (
                metadata.get("is_visually_hidden_from_conversation")
                or metadata.get("is_user_system_message")
            )
        )
    )


def event_body(row, kind):
    if control(row):
        return None
    tag = row.get("type")
    if kind == "codex" or tag in ("response_item", "event_msg", "turn_context"):
        nested = row.get("payload")
        if tag != "response_item" or not isinstance(nested, dict) or nested.get("type") != "message":
            return None
        return nested
    if kind == "deepseek":
        data = row.get("data")
        return data.get("message", data) if isinstance(data, dict) else None
    if isinstance(row.get("message"), dict) and (not row.get("role") or "content" not in row):
        return row["message"]
    return row


TRANSCRIPT_ROWS = 30_000


def _export_rows(rows, active):
    # Control events use physical space, not the budget for human/bot text.
    # Keep absolute positions and parent associations across raw windows.
    stream = iter(rows)
    for _ in range(120):
        if active:
            active()
        page = islice(stream, TRANSCRIPT_ROWS)
        count = 0
        for row in page:
            count += 1
            yield row
        if count < TRANSCRIPT_ROWS:
            return
    if any(True for _ in islice(stream, 1)):
        raise ReadIssue("scan_limit")


def messages(rows: Iterable, kind, namespace, stamp, issue, *, offset=0, active=None):
    result = []
    parents = {}
    last_turn = ""
    incompatible = False
    base = namespace
    if kind == "export":
        rows = _export_rows(rows, active)
    for idx, row in enumerate(rows, start=offset):
        if kind != "export" and idx - offset >= TRANSCRIPT_ROWS:
            issue("incomplete")
            break
        if not isinstance(row, dict):
            incompatible = True
            # Never bridge a corrupt line with an unrelated answer.
            last_turn = ""
            parents.clear()
            namespace = digest(base, "gap", idx)
            continue
        tag = row.get("type")
        if tag == "turn_context":
            context = row.get("payload")
            last_turn = string(context.get("turn_id")) if isinstance(context, dict) else ""
            continue
        event = event_body(row, kind)
        if not isinstance(event, dict) or (event is not row and control(event)):
            continue
        role = speaker(event)
        if not role:
            continue
        if (
            event is not row
            and (row.get("role") or tag in ("user", "assistant"))
            and speaker(row) != role
        ):
            continue
        content = event.get("content", event.get("parts", event.get("fragments", event.get("text"))))
        if content is None and isinstance(event.get("message"), str):
            content = event["message"]
        if isinstance(content, dict) and isinstance(content.get("fragments"), list):
            content = content["fragments"]
        if isinstance(content, list) and any(
            isinstance(b, dict) and b.get("type") in ("tool_result", "tool_use", "tool_call")
            for b in content
        ):
            continue
        text = block_text(content, role)
        if not text:
            if role == "user":
                namespace = digest(base, "unreadable", idx)
                last_turn = ""
            continue
        if role == "user" and re.match(
            r"(?:# AGENTS\.md instructions|<environment_context>|<permissions |<system-reminder>|<local-command-|<command-name>|<turn_aborted>|<user_instructions>|<INSTRUCTIONS>|<ide_opened_file>|<ide_selection>|<skill>|──── From: ORCA_SESSION_ID:)",
            text,
            re.I,
        ):
            continue
        if re.search(
            r"</?(?:think|thinking|tool_use|tool_result|reasoning|system-reminder)(?:\s[^>]*)?>",
            text,
            re.I,
        ):
            continue
        when = timestamp(
            row.get("timestamp")
            or row.get("time")
            or event.get("created_at")
            or event.get("create_time")
            or event.get("createdAt")
            or event.get("timestamp")
            or event.get("timestampMs")
            or row.get("ts")
            or event.get("ts")
        )
        session = string(
            row.get("sessionId")
            or row.get("session_id")
            or row.get("conversation_id")
            or row.get("chat_id")
        )
        thread = digest(namespace, session) if session else namespace
        key = string(
            row.get("uuid")
            or row.get("id")
            or event.get("id")
            or event.get("message_id")
            or row.get("messageId")
        )
        ref = digest(thread, role, key or (str(when) if when else idx), text if not key else "")
        request = string(
            row.get("request_id") or row.get("turn_id") or row.get("turnId") or event.get("turn_id")
        )
        if kind == "codex" or tag == "response_item":
            request = request or last_turn
        if kind not in ("claude", "codex") and not request:
            request = string(row.get("requestId"))
        parent = string(row.get("parentId") or row.get("parentUuid") or row.get("parent_id"))
        if role == "assistant" and parent:
            # An unknown or contradictory parent must never bind to a nearby question.
            linked = parents.get((thread, parent))
            if linked is None or (request and linked and linked != request):
                request = "unlinked-" + ref
            elif linked:
                request = linked
        if role == "user" and key and kind in ("workbuddy", "claude"):
            request = request or key
        if role == "assistant" and kind in ("workbuddy", "claude") and not request:
            # Only a direct parent, never another branch or an intermediate tool call.
            request = parent or "unlinked-" + ref
        if role == "user" and key:
            parents[thread, key] = request
        complete = not any(
            e.get("truncated")
            or e.get("complete") is False
            or e.get("status")
            in (
                "pending",
                "partial",
                "generating",
                "streaming",
                "failed",
                "cancelled",
                "in_progress",
                "interrupted",
                "error",
            )
            for e in (event, row)
        )
        if len(text) > 120000 or re.search(r"[\ud800-\udfff]", text):
            complete = False
            text = ""
        if len(result) >= TRANSCRIPT_ROWS:
            raise ReadIssue("too_large")
        anonymous = kind == "export" and role == "user" and not (request or key or when)
        result.append(
            Message(
                thread,
                ref,
                role,
                text,
                when,
                idx,
                digest(thread, request) if request else "",
                complete=complete,
                fallback_at=0 if when else stamp,
                anonymous=anonymous,
                legacy_first=digest(thread, role, 0, text) if anonymous else "",
                approval=approval_event(row, event, row.get("data"), content),
                assessment=assessment_event(row, event, row.get("data"), content),
            )
        )
    if incompatible:
        issue("incomplete")
    return result


def export_lines(data, key, issue):
    # JSON Lines files can contain one turn per line or one whole conversation per line.
    current = []
    group = 0
    for i, line in enumerate(json_lines(io.BytesIO(data), issue)):
        if i >= 30000:
            raise ReadIssue("too_large")
        if isinstance(line, dict) and any(
            k in line for k in ("mapping", "messages", "chat_messages", "conversations")
        ):
            if current:
                yield digest(key, group), current
                current = []
            yield from envelopes(line, digest(key, "conversation", i))
            group = i + 1
        else:
            current.append(line)
    if current:
        yield digest(key, group), current


def export_messages(data, item, key, stamp, issue, *, active=None):
    if item.suffix.lower() == ".json":
        groups = envelopes(decoded(data), key)
    else:
        groups = export_lines(data, key, issue)
    result = []
    for thread, rows in groups:
        result.extend(messages(rows, "export", thread, stamp, issue, active=active))
        if len(result) > 30000:
            raise ReadIssue("too_large")
    if not result:
        raise ReadIssue("history_format")
    return result


def json_lines(rows, issue):
    for line in rows:
        if not line.strip():
            continue
        if len(line) > 4 * 1024 * 1024:
            issue("incomplete")
            yield None
            continue
        try:
            yield decoded(line)
        except ReadIssue:
            issue("incomplete")
            yield None

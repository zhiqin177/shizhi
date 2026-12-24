"""Installation inventory. This module has no reference to user history locations or readers."""

import hashlib
import os
import plistlib
import re
import stat
from pathlib import Path
from typing import NamedTuple
from xml.parsers.expat import ExpatError

from app.tools import app_icons
from app.tools.documents import ReadIssue, pinned_directory, private_text, read_bytes


class Product(NamedTuple):
    title: str
    native: str | None
    scope: str


EXPORT = "选择自己导出的对话或报告。不会尝试登录、解密或抓取云端记录。"
DIRECT = {
    "orca": Product("Orca", "orca", "只收已建立本机索引的研究问答。项目跟进另选。"),
    "grok": Product(
        "Grok Bot", "grok_daily", "按所选频率检查本机日报，默认每天 09:00。普通聊天不收录。"
    ),
    "codex": Product(
        "ChatGPT · Codex",
        "codex_history",
        "仅限本机 Codex 会话中的研究问答。其他 ChatGPT 对话可选导出文件。",
    ),
    "claude": Product(
        "Claude Code", "claude_history", "只收 Claude Code 主会话中的研究问答，跳过子任务与工具输出。"
    ),
    "deepseek": Product(
        "DeepSeek Harness",
        "deepseek_history",
        "只读 DeepSeek Harness 的本机会话，跳过附件、工具输出与推理过程。",
    ),
    "workbuddy": Product(
        "WorkBuddy", "workbuddy_history", "只读本机项目会话中的研究问答。不读取工作文件，不跟进项目。"
    ),
    "qwen": Product(
        "千问工作台", "qwen_history", "只读 QwenWork 本机消息表中的问答。跳过设置、凭据与已删除的会话。"
    ),
    "gemini_cli": Product(
        "Gemini CLI",
        "gemini_history",
        "只收 Gemini CLI 本机保存的会话问答。其他 Gemini 对话请单独导出。",
    ),
}

# The desktop clients, their CLI and a browser with a similar name need not share a history.
ALIASES = {
    "orca": ("Orca", "com.stablyai.orca"),
    "grok": ("Grok Bot", "com.anysphere.sand"),
    "codex": ("Codex", "com.openai.codex"),
    "deepseek": ("DeepSeek Harness", "com.deepseek.dsh"),
    "workbuddy": ("WorkBuddy", "com.tencent.workbuddy.mac"),
    "qwen": ("QwenWorkCN", "QwenWork", "千问工作台", "cn.qwenwork.desktop.mac"),
    "claude": ("Claude Code",),
    "gemini_cli": ("Gemini CLI",),
    "chatgpt": ("ChatGPT", "com.openai.chat"),
    "deepseek_app": ("DeepSeek", "深度求索"),
    "claude_app": ("Claude", "com.anthropic.claudefordesktop"),
    "gemini": ("Gemini", "com.google.GeminiMacOS"),
    "kimi": ("Kimi", "Kimi 智能助手", "com.moonshot.kimichat"),
    "doubao": ("豆包", "Doubao", "com.bot.neotix.doubao"),
    "antigravity": ("Antigravity", "com.google.antigravity"),
    "antigravity_ide": ("Antigravity IDE", "com.google.antigravity-ide"),
    "aside": ("Aside", "at.studio.AsideBrowser"),
    "qianwen": ("千问", "Qwen", "通义千问"),
    "yuanbao": ("腾讯元宝", "Yuanbao"),
    "chatglm": ("智谱清言", "Zhipu", "ChatGLM"),
    "wenxin": ("文心一言", "文小言", "Ernie Bot"),
    "doubao_mars": ("扣子", "Coze", "Coze Studio"),
    "cherry": ("Cherry Studio", "CherryStudio"),
    "chatbox": ("Chatbox", "Chatbox AI"),
    "lobe": ("LobeChat", "Lobe Chat", "LobeHub"),
    "cursor": ("Cursor", "com.todesktop.230313mzl4w4u92"),
    "mscopilot": ("Microsoft Copilot", "Copilot"),
    "lmstudio": ("LM Studio", "LMStudio"),
    "mistral": ("Le Chat", "Mistral", "Mistral Vibe"),
    "grok_app": ("Grok",),
    "zed": ("Zed",),
    "trae": ("Trae", "TRAE CN", "TRAE SOLO", "Trae CN"),
    "opencode": ("OpenCode", "OpenCode Desktop"),
    "codebuddy": ("CodeBuddy", "CodeBuddy CN"),
    "minimax": ("MiniMax", "MiniMax Agent"),
    "ollama": ("Ollama", "com.ollama.ollama"),
    "copaw": ("CoPaw", "CoPaw Desktop"),
    "openclaw": ("OpenClaw", "OpenClaw Desktop"),
    "raycast": ("Raycast", "com.raycast.macos"),
    "perplexity": ("Perplexity", "Perplexity AI"),
    "otherkit": ("AnythingLLM", "AnythingLLM Desktop"),
    "notebook": ("NotebookLM",),
    "codium": ("Windsurf", "Codeium"),
    "ima": ("ima", "ima.copilot", "腾讯 ima"),
    "monica": ("Monica", "Monica AI"),
    "comet": ("Comet", "Comet Browser"),
    "youmind": ("YouMind",),
    "deepchat": ("DeepChat", "Deep Chat"),
    "chatwise": ("ChatWise",),
    "dayflow": ("Dayflow",),
    "warp": ("Warp",),
    "kiro": ("Kiro",),
    "qoder": ("Qoder",),
    "manus": ("Manus",),
    "gpt4all": ("GPT4All",),
    "alexa": ("Alexa",),
    "jan": ("Jan",),
    "poe": ("Poe",),
    "msty": ("Msty",),
    "goose": ("Goose",),
    "chatlab": ("ChatLab",),
    "genspark": ("Genspark",),
    "devin": ("Devin",),
    "augment": ("Augment",),
    "codestory": ("Aide",),
    "aider": ("Aider",),
    "cline": ("Cline",),
    "droid": ("Factory Droid",),
    "hermes": ("Hermes Agent",),
    "openwebui": ("Open WebUI",),
    "dia": ("Dia",),
    "atlas": ("ChatGPT Atlas", "Atlas AI"),
    "kimi_cli": ("Kimi CLI",),
    "pi": ("Pi Coding Agent",),
    "gemini_code": ("Gemini Code Assist",),
}
CLI = {
    "codex": "codex",
    "claude": "claude",
    "gemini": "gemini_cli",
    "dsh": "deepseek",
    "aider": "aider",
    "opencode": "opencode",
    "openclaw": "openclaw",
    "goose": "goose",
    "kimi": "kimi_cli",
    "qwen": "qianwen",
    "qoder": "qoder",
    "kiro-cli": "kiro",
    "codebuddy": "codebuddy",
    "cursor-agent": "cursor",
    "ollama": "ollama",
    "droid": "droid",
    "cline": "cline",
    "auggie": "augment",
    "hermes": "hermes",
    "vibe": "mistral",
    "copilot": "mscopilot",
    "trae": "trae",
    "workbuddy": "workbuddy",
}
MATCH = {s.casefold(): key for key, names in ALIASES.items() for s in names}
MAX_APPS = 128
EXTRA = re.compile(
    r"(?:^|[ ._-])(?i:AI|GPT|LLM|AIGC|chatbot)(?:$|[ ._-])|[a-z](?:AI|GPT|LLM)$|智能助手|大模型|智能体|人工智能|AI助手"
)


LOCATIONS = ("system", "personal", "commands")


def installed_applications(locations):
    """Build the list from selected groups, never from a path supplied by a browser."""
    if not locations or not set(locations).issubset(LOCATIONS):
        raise ValueError("未选择有效的安装位置")
    home = Path.home()
    apps = []
    bins = []
    if "system" in locations:
        apps.extend((Path("/Applications"), Path("/Applications/Utilities")))
    if "personal" in locations:
        apps.extend((home / "Applications", home / "Applications/Chrome Apps.localized"))
    if "commands" in locations:
        bins.extend(
            (
                Path("/opt/homebrew/bin"),
                Path("/usr/local/bin"),
                home / ".local/bin",
                home / "bin",
                home / ".bun/bin",
                home / ".npm-global/bin",
            )
        )
    return scan(apps, bins, icon_reader=app_icons.read)


def identify(name, bundle):
    key = MATCH.get(bundle.casefold()) if isinstance(bundle, str) and "." in bundle else None
    key = key or MATCH.get(name.casefold())
    if key:
        return key, (DIRECT[key].title if key in DIRECT else ALIASES[key][0])
    if (
        len(name) <= 36
        and re.fullmatch(r"[\w .·+-]+", name)
        and EXTRA.search(name)
        and not private_text(name)
        and not re.search(r"\d{7,}|[a-fA-F0-9]{12}|(?:api|private)[_-]?key", name, re.I)
    ):
        return "extra_" + hashlib.sha256(name.casefold().encode()).hexdigest()[:24], name
    return None


def scan(app_folders, bin_folders, *, icon_reader=None):
    """Look only at bundle identifiers and named executable entries. Never run or import them."""
    found = {}
    bundles = {}
    partial = False
    for folder in app_folders:
        try:
            fd = pinned_directory(folder)
        except FileNotFoundError:
            continue
        except (OSError, ReadIssue):
            partial = True
            continue
        try:
            with os.scandir(fd) as files:
                for i, item in enumerate(files):
                    if i >= 3000 or len(found) >= MAX_APPS:
                        partial = True
                        break
                    if (
                        item.name.startswith(".")
                        or not item.name.endswith(".app")
                        or not item.is_dir(follow_symlinks=False)
                    ):
                        continue
                    bundle = ""
                    try:
                        raw = read_bytes(folder / item.name / "Contents/Info.plist", 512 * 1024)
                        info = plistlib.loads(raw)
                        if isinstance(info, dict):
                            bundle = info.get("CFBundleIdentifier", "")
                    except (
                        OSError,
                        ValueError,
                        ReadIssue,
                        ExpatError,
                        plistlib.InvalidFileException,
                        TypeError,
                        OverflowError,
                        IndexError,
                        RecursionError,
                    ):
                        pass
                    result = identify(item.name[:-4], bundle)
                    if result:
                        found[result[0]] = result[1]
                        # A CLI match must never replace a desktop app's artwork.
                        bundles.setdefault(result[0], folder / item.name)
        except OSError:
            partial = True
        finally:
            os.close(fd)
    for folder in bin_folders:
        try:
            fd = pinned_directory(folder)
        except FileNotFoundError:
            continue
        except (OSError, ReadIssue):
            partial = True
            continue
        try:
            for cmd, key in CLI.items():
                try:
                    entry = os.stat(cmd, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                except OSError:
                    partial = True
                    continue
                if stat.S_ISLNK(entry.st_mode) or (
                    stat.S_ISREG(entry.st_mode) and entry.st_mode & 0o111
                ):
                    found[key] = DIRECT[key].title if key in DIRECT else ALIASES[key][0]
        finally:
            os.close(fd)
    ordered = sorted(found.items(), key=lambda it: (it[0] not in DIRECT, it[1].casefold()))
    names = dict(ordered[:MAX_APPS])
    partial = partial or len(ordered) > MAX_APPS
    if icon_reader is None:
        return names, partial
    icons = icon_reader({key: bundles[key] for key in names if key in bundles})
    return {
        key: {"title": title, **({"icon": icons[key]} if key in icons else {})}
        for key, title in names.items()
    }, partial

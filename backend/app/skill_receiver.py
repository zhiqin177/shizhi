"""拾知 · 仅限本机的指定收件端。终端进入 backend 后运行 python -m app.skill_receiver --help。"""

import argparse
import getpass
import json
import os
import sqlite3
import sys
import warnings
from pathlib import Path

from app.core.config import BACKEND, Paths
from app.core.errors import AppError
from app.schemas.skill_receiving import Body, Delivery
from app.services.skill_enrollment import CAP, administer, private_file, save_private, unsafe
from app.services.skill_receiver_host import request

GUIDE = """
先在正式桌面复制本机备用邀请码并退出拾知。安装只需一次，按提示在本机隐藏输入，绝不把码写入参数。
安装示例（收件凭据放在本人专用目录，不能覆盖已有文件）
  python -m app.skill_receiver install --role specialist --target research-team --credential "$HOME/.shizhi-inbox/research.key" --confirm
统筹选 coordinator。开发会话选 orca，另加 --project-id 指定一个跟进中的项目。每个别名仅一个授权。
重新打开正式桌面，核对收件端和任务，确认送入本机队列。下列命令均须加入同一个 --credential 参数。
  waiting                         列出尚未签收的任务编号
  read --task-id 任务编号 --out "$HOME/.shizhi-inbox/task.json"    保存指令，尚未签收
  ack --receipt "$HOME/.shizhi-inbox/task.json" --confirm        核对后签收
  offer --receipt "$HOME/.shizhi-inbox/task.json" --confirm      从标准输入读一条 JSON，提交待核对
分片格式示例 {"part":1,"total":1,"quote":"虚构原话。","locator":"虚构样例第 1 页"}
总数未知时 total 填 null。每片仍须本人在桌面核对。收件端不会代发、运行指令或批准分片。
任务可在桌面即时撤销。停用整个收件端请先退出拾知，再运行
  python -m app.skill_receiver revoke --role specialist --target research-team --confirm
Orca 撤销时也写相同的 --project-id。disable --confirm 停用全部收件端，重新安装不会恢复旧任务。
"""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Do not let an unexpected argument become a logged credential or quotation.
        self.exit(2, "请核对命令参数，运行 python -m app.skill_receiver --help 查看用法。\n")


def parser():
    cli = Parser(
        description=__doc__, epilog=GUIDE, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = cli.add_subparsers(dest="action", required=True)
    for op in ("install", "revoke", "disable", "waiting", "read", "ack", "offer"):
        item = sub.add_parser(op, allow_abbrev=False)
        if op in ("install", "revoke"):
            item.add_argument("--role", choices=["specialist", "coordinator", "orca"], required=True)
            item.add_argument("--target", required=True)
            item.add_argument("--project-id")
        if op not in ("disable", "revoke"):
            item.add_argument("--credential", type=Path, required=True)
        if op == "read":
            item.add_argument("--task-id", required=True)
            item.add_argument("--out", type=Path, required=True)
        if op in ("ack", "offer"):
            item.add_argument("--receipt", type=Path, required=True)
        if op not in ("waiting", "read"):
            item.add_argument("--confirm", action="store_true", required=True)
    return cli


def _password():
    if not sys.stdin.isatty():
        raise unsafe()
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("请在本机输入备用邀请码（不回显） ")


def execute(args, paths):
    action = args.action
    if action in ("install", "revoke", "disable"):
        recipient = (
            None
            if action == "disable"
            else {
                "role": args.role,
                "target": args.target,
                "project_id": args.project_id,
            }
        )
        administer(
            paths,
            action,
            recipient,
            getattr(args, "credential", None),
            password=_password(),
            confirm=args.confirm,
        )
        return {"operation": action, "changed": True, "restart_required": True}
    data = {"action": action}
    if action == "read":
        data["task_id"] = args.task_id
    if action in ("ack", "offer"):
        receipt = Delivery.model_validate_json(private_file(args.receipt))
        if not args.confirm or not receipt.binding or receipt.state != "queued":
            raise unsafe()
        data.update(task_id=receipt.task_id, binding=receipt.binding)
        if action == "offer":
            if sys.stdin.isatty():
                raise AppError("invalid_input", "请通过标准输入传入单条 JSON 分片。", 422)
            raw = sys.stdin.buffer.read(CAP + 1)
            if len(raw) > CAP:
                raise unsafe()
            data["fragment"] = Body.model_validate_json(raw).model_dump()
    response = request(paths, args.credential, data)
    if action == "read":
        if response["delivery"] is None:
            return {"saved": False, "acknowledged": True}
        save_private(args.out, json.dumps(response["delivery"], ensure_ascii=False).encode())
        return {"saved": True, "acknowledged": False}
    return response


def receiver_paths() -> Paths:
    # The installed desktop imports Python code from the pinned bundle but
    # supplies storage from the outer project. Never initialize a second DB.
    package = BACKEND.parent
    if package.name != ".local-desktop" or os.environ.get("SHIZHI_INSTANCE_DIR"):
        return Paths.local()
    project = package.parent
    if (
        not (package / "frontend/local-release.json").is_file()
        or package.resolve(strict=True) != package
        or (project / "backend").is_symlink()
    ):
        raise unsafe()
    return Paths(project / "data", project / "backend/.env")


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = execute(args, receiver_paths())
    except AppError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    except (
        OSError,
        RuntimeError,
        sqlite3.Error,
        KeyError,
        ValueError,
        EOFError,
        getpass.GetPassWarning,
    ):
        print("收件操作未完成，请核对拾知运行状态、授权、私有文件和参数。", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

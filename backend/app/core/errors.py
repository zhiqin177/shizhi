from dataclasses import dataclass


@dataclass
class AppError(Exception):
    code: str
    message: str
    status: int = 400


def conflict() -> AppError:
    return AppError("stale_preview", "内容或配置已变化，请刷新并重新预览。", 409)


def unavailable() -> AppError:
    return AppError("unavailable", "暂时无法完成操作，请稍后再试。", 503)

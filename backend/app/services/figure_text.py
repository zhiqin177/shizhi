"""OCR never substitutes for the current original. Don't retain or infer text."""

import base64
import subprocess
from threading import BoundedSemaphore

from app.core.errors import AppError
from app.schemas import figure_text as spec
from app.schemas.reading import FigureView
from app.tools import figure_text
from app.tools.documents import private_text

_slot = BoundedSemaphore(1)


def inspect(source: FigureView) -> spec.FigureTextResult | None:
    if min(source.width, source.height) < 100:
        return None
    if not _slot.acquire(blocking=False):
        raise AppError("ocr_busy", "本机正在识别另一张图，请稍后再试。", 429)
    try:
        payload = figure_text.recognize(base64.b64decode(source.content, validate=True))
        if len(payload) > 262144:
            return None
        result = spec.FigureTextResult.model_validate_json(payload, strict=True)
        if (result.width, result.height) != (source.width, source.height):
            return None
        return result
    except (ValueError, OSError, subprocess.SubprocessError):
        return None
    finally:
        _slot.release()


def answer(source: FigureView, result: spec.FigureTextResult | None) -> spec.Text:
    if result:
        merged = "".join(box.text for box in result.boxes)
        if (
            len(merged) > 32768
            or private_text(merged)
            or any(private_text(box.text) for box in result.boxes)
        ):
            result = None
    if result is None:
        status, message = "unavailable", "本机未能安全识别这张图，请查看原图。"
    elif not result.boxes:
        status, message = "empty", "没有识别出文字，请查看原图。"
    else:
        status, message = "recognized", "以下是本机识别的文字，可能有误。请对照原图核实。"
    return spec.Text(
        pin_id=source.pin.id,
        pin_version=source.pin.version,
        figure_id=source.id,
        version=source.version,
        reference=source.pin.reference,
        current_version=source.pin.current_version,
        sha256=source.sha256,
        width=source.width,
        height=source.height,
        rect=source.rect,
        caption_range=source.caption_range,
        result=result,
        status=status,
        message=message,
    )

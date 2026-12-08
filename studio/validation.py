from __future__ import annotations

import io
import math

from PIL import Image, UnidentifiedImageError

from studio.errors import StudioError

IMAGE_SIZES = {"1024x1024", "2048x2048"}
VIDEO_MODES = {"t2v", "i2v", "flf"}
CAPTION_LIMIT = 4000
LYRICS_LIMIT = 20000
SEED_MAX = 18446744073709551615
CLIP_SECONDS = frozenset({15, 30, 60})
FULL_SONG_MIN = 180
FULL_SONG_MAX = 300
DURATION_MODES = frozenset({"clip", "full_song"})
MIME_BY_FORMAT = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
ROLE_LABEL = {"reference": "参考图片", "first": "首帧图片", "last": "末帧图片"}


def parse_music_request(body: object) -> dict:
    if not isinstance(body, dict):
        raise StudioError("BAD_JSON", "请求 JSON 必须是对象。", 400)
    unknown = set(body) - {"caption", "lyrics", "max_duration", "seed", "duration_mode", "target_duration_seconds"}
    if unknown:
        raise StudioError("INPUT_INVALID", "请求包含不支持的字段。", 422)
    parsed = {
        "caption": _caption(body.get("caption")),
        "lyrics": _lyrics(body.get("lyrics", "")),
    }
    mode, target = _requested_duration(body)
    if mode is not None and target is not None:
        parsed["duration_mode"] = mode
        parsed["target_duration_seconds"] = target
        parsed["max_duration"] = float(target)
        if "max_duration" in body:
            _require_matching_max_duration(body.get("max_duration"), target)
    else:
        parsed["max_duration"] = _max_duration(body.get("max_duration"))
    if "seed" in body:
        parsed["seed"] = _seed(body.get("seed"))
    return parsed


def duration_choice(mode: object, seconds: object) -> tuple[str, int]:
    if not isinstance(mode, str) or mode not in DURATION_MODES:
        raise StudioError("INPUT_INVALID", "duration_mode 只能是 clip 或 full_song。", 422)
    if type(seconds) is not int:
        raise StudioError("INPUT_INVALID", "target_duration_seconds 必须是整数秒。", 422)
    if mode == "clip" and seconds not in CLIP_SECONDS:
        raise StudioError("INPUT_INVALID", "clip 的 target_duration_seconds 只能是 15、30 或 60。", 422)
    if mode == "full_song" and not FULL_SONG_MIN <= seconds <= FULL_SONG_MAX:
        raise StudioError("INPUT_INVALID", "full_song 的 target_duration_seconds 必须是 180 到 300 之间的整数秒。", 422)
    return str(mode), seconds


def derived_duration(max_duration: float) -> tuple[str | None, int | None]:
    """Map an exact legacy second count onto clip or full_song. Other values stay free-form."""
    if isinstance(max_duration, bool) or not isinstance(max_duration, (int, float)):
        return None, None
    try:
        number = float(max_duration)
    except (OverflowError, ValueError):
        return None, None
    if not math.isfinite(number):
        return None, None
    nearest = round(number)
    if abs(number - nearest) > 1e-9:
        return None, None
    if nearest in CLIP_SECONDS:
        return "clip", nearest
    if FULL_SONG_MIN <= nearest <= FULL_SONG_MAX:
        return "full_song", nearest
    return None, None


def parse_image_request(body: object) -> tuple[str, str]:
    if not isinstance(body, dict):
        raise StudioError("BAD_JSON", "请求 JSON 必须是对象。", 400)
    unknown = set(body) - {"prompt", "size"}
    if unknown:
        raise StudioError("INPUT_INVALID", "请求包含不支持的字段。", 422)
    return _prompt(body.get("prompt"), 4000), _image_size(body.get("size"))


def parse_video_request(
    mode: str,
    prompt: str,
    first: tuple[str, bytes] | None,
    last: tuple[str, bytes] | None,
    limit: int,
) -> tuple[str, str, tuple[str, bytes] | None, tuple[str, bytes] | None]:
    if mode not in VIDEO_MODES:
        raise StudioError("INPUT_INVALID", "视频模式仅支持文生、图生和首末帧。", 422)
    text = _prompt(prompt, 2000)
    if mode == "t2v":
        if first or last:
            raise StudioError("INPUT_INVALID", "文生视频不接收参考图。", 422)
        return mode, text, None, None
    if mode == "i2v":
        if last:
            raise StudioError("INPUT_INVALID", "图生视频只接收一张参考图。", 422)
        if not first:
            raise StudioError("INPUT_INVALID", "请先上传参考图片。", 422)
        return mode, text, inspect_image(first[0], first[1], "reference", limit), None
    if not first:
        raise StudioError("INPUT_INVALID", "请上传首帧图片。", 422)
    if not last:
        raise StudioError("INPUT_INVALID", "请上传末帧图片。", 422)
    return (
        mode,
        text,
        inspect_image(first[0], first[1], "first", limit),
        inspect_image(last[0], last[1], "last", limit),
    )


def inspect_image(content_type: str, raw: bytes, role: str, limit: int) -> tuple[str, bytes]:
    label = ROLE_LABEL[role]
    if not raw:
        raise StudioError("INPUT_INVALID", f"{label}是空的。", 422)
    if len(raw) > limit:
        raise StudioError("INPUT_INVALID", f"{label}不能超过 12MB。", 422)
    declared = (content_type or "").split(";", 1)[0].strip().lower()
    if declared == "image/jpg":
        declared = "image/jpeg"
    if declared and declared not in set(MIME_BY_FORMAT.values()):
        raise StudioError("INPUT_INVALID", f"{label}只能是 PNG、JPG 或 WebP。", 422)
    try:
        with Image.open(io.BytesIO(raw)) as image:
            image.verify()
        with Image.open(io.BytesIO(raw)) as image:
            mime = MIME_BY_FORMAT.get(image.format or "")
            width, height = image.size
            if mime is None:
                raise StudioError("INPUT_INVALID", f"{label}只能是 PNG、JPG 或 WebP。", 422)
            if width < 256 or height < 256 or width > 5760 or height > 5760 or not 0.4 <= (width / height) <= 2.5:
                raise StudioError("INPUT_INVALID", f"{label}的边长或宽高比超出支持范围。", 422)
    except StudioError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise StudioError("INPUT_INVALID", f"{label}无法识别。", 422) from exc
    if declared and declared != mime:
        raise StudioError("INPUT_INVALID", f"{label}的格式和文件内容不一致。", 422)
    return mime, raw


def _caption(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StudioError("INPUT_INVALID", "曲风描述不能为空。", 422)
    text = value.strip()
    if len(text) > CAPTION_LIMIT:
        raise StudioError("INPUT_INVALID", f"曲风描述长度必须在 1 到 {CAPTION_LIMIT} 个字符之间。", 422)
    return text


def _lyrics(value: object) -> str:
    if not isinstance(value, str):
        raise StudioError("INPUT_INVALID", "歌词必须是字符串。", 422)
    if len(value) > LYRICS_LIMIT:
        raise StudioError("INPUT_INVALID", f"歌词长度不能超过 {LYRICS_LIMIT} 个字符。", 422)
    return value


def _requested_duration(body: dict) -> tuple[str | None, int | None]:
    has_mode = "duration_mode" in body
    has_target = "target_duration_seconds" in body
    if not has_mode and not has_target:
        return None, None
    if not has_mode or not has_target:
        raise StudioError("INPUT_INVALID", "duration_mode 和 target_duration_seconds 必须同时提供。", 422)
    return duration_choice(body.get("duration_mode"), body.get("target_duration_seconds"))


def _require_matching_max_duration(value: object, target: int) -> None:
    number = _max_duration(value)
    if abs(number - float(target)) > 1e-9:
        raise StudioError("INPUT_INVALID", "max_duration 与 duration_mode、target_duration_seconds 冲突。", 422)


def _max_duration(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise StudioError("INPUT_INVALID", "最大时长必须在 0.04 到 360 秒之间。", 422)
    try:
        number = float(value)
    except (OverflowError, ValueError) as exc:
        raise StudioError("INPUT_INVALID", "最大时长必须在 0.04 到 360 秒之间。", 422) from exc
    if not math.isfinite(number) or number < 0.04 or number > 360:
        raise StudioError("INPUT_INVALID", "最大时长必须在 0.04 到 360 秒之间。", 422)
    return number


def _seed(value: object) -> str:
    if not isinstance(value, str) or not value.isascii() or not value.isdigit():
        raise StudioError("INPUT_INVALID", "种子必须是 0 到 18446744073709551615 的十进制数字。", 422)
    try:
        number = int(value, 10)
    except ValueError as exc:
        raise StudioError("INPUT_INVALID", "种子必须是 0 到 18446744073709551615 的十进制数字。", 422) from exc
    if number < 0 or number > SEED_MAX:
        raise StudioError("INPUT_INVALID", "种子必须是 0 到 18446744073709551615 的十进制数字。", 422)
    return str(number)


def _prompt(value: object, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StudioError("INPUT_INVALID", "提示词不能为空。", 422)
    text = value.strip()
    if len(text) > limit:
        raise StudioError("INPUT_INVALID", f"提示词长度必须在 1 到 {limit} 个字符之间。", 422)
    return text


def _image_size(value: object) -> str:
    if value not in IMAGE_SIZES:
        raise StudioError("INPUT_INVALID", "图片尺寸仅支持 1024x1024 和 2048x2048。", 422)
    return str(value)

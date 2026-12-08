from __future__ import annotations

import re
from datetime import datetime, timezone

from studio.errors import StudioError
from studio.validation import IMAGE_SIZES, _max_duration, _seed, duration_choice

BROWSER_ID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
TASK_ID = re.compile(r"^[0-9a-f]{32}$")
MODES = {"image": {"t2i"}, "video": {"t2v", "i2v", "flf"}, "music": {"t2m"}}
PROMPT_LIMIT = {"image": 4000, "video": 2000, "music": 4000}
ITEM_FIELDS = {
    "task_id",
    "media_type",
    "mode",
    "prompt",
    "created_at",
    "size",
    "duration",
    "lyrics",
    "max_duration",
    "seed",
    "duration_mode",
    "target_duration_seconds",
}


def parse_import(body: dict) -> tuple[str, list[dict]]:
    browser_id = body.get("browser_id")
    if not isinstance(browser_id, str) or BROWSER_ID.fullmatch(browser_id) is None:
        raise StudioError("INPUT_INVALID", "浏览器标识无效。", 422)
    items = body.get("items")
    if not isinstance(items, list) or not items or len(items) > 100:
        raise StudioError("INPUT_INVALID", "一次最多导入 100 条历史。", 422)
    return browser_id, [_item(item) for item in items]


def page_window(media_type: object, limit: object, offset: object) -> tuple[str, int, int]:
    if media_type not in MODES:
        raise StudioError("INPUT_INVALID", "历史类型无效。", 422)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise StudioError("INPUT_INVALID", "历史分页参数无效。", 422)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0 or offset > 100000:
        raise StudioError("INPUT_INVALID", "历史分页参数无效。", 422)
    return str(media_type), limit, offset


def _item(item: object) -> dict:
    if not isinstance(item, dict):
        raise StudioError("INPUT_INVALID", "历史记录无效。", 422)
    if set(item) - ITEM_FIELDS:
        raise StudioError("INPUT_INVALID", "历史记录包含不支持的字段。", 422)
    media = item.get("media_type")
    mode = item.get("mode")
    if not isinstance(media, str) or mode not in MODES.get(media, set()):
        raise StudioError("INPUT_INVALID", "历史记录的类型或模式无效。", 422)
    task_id = item.get("task_id")
    if not isinstance(task_id, str) or TASK_ID.fullmatch(task_id) is None:
        raise StudioError("INPUT_INVALID", "任务编号无效。", 422)
    prompt = item.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt.strip()) > PROMPT_LIMIT[media]:
        raise StudioError("INPUT_INVALID", "历史记录的描述无效。", 422)
    return {
        "task_id": task_id,
        "media_type": media,
        "mode": mode,
        "prompt": prompt.strip(),
        "params": _params(media, item),
        "created_at": _created_at(item.get("created_at")),
    }


def _params(media: str, item: dict) -> dict:
    if media == "image":
        _reject_extra(item, {"size"})
        if item.get("size") not in IMAGE_SIZES:
            raise StudioError("INPUT_INVALID", "图片尺寸仅支持 1024x1024 和 2048x2048。", 422)
        return {"size": item["size"]}
    if media == "video":
        _reject_extra(item, {"duration"})
        if "duration" in item and item.get("duration") not in (None, 5):
            raise StudioError("INPUT_INVALID", "视频历史时长无效。", 422)
        return {"duration": 5}
    _reject_extra(item, {"lyrics", "max_duration", "seed", "duration_mode", "target_duration_seconds"})
    lyrics = item.get("lyrics", "")
    if not isinstance(lyrics, str) or len(lyrics) > 20000:
        raise StudioError("INPUT_INVALID", "歌词必须是字符串。", 422)
    has_mode = _present(item, "duration_mode")
    has_target = _present(item, "target_duration_seconds")
    if has_mode != has_target:
        raise StudioError("INPUT_INVALID", "duration_mode 和 target_duration_seconds 必须同时提供。", 422)
    max_duration = _max_duration(item.get("max_duration"))
    params: dict = {"lyrics": lyrics, "max_duration": max_duration}
    if has_mode:
        mode, target = duration_choice(item.get("duration_mode"), item.get("target_duration_seconds"))
        if abs(max_duration - float(target)) > 1e-9:
            raise StudioError("INPUT_INVALID", "max_duration 与 duration_mode、target_duration_seconds 冲突。", 422)
        params["duration_mode"] = mode
        params["target_duration_seconds"] = target
    if _present(item, "seed"):
        params["seed"] = _seed(item.get("seed"))
    return params


def _reject_extra(item: dict, allowed: set[str]) -> None:
    for key in ("size", "duration", "lyrics", "max_duration", "seed", "duration_mode", "target_duration_seconds"):
        if key in allowed or not _present(item, key):
            continue
        raise StudioError("INPUT_INVALID", "历史记录包含不支持的字段。", 422)


def _present(item: dict, key: str) -> bool:
    return key in item and item.get(key) not in (None, "")


def _created_at(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 40:
        raise StudioError("INPUT_INVALID", "历史时间无效。", 422)
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise StudioError("INPUT_INVALID", "历史时间无效。", 422) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

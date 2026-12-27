"""本地媒体清单。相册与采集进程共用同一把写锁，商品台账始终独立。"""

import json
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .normalize import compact


DEFAULT_COLOR = "__default__"
DEFAULT_DIR = Path(__file__).resolve().parents[2] / ".local/experimental_v3/media"
_MEDIA_NAME = re.compile(r"[0-9a-f]{64}\.(?:webp|wav|mp3|ogg|m4a|flac)")
_LOCK = threading.Lock()
_BASIC_COLORS = {
    "pink": "粉色", "white": "白色", "black": "黑色", "blue": "蓝色",
    "green": "绿色", "gray": "灰色", "grey": "灰色", "purple": "紫色",
    "silver": "银色", "red": "红色", "orange": "橙色", "yellow": "黄色",
}


def media_dir(path=None) -> Path:
    return Path(path or os.getenv("KEYMIND_MEDIA_V3_DIR") or DEFAULT_DIR).resolve()


def validate_media_name(name: str) -> bool:
    return isinstance(name, str) and _MEDIA_NAME.fullmatch(name) is not None


def normalize_color(value: str | None) -> str:
    """仅合并明确同义的基础色，保留联名款、渐变、拼色等完整名称。"""
    name = compact(value or "")
    if name in ("", "未知", "未注明", "不详", "无", "unknown", "none", "null", "n/a"):
        return DEFAULT_COLOR
    if re.fullmatch(r"[粉白黑蓝绿灰紫银红橙黄]色?(?:款|版本)?", name):
        return name[0] + "色"
    return _BASIC_COLORS.get(name, name)


def entry_key(model_id: str, color_key: str = DEFAULT_COLOR) -> str:
    return f"{model_id}::{normalize_color(color_key)}"


def touch(entry: dict):
    entry["updated_at"] = datetime.now(timezone.utc).isoformat()


def new_entry(model_id, brand, model_name, color_key, appearance_3d) -> dict:
    entry = dict(
        entry_key=entry_key(model_id, color_key), model_id=model_id, brand=brand,
        model_name=model_name, color_key=normalize_color(color_key), candidates=[],
        selected_photo_sha=None, studio_render_sha=None, studio_source=None, appearance_3d=appearance_3d,
        studio_prefer="auto", ai_topdown_source_sha=None, ai_topdown_model=None, status="missing",
    )
    touch(entry)
    return entry


def clear_studio(entry: dict):
    entry.update(studio_render_sha=None, studio_source=None, ai_topdown_source_sha=None, ai_topdown_model=None)


def set_selected_photo(entry: dict, sha: str | None):
    # 即使两张照片取色相同，换图后也要重新判断能否直接使用实拍。
    if entry["selected_photo_sha"] != sha:
        clear_studio(entry)
    entry["selected_photo_sha"] = sha


def resolve_entry(manifest: dict, model_id: str, color_family: str | None):
    """优先同色主图，未选时允许引用型号主图。无图时仍返回可用的外观。"""
    entries = manifest["entries"]
    color = normalize_color(color_family)
    specific = entries.get(entry_key(model_id, color)) if color != DEFAULT_COLOR else None
    default = entries.get(entry_key(model_id))
    if specific and specific["selected_photo_sha"]:
        return specific, "color_match"
    if default and default["selected_photo_sha"]:
        return default, "model_ref"
    return specific or default, "none"


def summary(manifest: dict) -> dict:
    entries = manifest["entries"].values()
    with_photo = sum(bool(e["selected_photo_sha"]) for e in entries)
    return dict(
        total_entries=len(entries), with_photo=with_photo,
        missing_photo=len(entries) - with_photo,
        with_studio_render=sum(bool(e.get("studio_render_sha")) for e in entries),
        manual_overrides=sum(bool(e["appearance_3d"]["manual_override"]) for e in entries),
    )


def atomic_write(path: Path, data: bytes):
    """同目录落盘再替换，异常时保留原文件并清理本次临时文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp_path = Path(tmp.name)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


@contextmanager
def _locked(root: Path):
    # 独立锁文件在替换 manifest.json 后仍有效，进程退出时由系统释放锁。
    root.mkdir(parents=True, exist_ok=True)
    with _LOCK, (root / ".manifest.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _invalidate_stale_ai(manifest):
    # 兼容直接修改清单的脚本，不能继续引用另一张主图生成的封面。
    for entry in manifest["entries"].values():
        source = entry.get("ai_topdown_source_sha")
        if (source or entry.get("studio_source") == "ai_topdown") and (
            not source or source != entry.get("selected_photo_sha")
        ):
            clear_studio(entry)


def _read(root: Path) -> dict:
    path = root / "manifest.json"
    if not path.exists():
        return {"entries": {}}
    manifest = json.loads(path.read_text(encoding="utf-8"))
    _invalidate_stale_ai(manifest)
    return manifest


def _write(root: Path, manifest: dict):
    _invalidate_stale_ai(manifest)
    for folder in ("photos", "studio", "audio"):
        (root / folder).mkdir(exist_ok=True)
    data = json.dumps(manifest, ensure_ascii=False, allow_nan=False, indent=2)
    atomic_write(root / "manifest.json", (data + "\n").encode("utf-8"))


def load_manifest(directory=None) -> dict:
    root = media_dir(directory)
    if not root.exists():
        return {"entries": {}}
    with _locked(root):
        return _read(root)


def save_manifest(directory, manifest: dict):
    root = media_dir(directory)
    with _locked(root):
        _write(root, manifest)


@contextmanager
def edit_manifest(directory=None):
    """读改写放在同一临界区内，避免后台采集覆盖人工选图。"""
    root = media_dir(directory)
    with _locked(root):
        manifest = _read(root)
        yield manifest
        _write(root, manifest)

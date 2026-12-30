"""仅回环地址可用的键音与高清视频复核台。"""
import argparse
import base64
from collections import Counter, defaultdict, deque
from concurrent.futures import Future
from contextlib import ExitStack, suppress
import hashlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock
import time

from .config import ALL_PLATFORMS, IntakeConfig, intake_root
from .download import resolve_ffmpeg
from .schemas import now, sanitize_detail
from .state import atomic_json

_UI_PATH = Path(__file__).with_name("preview_ui.html")
_HOSTS = ("127.0.0.1", "localhost", "::1")
_PRECUT_TIERS = ("per_product", "per_variant", "all")
_DEFAULT_IDLE_ROUNDS = 12
_CUTS: dict[Path, Future] = {}
_CUT_GUARD = Lock()
_META_GUARD = Lock()
_REVIEW_GUARD = Lock()
_REVIEW_STATUSES = ("approved", "flagged", "rejected")
VIDEO_QUALITIES = ("480p", "1080p", "best")
_QUALITY_RANK = {"480p": 1, "1080p": 2, "best": 3}
_TYPING_QUALITY_PRESETS = {
    "480p": ("bv[height<=480]/bv[width<=480]/b[height<=480]/wv", "24"),
    "1080p": ("bv[height<=1080]/bv[width<=1920]/b[height<=1080]/bv/b", "18"),
    "best": ("bv/b", "18"),
}


def _validate_quality(quality):
    if quality not in VIDEO_QUALITIES:
        raise ValueError("视频画质仅支持 480p、1080p 或 best")


def _quality_sufficient(recorded, quality):
    return _QUALITY_RANK.get(_text(recorded), 1) >= _QUALITY_RANK[quality]


def _validate_source(platform, source_id):
    if (platform not in ALL_PLATFORMS or not isinstance(source_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", source_id)
            or re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", source_id)
            or (platform == "bilibili" and not re.fullmatch(r"BV[a-zA-Z0-9]{1,62}", source_id))):
        raise ValueError("非法来源")


def _validate_media(platform, source_id, filename, kind):
    _validate_source(platform, source_id)
    pattern = r"clip_[0-9]{2,4}\.wav" if kind == "wav" else r"clip_[0-9]{2,4}\.mp4"
    if not isinstance(filename, str) or not re.fullmatch(pattern, filename):
        raise ValueError("非法片段名称")


def _validate_showcase(platform, source_id, filename):
    if platform != "bilibili":
        raise ValueError("非法展示来源")
    _validate_source(platform, source_id)
    if not isinstance(filename, str) or not re.fullmatch(r"showcase_[0-9]{2,4}\.mp4", filename):
        raise ValueError("非法展示片段名称")


def _showcase_path(config, platform, source_id, filename):
    _validate_showcase(platform, source_id, filename)
    path = config.derived_dir / "showcase_clips" / platform / source_id / filename
    return _checked_path(config, path)


def _media_path(config, kind, platform, source_id, filename):
    _validate_media(platform, source_id, filename, kind)
    directory = "clips" if kind == "wav" else "video_clips"
    return config.derived_dir / directory / platform / source_id / filename


def _checked_path(config, path):
    """即使平台目录是符号链接或 Windows 联接，也不能借它读取其他目录。"""
    expected = config.root.resolve() / path.relative_to(config.root)
    if path.resolve() != expected:
        raise ValueError("非法路径")
    return expected


def _nonempty(path):
    try:
        info = path.stat(follow_symlinks=False)
        if stat.S_ISREG(info.st_mode) and info.st_size:
            return info
    except OSError:
        pass
    return None


def _read_json(path):
    # 批量刷新按文件替换，单份缺失、写到一半或结构损坏不影响其他商品。
    try:
        data = json.loads(path.read_bytes())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _catalog_json(config, path):
    try:
        return _read_json(_checked_path(config, path))
    except (OSError, RuntimeError, ValueError):
        return {}


def _rows(items):
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _text(value, fallback=""):
    return value if isinstance(value, str) and value else fallback


def _clean_text(value):
    # 过滤控制字符和 JSON 转义产生的孤立代理码，避免写入无效 UTF-8。
    return re.sub(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", "", _text(value)).strip()


def _number(value, fallback=0):
    if type(value) in (float, int) and -1e12 < value < 1e12:
        return value
    return fallback


def _enrich_clip(config, clip):
    platform, source_id, filename = (clip.get(key) for key in ("platform", "source_id", "file"))
    try:
        wav = _checked_path(config, _media_path(config, "wav", platform, source_id, filename))
    except (OSError, RuntimeError, ValueError):
        return None
    audio = _nonempty(wav)
    if not audio:
        return None
    mp4 = _media_path(config, "video", platform, source_id, wav.with_suffix(".mp4").name)
    # 未切视频的 WAV 占多数，先检查缓存是否存在，避免逐个解析不存在的多级路径。
    video = _nonempty(mp4)
    has_video = bool(video and video.st_mtime_ns >= audio.st_mtime_ns)
    if has_video:
        try:
            _checked_path(config, mp4)
        except (OSError, RuntimeError, ValueError):
            has_video = False
    quality = ""
    if has_video and platform == "bilibili":
        try:
            quality = _recorded_quality(_video_meta_path(config, source_id), mp4.name)
        except (OSError, RuntimeError, ValueError):
            quality = "480p"
    start = _number(clip.get("start_sec"))
    end = _number(clip.get("end_sec"))
    return {
        "attributed_switch": _text(clip.get("attributed_switch")),
        "attribution_status": _text(clip.get("attribution_status"), "unattributed"),
        "attribution_source": _text(clip.get("attribution_source"), "none"),
        "host_board_hint": _text(clip.get("host_board_hint")),
        "start_sec": start, "end_sec": end,
        "duration_sec": _number(clip.get("duration_sec"), max(0, end - start)),
        "sample_rate": _number(clip.get("sample_rate")),
        "channels": _number(clip.get("channels")),
        "score": _number(clip.get("score")),
        "peak_db": _number(clip.get("peak_db"), None),
        "onset_count": _number(clip.get("onset_count")),
        "platform": platform, "source_id": source_id, "file": filename,
        "needs_attribution": bool(clip.get("needs_attribution")),
        "wav_url": f"/media/wav/{platform}/{source_id}/{filename}",
        "video_url": f"/media/video/{platform}/{source_id}/{mp4.name}",
        "has_video": has_video, "video_quality": quality,
        "bili_url": (f"https://www.bilibili.com/video/{source_id}?p=1&t={max(0, int(start))}"
                     if platform == "bilibili" else ""),
    }


def _showcase_clip(config, source_id, manifest, row):
    filename = row.get("file")
    info = _nonempty(_showcase_path(config, "bilibili", source_id, filename))
    if not info:
        return None
    start, end = _number(row.get("start_sec")), _number(row.get("end_sec"))
    quality = row.get("quality", manifest.get("quality", "1080p"))
    angle = row.get("angle")
    keywords = row.get("keywords")
    return {
        "platform": "bilibili", "source_id": source_id, "file": filename,
        "angle": angle if angle in ("appearance", "teardown", "detail") else "detail",
        "source": "chapter" if row.get("source") == "chapter" else "subtitle",
        "label": _clean_text(row.get("label")),
        "keywords": [s for word in keywords if (s := _clean_text(word))][:6] if isinstance(keywords, list) else [],
        "start_sec": start, "end_sec": end,
        "duration_sec": _number(row.get("duration_sec"), max(0, end - start)),
        "quality": quality if quality in VIDEO_QUALITIES else "480p",
        "size_kb": round(info.st_size / 1024, 1),
        "video_url": f"/media/showcase/bilibili/{source_id}/{filename}",
        "bili_url": f"https://www.bilibili.com/video/{source_id}?p=1&t={max(0, int(start))}",
    }


def _showcase_index(config):
    # 一次扫描，分别按 BV 和清单内商品编号建索引。目录名与清单不符时跳过该来源。
    by_source = {}
    by_product = defaultdict(set)
    base = config.derived_dir / "showcase_clips" / "bilibili"
    try:
        _checked_path(config, base)
        directories = list(base.iterdir())
    except (OSError, RuntimeError, ValueError):
        return by_source, by_product
    for directory in directories:
        source_id = directory.name
        try:
            _validate_source("bilibili", source_id)
        except ValueError:
            continue
        manifest = _catalog_json(config, directory / "showcase_clips.json")
        if (manifest.get("platform", "bilibili") != "bilibili"
                or manifest.get("source_id", source_id) != source_id):
            continue
        clips = {}
        for row in _rows(manifest.get("clips")):
            with suppress(OSError, RuntimeError, ValueError):
                if clip := _showcase_clip(config, source_id, manifest, row):
                    clips.setdefault(clip["file"], clip)
        if not clips:
            continue
        by_source[source_id] = list(clips.values())
        ids = manifest.get("product_ids")
        if isinstance(ids, list):
            for product_id in ids:
                if isinstance(product_id, str):
                    by_product[product_id].add(source_id)
    return by_source, by_product


def _review_key(kind, platform, source_id, filename):
    if kind == "typing":
        _validate_media(platform, source_id, filename, "wav")
    elif kind == "showcase":
        _validate_showcase(platform, source_id, filename)
    else:
        raise ValueError("非法复核类型")
    return f"{kind}:{platform}:{source_id}:{filename}"


def _review_path(config):
    return _checked_path(config, config.derived_dir / "index" / "preview_reviews.json")


def _review_note(value):
    return _clean_text(value)[:200].rstrip()


def _read_reviews(path):
    # 只在文件尚不存在时从空台账开始。读取失败或整份损坏时禁止用新记录覆盖旧文件。
    try:
        data = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}
    except ValueError as exc:
        raise RuntimeError("复核台账无法解析") from exc
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("reviews"), dict):
        raise RuntimeError("复核台账格式无效")
    reviews = {}
    for key, entry in data["reviews"].items():
        parts = key.split(":")
        if len(parts) != 4 or not isinstance(entry, dict):
            continue
        try:
            _review_key(*parts)
        except ValueError:
            continue
        status = entry.get("status", "")
        note = _review_note(entry.get("note"))
        if status not in ("", *_REVIEW_STATUSES) or not (status or note):
            continue
        stamp = _text(entry.get("updated_at"))
        if not re.fullmatch(r"[0-9T:+.Z-]{1,40}", stamp):
            stamp = ""
        reviews[key] = {"status": status, "note": note, "updated_at": stamp}
    return reviews


def _review_snapshot(config):
    with _REVIEW_GUARD:
        return _read_reviews(_review_path(config))


def _save_review(config, body):
    key = _review_key(body["kind"], *_clip_key(body))
    status = body["status"]
    if status not in ("", *_REVIEW_STATUSES):
        raise ValueError("非法复核状态")
    note = _review_note(body.get("note"))
    with _REVIEW_GUARD:
        path = _review_path(config)
        _checked_path(config, config.derived_dir / "index" / "preview_reviews.json.tmp")
        reviews = _read_reviews(path)
        entry = {"status": status, "note": note, "updated_at": now()}
        if status or note:
            reviews[key] = entry
        else:
            reviews.pop(key, None)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, {"version": 1, "reviews": reviews})
    return {"ok": True, "key": key, **entry}


def _attach_reviews(groups, showcases, reviews):
    reviewed = {}
    typing = (c for group in groups for c in group["clips"])
    for kind, clips in (("typing", typing), ("showcase", showcases)):
        for clip in clips:
            key = _review_key(kind, *_clip_key(clip))
            entry = reviews.get(key, {})
            clip["review_note"] = entry.get("note", "")
            clip["review_status"] = entry.get("status", "")
            if clip["review_status"]:
                reviewed[key] = clip["review_status"]
    return reviewed


def _review_counts(reviewed):
    counts = Counter(reviewed.values())
    return {status: counts[status] for status in _REVIEW_STATUSES}


def _compact_specs(product):
    def unique(rows, key, limit):
        return list(dict.fromkeys(v for row in rows if (v := _text(row.get(key)))))[:limit]

    def value(item):
        return f"{item.get('value', '')}{item.get('unit') or ''}"

    shared = []
    fields = product.get("shared_specs")
    for field, items in (fields if isinstance(fields, dict) else {}).items():
        vals = []
        for item in _rows(items):
            v = value(item)
            if item.get("condition"):
                v += f"（{item['condition']}）"
            if v and v not in vals:
                vals.append(v)
        if vals:
            shared.append({"field": field, "values": vals[:3]})
    shared.sort(key=lambda row: -len(row["values"]))

    variants = []
    for group in _rows(product.get("variant_specs"))[:12]:
        specs = _rows(group.get("specs"))
        variants.append({
            "switch_name": _text(group.get("switch_name")),
            "color_name": _text(group.get("color_name")),
            "sound_impressions": unique(specs, "sound_impression", 2),
            "price_clues": unique(specs, "price_clue", 2),
            "highlights": [f"{s.get('field', '')} {value(s)}" for s in specs[:3]],
        })
    return {"shared": shared[:8], "variants": variants,
            "pros": unique(_rows(product.get("pros")), "point", 5),
            "cons": unique(_rows(product.get("cons")), "point", 5)}


def load_preview_catalog(config: IntakeConfig, *, product_ids=None) -> dict:
    items = []
    selected = set(product_ids) if product_ids is not None else None
    # 合集可能关联多款。组内按商品展示，全库按实际片段计数。
    videos = {}
    showcase_urls = set()
    by_source, by_product = _showcase_index(config)
    reviewed = {}
    review_error = ""
    try:
        reviews = _review_snapshot(config)
    except (OSError, RuntimeError, ValueError):
        reviews = {}
        review_error = "复核台账无法读取，标记和计数暂不可用，请检查本地文件。"
    try:
        directory = config.derived_dir / "products"
        _checked_path(config, directory)
        paths = sorted(directory.glob("KM*.json"))
    except (OSError, RuntimeError, ValueError):
        paths = []
    for path in paths:
        if selected is not None and path.stem not in selected:
            continue
        data = _catalog_json(config, path)
        if not data or data.get("product_id", path.stem) != path.stem:
            continue
        groups = []
        for group in _rows(data.get("clips_by_variant")):
            clips = [c for row in _rows(group.get("clips")) if (c := _enrich_clip(config, row))]
            if not clips:
                continue
            videos.update((c["wav_url"], c) for c in clips)
            groups.append({
                "variant_type": _text(group.get("variant_type"), "switch"),
                "variant_label": _text(group.get("variant_label"), "未标明"),
                "attribution_status": _text(group.get("attribution_status"), "unattributed"),
                "clip_count": len(clips),
                "cached_video_count": sum(c["has_video"] for c in clips),
                "hd_video_count": sum(c["video_quality"] in ("1080p", "best") for c in clips),
                "clips": clips,
            })
        raw_sources = data.get("sources")
        sources = _rows(raw_sources)
        if isinstance(raw_sources, list):
            sources.extend({"source_id": s} for s in raw_sources if isinstance(s, str))
        source_ids = {_text(s.get("source_id")) for s in sources if s.get("platform", "bilibili") == "bilibili"}
        source_ids.update(by_product.get(path.stem, ()))
        showcases = sorted((c for source in source_ids for c in by_source.get(source, ())),
                           key=lambda c: (c["source_id"], c["start_sec"], c["file"]))
        showcase_urls.update(c["video_url"] for c in showcases)
        product_reviews = _attach_reviews(groups, showcases, reviews)
        reviewed.update(product_reviews)
        items.append({
            "product_id": path.stem,
            "brand": _text(data.get("brand")), "model": _text(data.get("model")),
            "category": _text(data.get("category"), "键盘"),
            "source_count": len(sources),
            "clip_count": sum(g["clip_count"] for g in groups),
            "variant_count": sum(g["attribution_status"] == "attributed"
                                 and g["variant_label"] != "未标明搭载整机" for g in groups),
            "cached_video_count": sum(g["cached_video_count"] for g in groups),
            "hd_video_count": sum(g["hd_video_count"] for g in groups),
            "clips_by_variant": groups,
            "showcase_count": len(showcases), "showcase_clips": showcases,
            "review_counts": _review_counts(product_reviews),
            "specs": _compact_specs(data),
        })

    summary = _catalog_json(config, config.derived_dir / "index" / "derived_summary.json")
    return {
        "total_products": len(items),
        "products_with_clips": sum(p["clip_count"] > 0 for p in items),
        "total_clips": len(videos),
        "total_cached_videos": sum(c["has_video"] for c in videos.values()),
        "total_hd_videos": sum(c["video_quality"] in ("1080p", "best") for c in videos.values()),
        "products_with_showcase": sum(p["showcase_count"] > 0 for p in items),
        "total_showcase_clips": len(showcase_urls),
        "review_summary": {"reviewed": len(reviewed), **_review_counts(reviewed)},
        **({"review_error": review_error} if review_error else {}),
        "cost_cny": _number(summary.get("cost_cny"), None),
        "products": items,
    }


def _clip_key(clip):
    return clip["platform"], clip["source_id"], clip["file"]


def _video_meta_path(config, source_id):
    directory = config.derived_dir / "video_clips" / "bilibili" / source_id
    _checked_path(config, directory / "video_clips_meta.json.tmp")
    return _checked_path(config, directory / "video_clips_meta.json")


def _video_entries(path):
    entries = _read_json(path).get("clips")
    return entries if isinstance(entries, dict) else {}


def _recorded_quality(path, filename):
    entry = _video_entries(path).get(filename)
    quality = entry.get("quality") if isinstance(entry, dict) else None
    # 历史缓存没有清单，按旧版画质参与升级判断。
    return quality if quality in VIDEO_QUALITIES else "480p"


def collect_precut_targets(config: IntakeConfig, *, scope: str = "all",
                           product_ids: set[str] | list[str] | tuple[str, ...] | None = None,
                           quality: str = "480p", upgrade_quality: bool = False) -> list[dict]:
    """先按商品和版本选首段，再按全库优先级合并共享片段。"""
    _validate_quality(quality)
    if scope not in _PRECUT_TIERS:
        raise ValueError("未知预切范围")
    tiers = {name: [] for name in _PRECUT_TIERS}
    for product in load_preview_catalog(config, product_ids=product_ids)["products"]:
        first_product = True
        for group in product["clips_by_variant"]:
            first_variant = True
            for clip in group["clips"]:
                if clip["platform"] != "bilibili":
                    continue
                if first_product:
                    tier = "per_product"
                elif first_variant:
                    tier = "per_variant"
                else:
                    tier = "all"
                first_product = first_variant = False
                tiers[tier].append({
                    "platform": clip["platform"], "source_id": clip["source_id"], "file": clip["file"],
                    "has_video": clip["has_video"], "product_id": product["product_id"],
                    "variant_label": group["variant_label"], "tier": tier,
                })

    # 前一款的普通片段可能恰好是后一款的首段，不能在遍历商品时就去重。
    targets = {}
    for tier, clips in tiers.items():
        for clip in clips:
            targets.setdefault(_clip_key(clip), clip)
        if tier == scope:
            break
    if upgrade_quality:
        for target in targets.values():
            target["needs_cut"] = True
            if target["has_video"]:
                try:
                    path = _video_meta_path(config, target["source_id"])
                except (OSError, RuntimeError, ValueError):
                    # 非法路径交由单段切片处理，不能阻断其他商品的预切。
                    continue
                recorded = _recorded_quality(path, Path(target["file"]).with_suffix(".mp4").name)
                target["needs_cut"] = not _quality_sufficient(recorded, quality)
    return list(targets.values())


class _CutError(RuntimeError):
    """仅携带固定的可公开提示，绝不转发子进程输出或异常参数。"""


def _tool_error(tool, detail):
    # 脱敏仍可能保留非标准请求头和本机路径。只用它识别错误类别。
    clean = sanitize_detail(str(detail)[-4096:]).lower()
    if "timed out" in clean or "timeout" in clean:
        return _CutError(f"{tool} 超时，请稍后重试")
    if "no module named" in clean or "not found" in clean:
        return _CutError(f"{tool} 不可用，请检查本地依赖")
    return _CutError(f"{tool} 处理失败，请稍后重试")


def _run_tool(tool, runner, command, output):
    try:
        result = runner(command, cwd=output.parent, stdin=subprocess.DEVNULL, capture_output=True,
                        encoding="utf-8", errors="replace", timeout=90)
    except Exception as exc:
        raise _tool_error(tool, exc) from None
    if result.returncode or not _nonempty(output):
        raise _tool_error(tool, result.stderr or result.stdout or "")


def _download_section(config, source_id, start, end, *, fmt, ffmpeg, runner, raw, merge=False):
    """只下载指定区间。评测保留原声，打字音另用本地 WAV 合成。"""
    command = [
        sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--no-cache-dir",
        "--no-progress", "--no-warnings", "--socket-timeout", "20", "--retries", "1",
        "--ffmpeg-location", ffmpeg, "--download-sections", f"*{start:.2f}-{end:.2f}",
        "--force-keyframes-at-cuts", "-f", fmt,
    ]
    if merge:
        command.extend(["--merge-output-format", "mp4"])
    command.extend(["-o", str(raw)])
    with ExitStack() as stack:
        cookie = config.cookie_file("bilibili")
        if cookie.is_file():
            # yt-dlp 退出时会回写 Cookie。只在 runtime 下使用独立副本。
            private = stack.enter_context(TemporaryDirectory(dir=cookie.parent.resolve()))
            copy = shutil.copyfile(cookie, Path(private) / "cookies.txt")
            command.extend(["--cookies", str(copy)])
        command.append(f"https://www.bilibili.com/video/{source_id}?p=1")
        _run_tool("yt-dlp", runner, command, raw)


def _cut_video(config, wav, mp4, source_id, runner, ffmpeg_bin, *, quality: str = "480p",
               upgrade_quality: bool = False, implicit_480p: bool = False):
    _validate_quality(quality)
    manifest = _read_json(_checked_path(config, config.clips_dir("bilibili", source_id) / "clips.json"))
    clip = next((c for c in _rows(manifest.get("clips")) if c.get("file") == wav.name), None)
    audio = _nonempty(wav)
    if not clip or not audio:
        raise FileNotFoundError
    start, end = (_number(clip.get(key), -1) for key in ("start_sec", "end_sec"))
    if (manifest.get("source_id", source_id) != source_id or manifest.get("platform", "bilibili") != "bilibili"
            or not (0 <= start < end and 3 <= round(end - start, 3) <= 5)):
        raise ValueError("切片清单与请求不符")

    def response(cached, size, recorded):
        return {"ok": True, "cached": cached, "size_kb": round(size / 1024, 1), "quality": recorded,
                "video_url": f"/media/video/bilibili/{source_id}/{mp4.name}"}

    meta_path = _video_meta_path(config, source_id)
    cached = _nonempty(mp4)
    if cached and cached.st_mtime_ns >= audio.st_mtime_ns:
        recorded = _recorded_quality(meta_path, mp4.name)
        if not upgrade_quality or _quality_sufficient(recorded, quality):
            return response(True, cached.st_size, recorded)
    if clip.get("sha256"):
        with wav.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != clip["sha256"]:
                raise _CutError("录音已更新，请刷新目录后重试")
    try:
        ffmpeg = ffmpeg_bin or resolve_ffmpeg()
    except Exception as exc:
        raise _tool_error("FFmpeg", exc) from None

    fmt, crf = _TYPING_QUALITY_PRESETS[quality]
    mp4.parent.mkdir(parents=True, exist_ok=True)
    # 下载的 .part、分片等全部隔离，只有合成成功的 MP4 原子移入缓存。
    with TemporaryDirectory(dir=mp4.parent) as directory:
        work = Path(directory)
        raw, output = work / "picture.mp4", work / "mux.mp4"
        _download_section(config, source_id, start, end, fmt=fmt, ffmpeg=ffmpeg, runner=runner, raw=raw)
        _run_tool("FFmpeg", runner, [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-protocol_whitelist", "file,pipe", "-i", str(raw),
            "-protocol_whitelist", "file,pipe", "-i", str(wav),
            "-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "-1",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", crf, "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(output),
        ], output)
        # 同源不同片段可以并行下载，发布时须串行合并清单，避免相互覆盖。
        with _META_GUARD:
            current = wav.stat()
            if (current.st_ino, current.st_mtime_ns, current.st_size) != (audio.st_ino, audio.st_mtime_ns, audio.st_size):
                raise _CutError("录音已更新，请刷新目录后重试")
            output.replace(mp4)
            size = mp4.stat().st_size
            # 保留旧版网页默认按需切片只生成 MP4 的目录约定。
            if not implicit_480p or quality != "480p" or upgrade_quality or meta_path.exists():
                entries = _video_entries(meta_path)
                entries[mp4.name] = {"quality": quality, "crf": int(crf), "size_bytes": size,
                                     "wav_mtime_ns": audio.st_mtime_ns, "updated_at": now()}
                atomic_json(meta_path, {"clips": entries})
        return response(False, size, quality)


def ensure_video_clip(config: IntakeConfig, platform: str, source_id: str, wav_file: str,
                      *, quality: str = "480p", upgrade_quality: bool = False,
                      runner=None, ffmpeg_bin: str | None = None, implicit_480p: bool = False) -> dict:
    _validate_quality(quality)
    if platform != "bilibili":
        raise ValueError("仅支持 B 站来源")
    wav = _checked_path(config, _media_path(config, "wav", platform, source_id, wav_file))
    mp4 = _checked_path(config, _media_path(config, "video", platform, source_id, wav.with_suffix(".mp4").name))
    # 同一文件的并发请求共享结果（包括失败），不同片段可并行。完成后立即释放条目。
    while True:
        with _CUT_GUARD:
            pending = _CUTS.get(mp4)
            if pending is None:
                future = _CUTS[mp4] = Future()
                break
        result = pending.result()
        if not upgrade_quality or _quality_sufficient(result["quality"], quality):
            return dict(result, cached=True)
        # 若前一请求只切了低画质，重新竞争同一文件的升级权。
    try:
        result = _cut_video(config, wav, mp4, source_id, runner or subprocess.run, ffmpeg_bin,
                            quality=quality, upgrade_quality=upgrade_quality, implicit_480p=implicit_480p)
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _CUT_GUARD:
            del _CUTS[mp4]
    future.set_result(result)
    return result


def _precut_error(exc):
    if isinstance(exc, _CutError):
        return str(exc)
    if isinstance(exc, FileNotFoundError):
        return "找不到 WAV 或切片清单"
    if isinstance(exc, ValueError):
        return "片段参数或清单无效"
    return "无法生成视频，请检查本地环境"


def _precut_stop(streak, max_consecutive_failures, cooldown_sec, attempts, limit):
    if streak > max_consecutive_failures or (not cooldown_sec and streak == max_consecutive_failures):
        return "circuit_breaker"
    if limit is not None and attempts >= limit:
        return "limit"
    return None


def precut_video_clips(config: IntakeConfig, *, scope: str = "all",
                       product_ids: set[str] | list[str] | tuple[str, ...] | None = None,
                       quality: str = "480p", upgrade_quality: bool = False, delay_sec: float = 3.5,
                       cooldown_sec: float = 300.0, max_consecutive_failures: int = 3,
                       limit: int | None = None, follow_sec: float = 0.0, max_idle_rounds: int = 0,
                       runner=None, ffmpeg_bin: str | None = None, sleep=time.sleep, out=sys.stdout) -> dict:
    """串行预切。按片段统计目标和已有缓存，按实际尝试统计新切与失败。"""
    _validate_quality(quality)
    if any(not 0 <= value < math.inf for value in (delay_sec, cooldown_sec, follow_sec)):
        raise ValueError("等待秒数必须是有限非负数")
    if max_consecutive_failures < 1 or max_idle_rounds < 0 or (limit is not None and limit < 1):
        raise ValueError("预切次数或轮数无效")

    idle_limit = max_idle_rounds or _DEFAULT_IDLE_ROUNDS
    seen = set()
    cached = set()
    newly_cut = failed = streak = idle_rounds = 0
    delay_left = 0.0

    def summary(reason):
        return {"total_targets": len(seen), "already_cached": len(cached), "newly_cut": newly_cut,
                "failed": failed, "stopped_reason": reason}

    def pause(seconds):
        nonlocal delay_left
        sleep(seconds)
        # 等待下一轮目录或冷却的时间也计入下载间隔。
        delay_left = max(0, delay_left - seconds)

    def limited_run(command, **options):
        # 到真正启动下载时才等待。这样清单失效、并发命中缓存和本地合成都不耗延时。
        nonlocal delay_left
        if command[1:3] == ["-m", "yt_dlp"]:
            if delay_left > 0:
                sleep(delay_left)
            delay_left = delay_sec
        return (runner or subprocess.run)(command, **options)

    try:
        first_pass = True
        while True:
            targets = collect_precut_targets(config, scope=scope, product_ids=product_ids,
                                             quality=quality, upgrade_quality=upgrade_quality)
            pending = deque()
            for target in targets:
                key = _clip_key(target)
                # 同名 WAV 可被采集进程重切。seen 仅用于统计，每轮重新判断缓存。
                if target.get("needs_cut", not target["has_video"]):
                    pending.append(target)
                elif key not in seen:
                    cached.add(key)
                seen.add(key)

            if not first_pass:
                idle_rounds = 0 if pending else idle_rounds + 1
                if idle_rounds >= idle_limit:
                    return summary("completed")
            first_pass = False

            while pending:
                target = pending.popleft()
                platform, source_id, filename = _clip_key(target)
                product = target["product_id"]
                if not re.fullmatch(r"KM[0-9]+", product):
                    product = "未知商品"
                prefix = f"[{len(targets) - len(pending)}/{len(targets)}] {product} {source_id} {filename}"
                try:
                    result = ensure_video_clip(config, platform, source_id, filename,
                                               quality=quality, upgrade_quality=upgrade_quality,
                                               runner=limited_run, ffmpeg_bin=ffmpeg_bin)
                except Exception as exc:
                    failed += 1
                    streak += 1
                    print(prefix, "失败", _precut_error(exc), file=out, flush=True)
                else:
                    if result["cached"]:
                        cached.add(_clip_key(target))
                        continue
                    newly_cut += 1
                    streak = 0
                    print(prefix, result["size_kb"], "KB", file=out, flush=True)

                reason = _precut_stop(streak, max_consecutive_failures, cooldown_sec, newly_cut + failed, limit)
                if reason:
                    return summary(reason)
                if streak == max_consecutive_failures:
                    print(f"连续失败 {streak} 次，冷却 {cooldown_sec:g} 秒后再试一次。", file=out, flush=True)
                    pause(cooldown_sec)
                    # 优先尝试下一段。若刚好到达队尾，则重试末段一次。
                    if not pending:
                        pending.append(target)

            if not follow_sec:
                return summary("completed")
            pause(follow_sec)
    except KeyboardInterrupt:
        return summary("interrupted")


def _byte_range(header, size):
    match = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", header.strip(), re.I)
    if not match or not any(match.groups()):
        raise ValueError
    lo, hi = match.groups()
    if lo:
        start, end = int(lo), min(int(hi), size - 1) if hi else size - 1
    else:
        start, end = max(0, size - int(hi)), size - 1
    if not 0 <= start <= end < size:
        raise ValueError
    return start, end


def _request_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


def _parse_request(raw, review):
    body = json.loads(raw.decode("utf-8"), object_pairs_hook=_request_fields)
    required = {"platform", "source_id", "file"}
    if review:
        required.update(("kind", "status"))
        optional = {"note"}
    else:
        optional = {"quality", "upgrade_quality"}
    if not isinstance(body, dict) or not required <= body.keys() <= required | optional:
        raise ValueError
    for key, value in body.items():
        if type(value) is not (bool if key == "upgrade_quality" else str):
            raise ValueError
    if "quality" in body:
        _validate_quality(body["quality"])
    return body


def _ui_policy(body):
    # HTML 解析时换行统一为 LF。只允许随页面发送的脚本和样式，不放行任意内联内容。
    def digest(tag):
        content = body.split(b"<" + tag + b">", 1)[1].split(b"</" + tag + b">", 1)[0]
        sha = hashlib.sha256(content.replace(b"\r\n", b"\n")).digest()
        return "'sha256-" + base64.b64encode(sha).decode("ascii") + "'"

    return ("default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
            f"script-src {digest(b'script')}; style-src {digest(b'style')}; "
            "connect-src 'self'; media-src 'self'; frame-src https://player.bilibili.com")


def make_handler(config: IntakeConfig, *, quality: str = "480p", upgrade_quality: bool = False):
    _validate_quality(quality)

    class PreviewHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 15

        def log_message(self, format, *args):
            # 不记录请求行、路径、查询串或头部。
            pass

        def handle(self):
            try:
                super().handle()
            except (ConnectionError, TimeoutError):
                # 浏览器切换音源时经常取消上一条媒体请求。
                self.close_connection = True

        def _local_request(self):
            port = self.server.server_port
            allowed = {f"{host}:{port}" for host in ("127.0.0.1", "localhost", "[::1]")}
            if port == 80:
                allowed.update(("127.0.0.1", "localhost", "[::1]"))
            host = self.headers.get("Host", "").lower()
            origin = self.headers.get("Origin")
            if (host not in allowed or len(self.headers.get_all("Host")) != 1
                    or len(self.headers.get_all("Origin", [])) > 1
                    or (origin is not None and origin.lower() != f"http://{host}")):
                self._reject(HTTPStatus.FORBIDDEN, "仅允许本机同源请求")
                return False
            return True

        def end_headers(self):
            if self.close_connection:
                self.send_header("Connection", "close")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def _send_bytes(self, body, content_type, status=HTTPStatus.OK, *, attachment=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if attachment:
                self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
            if content_type.startswith("text/html"):
                self.send_header("Content-Security-Policy", _ui_policy(body))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _send_json(self, payload, status=HTTPStatus.OK, *, attachment=None):
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            self._send_bytes(raw.encode("utf-8", "replace"), "application/json; charset=utf-8", status,
                             attachment=attachment)

        def _error(self, status, message):
            self._send_json({"ok": False, "error": message}, status)

        def _reject(self, status, message):
            self.close_connection = True
            self._error(status, message)
            if self.command == "POST":
                # Windows 上直接关闭仍有请求体到达的连接会重置 TCP，客户端收不到错误。
                # 先结束响应，再限时、限量丢弃在途数据，不解析被拒绝的内容。
                with suppress(OSError):
                    self.connection.shutdown(socket.SHUT_WR)
                    self.connection.settimeout(0.25)
                    self.rfile.read(65536)

        def _send_media(self, path, kind):
            # 先打开，再从同一文件句柄取长度，避免替换文件时头部与内容不符。
            with path.open("rb") as stream:
                size = os.fstat(stream.fileno()).st_size
                start, end = 0, size - 1
                status = HTTPStatus.OK
                if "Range" in self.headers:
                    try:
                        start, end = _byte_range(",".join(self.headers.get_all("Range")), size)
                    except ValueError:
                        self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    status = HTTPStatus.PARTIAL_CONTENT

                remaining = end - start + 1
                self.send_response(status)
                self.send_header("Content-Type", "audio/wav" if kind == "wav" else "video/mp4")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(remaining))
                if status == HTTPStatus.PARTIAL_CONTENT:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                if self.command == "HEAD":
                    return
                stream.seek(start)
                while remaining:
                    chunk = stream.read(min(65536, remaining))
                    if not chunk:
                        self.close_connection = True
                        return
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self._local_request():
                return
            route = self.path.partition("?")[0]
            try:
                if route in ("/", "/index.html"):
                    self._send_bytes(_UI_PATH.read_bytes(), "text/html; charset=utf-8")
                elif route == "/api/catalog":
                    self._send_json(load_preview_catalog(config))
                elif route == "/api/reviews/export":
                    try:
                        reviews = _review_snapshot(config)
                    except (OSError, RuntimeError, ValueError):
                        self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "无法读取复核台账，请检查本地文件")
                        return
                    self._send_json({"version": 1, "exported_at": now(), "reviews": reviews},
                                    attachment="keymind_preview_reviews.json")
                elif route.startswith("/media/"):
                    # 媒体 URL 所有字段均为 ASCII 白名单，不解码或归一化任何分隔符。
                    kind, platform, source_id, filename = route[7:].split("/")
                    if kind == "showcase":
                        path = _showcase_path(config, platform, source_id, filename)
                        if not _nonempty(path):
                            raise FileNotFoundError
                    elif kind in ("wav", "video"):
                        path = _checked_path(config, _media_path(config, kind, platform, source_id, filename))
                    else:
                        raise ValueError
                    self._send_media(path, kind)
                else:
                    self._error(HTTPStatus.NOT_FOUND, "未找到资源")
            except (ValueError, RuntimeError):
                self._error(HTTPStatus.BAD_REQUEST, "非法路径")
            except (FileNotFoundError, PermissionError, IsADirectoryError):
                self._error(HTTPStatus.NOT_FOUND, "媒体文件不存在")
            except OSError:
                self.close_connection = True

        def do_POST(self):
            if not self._local_request():
                return
            route = self.path.partition("?")[0]
            if route not in ("/api/ensure-video", "/api/review"):
                self._reject(HTTPStatus.NOT_FOUND, "未找到接口")
                return
            review = route == "/api/review"
            try:
                lengths = self.headers.get_all("Content-Length", [])
                # 旧切片客户端可省略类型。复核写入必须明确声明 JSON。
                types = self.headers.get_all("Content-Type", [])
                if ("Transfer-Encoding" in self.headers or len(lengths) != 1
                        or not re.fullmatch(r"[0-9]{1,4}", lengths[0]) or not 0 < int(lengths[0]) <= 8192
                        or len(types) > 1
                        or ((review or types) and self.headers.get_content_type() != "application/json")):
                    raise ValueError
                raw = self.rfile.read(int(lengths[0]))
                if len(raw) != int(lengths[0]):
                    raise ValueError
                body = _parse_request(raw, review)
                if review:
                    result = _save_review(config, body)
                else:
                    result = ensure_video_clip(config, *_clip_key(body), quality=body.get("quality", quality),
                                               upgrade_quality=body.get("upgrade_quality", upgrade_quality),
                                               implicit_480p="quality" not in body)
            except (ValueError, RecursionError):
                self._reject(HTTPStatus.BAD_REQUEST, "请提供有效的片段参数和 JSON 请求体")
            except FileNotFoundError:
                self._error(HTTPStatus.NOT_FOUND, "找不到对应的 WAV 或切片清单")
            except _CutError as exc:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
            except Exception:
                message = "无法保存复核，请检查本地台账" if review else "无法生成视频，请检查本地环境后重试"
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, message)
            else:
                self._send_json(result)

    return PreviewHandler


class _IPv6Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6


def serve(root: Path | None = None, host: str = "127.0.0.1", port: int = 8765, *,
          quality: str = "480p", upgrade_quality: bool = False):
    if host not in _HOSTS:
        raise ValueError("仅支持 127.0.0.1、localhost 或 ::1")
    config = IntakeConfig(root=root or intake_root())
    server_type = _IPv6Server if host == "::1" else ThreadingHTTPServer
    address = "127.0.0.1" if host == "localhost" else host
    handler = make_handler(config, quality=quality, upgrade_quality=upgrade_quality)
    with server_type((address, port), handler) as server:
        name = "[::1]" if host == "::1" else host
        print(f"KeyMind 键音视听台已启动 http://{name}:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main(argv=None):
    cli = argparse.ArgumentParser(description="KeyMind 本地键音与短视频复核前端")
    cli.add_argument("--root", type=Path, default=intake_root(), help="采集数据根目录")
    cli.add_argument("--host", choices=_HOSTS, default="127.0.0.1", help="仅监听本机回环地址")
    cli.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    cli.add_argument("--precut", action="store_true", help="批量预切 B 站短视频，不启动预览服务")
    cli.add_argument("--quality", choices=VIDEO_QUALITIES, default="480p", help="视频画质（默认 480p）")
    cli.add_argument("--upgrade-quality", action="store_true", help="重切低于指定画质的缓存片段")
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--showcase", action="store_true", help="预切时同步切出评测视频外观/结构/拆解高清片段")
    modes.add_argument("--showcase-only", action="store_true", help="仅预切评测视频外观/结构/拆解高清片段")
    cli.add_argument("--product-ids", nargs="+", metavar="KMID", help="仅预切指定商品的片段")
    cli.add_argument("--scope", choices=_PRECUT_TIERS[::-1], default="all",
                     help="预切全部、每个版本首段或每款商品首段（默认全部）")
    cli.add_argument("--delay", type=float, default=3.5, help="相邻下载间隔秒数（默认 3.5）")
    cli.add_argument("--cooldown", type=float, default=300.0, help="连续失败 3 次后冷却秒数（默认 300，0 立即停止）")
    cli.add_argument("--limit", type=int, help="最多尝试的未缓存片段数，打字音和评测分别计数")
    cli.add_argument("--follow", type=float, default=0.0, help="每轮结束后等待多少秒再扫描（默认 0，只扫一遍）")
    cli.add_argument("--idle-rounds", type=int, default=_DEFAULT_IDLE_ROUNDS,
                     help="跟随时连续空闲多少轮后退出（默认 %(default)s）")
    args = cli.parse_args(argv)
    for name in ("delay", "cooldown", "follow"):
        if not 0 <= getattr(args, name) < math.inf:
            cli.error(f"--{name} 必须是有限非负数")
    if args.limit is not None and args.limit < 1:
        cli.error("--limit 必须是正整数")
    if args.idle_rounds < 1:
        cli.error("--idle-rounds 必须是正整数")

    if not args.precut:
        if args.showcase or args.showcase_only or args.product_ids:
            cli.error("--showcase、--showcase-only、--product-ids 需要 --precut")
        if args.quality == "480p" and not args.upgrade_quality:
            serve(args.root, args.host, args.port)
        else:
            serve(args.root, args.host, args.port, quality=args.quality, upgrade_quality=args.upgrade_quality)
        return 0

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    config = IntakeConfig(root=args.root)
    options = dict(product_ids=args.product_ids, quality=args.quality, upgrade_quality=args.upgrade_quality,
                   delay_sec=args.delay, cooldown_sec=args.cooldown, limit=args.limit, sleep=time.sleep, out=sys.stdout)
    reasons = {"completed": "完成", "limit": "达到上限", "circuit_breaker": "连续失败，已熔断",
               "interrupted": "已中断"}

    def summary(label, result):
        print(f"{label}预切{reasons[result['stopped_reason']]}，目标 {result['total_targets']}，"
              f"已有缓存 {result['already_cached']}，新切 {result['newly_cut']}，失败 {result['failed']}。", flush=True)

    if not args.showcase_only:
        result = precut_video_clips(config, scope=args.scope, follow_sec=args.follow,
                                    max_idle_rounds=args.idle_rounds if args.follow else 0, **options)
        summary("打字音" if args.showcase else "", result)
        if result["stopped_reason"] in ("interrupted", "circuit_breaker"):
            return 0
    if args.showcase or args.showcase_only:
        from .showcase import precut_showcase_clips

        result = precut_showcase_clips(config, **options)
        summary(f"评测外观/结构/拆解（{result['total_assets']} 条，未定位 {result['no_window']} 条）", result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

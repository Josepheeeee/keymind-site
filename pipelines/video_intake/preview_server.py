"""仅回环地址可用的键音复核台。按需或批量为本地 WAV 缓存对应的 B 站短视频。"""
import argparse
from collections import deque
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
from .schemas import sanitize_detail

_UI_PATH = Path(__file__).with_name("preview_ui.html")
_HOSTS = ("127.0.0.1", "localhost", "::1")
_PRECUT_TIERS = ("per_product", "per_variant", "all")
_DEFAULT_IDLE_ROUNDS = 12
_CUTS: dict[Path, Future] = {}
_CUT_GUARD = Lock()


def _validate_media(platform, source_id, filename, kind):
    if (platform not in ALL_PLATFORMS or not isinstance(source_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", source_id)
            or re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", source_id)
            or (platform == "bilibili" and not re.fullmatch(r"BV[a-zA-Z0-9]{1,62}", source_id))):
        raise ValueError("非法来源")
    pattern = r"clip_[0-9]{2,4}\.wav" if kind == "wav" else r"clip_[0-9]{2,4}\.mp4"
    if not isinstance(filename, str) or not re.fullmatch(pattern, filename):
        raise ValueError("非法片段名称")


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


def _rows(items):
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _text(value, fallback=""):
    return value if isinstance(value, str) and value else fallback


def _number(value, fallback=0):
    if type(value) in (float, int) and -1e12 < value < 1e12:
        return value
    return fallback


def _enrich_clip(config, clip):
    platform, source_id, filename = (clip.get(key) for key in ("platform", "source_id", "file"))
    try:
        wav = _media_path(config, "wav", platform, source_id, filename)
    except ValueError:
        return None
    audio = _nonempty(wav)
    if not audio:
        return None
    mp4 = _media_path(config, "video", platform, source_id, wav.with_suffix(".mp4").name)
    video = _nonempty(mp4)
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
        "has_video": bool(video and video.st_mtime_ns >= audio.st_mtime_ns),
        "bili_url": (f"https://www.bilibili.com/video/{source_id}?p=1&t={max(0, int(start))}"
                     if platform == "bilibili" else ""),
    }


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


def load_preview_catalog(config: IntakeConfig) -> dict:
    items = []
    # 合集可能关联多款。组内按商品展示，全库按实际片段计数。
    videos = {}
    try:
        paths = sorted((config.derived_dir / "products").glob("KM*.json"))
    except OSError:
        paths = []
    for path in paths:
        data = _read_json(path)
        if not data or data.get("product_id", path.stem) != path.stem:
            continue
        groups = []
        for group in _rows(data.get("clips_by_variant")):
            clips = [c for row in _rows(group.get("clips")) if (c := _enrich_clip(config, row))]
            if not clips:
                continue
            videos.update((c["wav_url"], c["has_video"]) for c in clips)
            groups.append({
                "variant_type": _text(group.get("variant_type"), "switch"),
                "variant_label": _text(group.get("variant_label"), "未标明"),
                "attribution_status": _text(group.get("attribution_status"), "unattributed"),
                "clip_count": len(clips),
                "cached_video_count": sum(c["has_video"] for c in clips),
                "clips": clips,
            })
        items.append({
            "product_id": path.stem,
            "brand": _text(data.get("brand")), "model": _text(data.get("model")),
            "category": _text(data.get("category"), "键盘"),
            "source_count": len(_rows(data.get("sources"))),
            "clip_count": sum(g["clip_count"] for g in groups),
            "variant_count": sum(g["attribution_status"] == "attributed"
                                 and g["variant_label"] != "未标明搭载整机" for g in groups),
            "cached_video_count": sum(g["cached_video_count"] for g in groups),
            "clips_by_variant": groups,
            "specs": _compact_specs(data),
        })

    summary = _read_json(config.derived_dir / "index" / "derived_summary.json")
    return {
        "total_products": len(items),
        "products_with_clips": sum(p["clip_count"] > 0 for p in items),
        "total_clips": len(videos),
        "total_cached_videos": sum(videos.values()),
        "cost_cny": _number(summary.get("cost_cny"), None),
        "products": items,
    }


def _clip_key(clip):
    return clip["platform"], clip["source_id"], clip["file"]


def collect_precut_targets(config: IntakeConfig, *, scope: str = "all") -> list[dict]:
    """先按商品和版本选首段，再按全库优先级合并共享片段。"""
    if scope not in _PRECUT_TIERS:
        raise ValueError("未知预切范围")
    tiers = {name: [] for name in _PRECUT_TIERS}
    for product in load_preview_catalog(config)["products"]:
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


def _cut_video(config, wav, mp4, source_id, runner, ffmpeg_bin):
    manifest = _read_json(_checked_path(config, wav.with_name("clips.json")))
    clip = next((c for c in _rows(manifest.get("clips")) if c.get("file") == wav.name), None)
    audio = _nonempty(wav)
    if not clip or not audio:
        raise FileNotFoundError
    start, end = (_number(clip.get(key), -1) for key in ("start_sec", "end_sec"))
    if (manifest.get("source_id", source_id) != source_id or manifest.get("platform", "bilibili") != "bilibili"
            or not (0 <= start < end and 3 <= round(end - start, 3) <= 5)):
        raise ValueError("切片清单与请求不符")

    def response(cached, size):
        return {"ok": True, "cached": cached, "size_kb": round(size / 1024, 1),
                "video_url": f"/media/video/bilibili/{source_id}/{mp4.name}"}

    cached = _nonempty(mp4)
    if cached and cached.st_mtime_ns >= audio.st_mtime_ns:
        return response(True, cached.st_size)
    if clip.get("sha256"):
        with wav.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != clip["sha256"]:
                raise _CutError("录音已更新，请刷新目录后重试")
    try:
        ffmpeg = ffmpeg_bin or resolve_ffmpeg()
    except Exception as exc:
        raise _tool_error("FFmpeg", exc) from None

    mp4.parent.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        # 下载的 .part、分片等全部隔离，只有合成成功的 MP4 原子移入缓存。
        work = Path(stack.enter_context(TemporaryDirectory(dir=mp4.parent)))
        raw, output = work / "picture.mp4", work / "mux.mp4"
        command = [
            sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--no-cache-dir",
            "--no-progress", "--no-warnings", "--socket-timeout", "20", "--retries", "1",
            "--ffmpeg-location", ffmpeg, "--download-sections", f"*{start:.2f}-{end:.2f}",
            "--force-keyframes-at-cuts", "-f", "bv[height<=480]/bv[width<=480]/b[height<=480]/wv",
            "-o", str(raw),
        ]
        cookie = config.cookie_file("bilibili")
        if cookie.is_file():
            # yt-dlp 退出时会回写 Cookie。只在 runtime 下使用独立副本。
            private = stack.enter_context(TemporaryDirectory(dir=cookie.parent.resolve()))
            copy = shutil.copyfile(cookie, Path(private) / "cookies.txt")
            command.extend(["--cookies", str(copy)])
        command.append(f"https://www.bilibili.com/video/{source_id}?p=1")
        _run_tool("yt-dlp", runner, command, raw)
        _run_tool("FFmpeg", runner, [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-protocol_whitelist", "file,pipe", "-i", str(raw),
            "-protocol_whitelist", "file,pipe", "-i", str(wav),
            "-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "-1",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(output),
        ], output)
        # 批量重切会复用 clip_01.wav 等文件名。切换批次期间不发布旧声轨。
        current = wav.stat()
        if (current.st_ino, current.st_mtime_ns, current.st_size) != (audio.st_ino, audio.st_mtime_ns, audio.st_size):
            raise _CutError("录音已更新，请刷新目录后重试")
        output.replace(mp4)
        return response(False, mp4.stat().st_size)


def ensure_video_clip(config: IntakeConfig, platform: str, source_id: str, wav_file: str,
                      *, runner=None, ffmpeg_bin: str | None = None) -> dict:
    if platform != "bilibili":
        raise ValueError("仅支持 B 站来源")
    wav = _checked_path(config, _media_path(config, "wav", platform, source_id, wav_file))
    mp4 = _checked_path(config, _media_path(config, "video", platform, source_id, wav.with_suffix(".mp4").name))
    # 同一文件的并发请求共享结果（包括失败），不同片段可并行。完成后立即释放条目。
    with _CUT_GUARD:
        pending = _CUTS.get(mp4)
        if pending is None:
            future = _CUTS[mp4] = Future()
    if pending is not None:
        return dict(pending.result(), cached=True)
    try:
        result = _cut_video(config, wav, mp4, source_id, runner or subprocess.run, ffmpeg_bin)
        future.set_result(result)
        return result
    except Exception as exc:
        future.set_exception(exc)
        raise
    finally:
        with _CUT_GUARD:
            del _CUTS[mp4]


def _precut_error(exc):
    if isinstance(exc, _CutError):
        return str(exc)
    if isinstance(exc, FileNotFoundError):
        return "找不到 WAV 或切片清单"
    if isinstance(exc, ValueError):
        return "片段参数或清单无效"
    return "无法生成视频，请检查本地环境"


def precut_video_clips(config: IntakeConfig, *, scope: str = "all", delay_sec: float = 3.5,
                       cooldown_sec: float = 300.0, max_consecutive_failures: int = 3,
                       limit: int | None = None, follow_sec: float = 0.0, max_idle_rounds: int = 0,
                       runner=None, ffmpeg_bin: str | None = None, sleep=time.sleep, out=sys.stdout) -> dict:
    """串行预切。按片段统计目标和已有缓存，按实际尝试统计新切与失败。"""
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
            targets = collect_precut_targets(config, scope=scope)
            pending = deque()
            for target in targets:
                key = _clip_key(target)
                # 同名 WAV 可被采集进程重切。seen 仅用于统计，每轮重新判断缓存。
                if not target["has_video"]:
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

                if streak > max_consecutive_failures or (not cooldown_sec and streak == max_consecutive_failures):
                    return summary("circuit_breaker")
                if limit is not None and newly_cut + failed >= limit:
                    return summary("limit")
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
    # 只接受三个不重复的字符串字段，避免 JSON 默认的同名覆盖和非标准数值。
    data = dict(pairs)
    if (len(pairs) != 3 or data.keys() != {"platform", "source_id", "file"}
            or not all(isinstance(value, str) for value in data.values())):
        raise ValueError
    return data


def make_handler(config: IntakeConfig):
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

        def _send_bytes(self, body, content_type, status=HTTPStatus.OK):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if content_type.startswith("text/html"):
                self.send_header("Content-Security-Policy", "default-src 'none'; base-uri 'none'; "
                                 "script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; "
                                 "media-src 'self'; frame-src https://player.bilibili.com; frame-ancestors 'none'")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _send_json(self, payload, status=HTTPStatus.OK):
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            self._send_bytes(raw.encode("utf-8", "replace"), "application/json; charset=utf-8", status)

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
                elif route.startswith("/media/"):
                    # 媒体 URL 所有字段均为 ASCII 白名单，不解码或归一化任何分隔符。
                    kind, platform, source_id, filename = route[7:].split("/")
                    if kind not in ("wav", "video"):
                        raise ValueError
                    path = _media_path(config, kind, platform, source_id, filename)
                    self._send_media(_checked_path(config, path), kind)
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
            if self.path.partition("?")[0] != "/api/ensure-video":
                self._reject(HTTPStatus.NOT_FOUND, "未找到接口")
                return
            try:
                lengths = self.headers.get_all("Content-Length", [])
                if ("Transfer-Encoding" in self.headers or len(lengths) != 1
                        or not re.fullmatch(r"[0-9]{1,4}", lengths[0]) or not 0 < int(lengths[0]) <= 8192
                        or ("Content-Type" in self.headers and self.headers.get_content_type() != "application/json")):
                    raise ValueError
                raw = self.rfile.read(int(lengths[0]))
                body = json.loads(raw.decode("utf-8"), object_pairs_hook=_request_fields)
                if len(raw) != int(lengths[0]) or not isinstance(body, dict):
                    raise ValueError
                result = ensure_video_clip(config, body["platform"], body["source_id"], body["file"])
            except (ValueError, RecursionError):
                self._reject(HTTPStatus.BAD_REQUEST, "请提供有效的 B 站片段参数和 JSON 请求体")
            except FileNotFoundError:
                self._error(HTTPStatus.NOT_FOUND, "找不到对应的 WAV 或切片清单")
            except _CutError as exc:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
            except Exception:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "无法生成视频，请检查本地环境后重试")
            else:
                self._send_json(result)

    return PreviewHandler


class _IPv6Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6


def serve(root: Path | None = None, host: str = "127.0.0.1", port: int = 8765):
    if host not in _HOSTS:
        raise ValueError("仅支持 127.0.0.1、localhost 或 ::1")
    config = IntakeConfig(root=root or intake_root())
    server_type = _IPv6Server if host == "::1" else ThreadingHTTPServer
    address = "127.0.0.1" if host == "localhost" else host
    with server_type((address, port), make_handler(config)) as server:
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
    cli.add_argument("--scope", choices=_PRECUT_TIERS[::-1], default="all",
                     help="预切全部、每个版本首段或每款商品首段（默认全部）")
    cli.add_argument("--delay", type=float, default=3.5, help="相邻下载间隔秒数（默认 3.5）")
    cli.add_argument("--cooldown", type=float, default=300.0, help="连续失败 3 次后冷却秒数（默认 300，0 立即停止）")
    cli.add_argument("--limit", type=int, help="最多尝试的未缓存片段数")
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
        serve(args.root, args.host, args.port)
        return 0

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    result = precut_video_clips(IntakeConfig(root=args.root), scope=args.scope, delay_sec=args.delay,
                                cooldown_sec=args.cooldown, limit=args.limit, follow_sec=args.follow,
                                max_idle_rounds=args.idle_rounds if args.follow else 0,
                                sleep=time.sleep, out=sys.stdout)
    reasons = {"completed": "完成", "limit": "达到上限", "circuit_breaker": "连续失败，已熔断",
               "interrupted": "已中断"}
    print(f"预切{reasons[result['stopped_reason']]}，目标 {result['total_targets']}，"
          f"已有缓存 {result['already_cached']}，新切 {result['newly_cut']}，失败 {result['failed']}。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

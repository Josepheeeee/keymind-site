"""联网端只保留原始音轨和有效 CC，低清画面由调度器按需请求。"""
from contextlib import ExitStack
import hashlib
from http.client import HTTPException
from http.cookiejar import MozillaCookieJar
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener

from .config import IntakeConfig
from .providers.base import CookieExpiredError, RiskControlError, SearchParseError, check_payload, check_status
from .schemas import AudioMeta, Candidate, public_url


class AudioCorruptError(ValueError):
    """音频缺失、损坏或无法取得非零解码时长。"""


def resolve_ffmpeg() -> str:
    binary = shutil.which("ffmpeg")
    if binary:
        return binary
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _ffmpeg(path: Path, *options: str) -> subprocess.CompletedProcess:
    # 即使媒体被伪装成播放列表，离线校验也不允许通过 FFmpeg 访问网络。
    return subprocess.run(
        [resolve_ffmpeg(), "-nostdin", "-hide_banner", "-nostats", "-xerror",
         "-protocol_whitelist", "file,pipe", "-i", str(path), *options],
        timeout=1800, capture_output=True, encoding="utf-8", errors="replace",
    )


def _audio_info(result: subprocess.CompletedProcess) -> tuple[str, int, int]:
    # imageio-ffmpeg 不附带 ffprobe。仅读输入流，避免误取 null 输出的 PCM 编码。
    stream = re.search(r"Stream #0:\d+[^\n]*?Audio:\s+(\w+)[^\n]*?(\d+) Hz,\s*([^,\n]+)",
                       result.stderr.partition("Output #")[0])
    if result.returncode or not stream:
        raise AudioCorruptError("FFmpeg 无法解码音轨")
    codec, sample_rate, layout = stream.groups()
    channels = {"mono": 1, "stereo": 2, "quad": 4, "octagonal": 8}.get(layout.strip())
    if channels is None:
        # 5.1(side)、7.1.2 或未指定布局的 N channels。
        numbers = re.match(r"\d+(?:\.\d+)*", layout)
        if not numbers:
            raise AudioCorruptError("无法识别声道布局")
        channels = sum(int(n) for n in numbers.group().split("."))
    return codec, int(sample_rate), channels


def verify_audio(path: Path) -> AudioMeta:
    if not path.is_file() or not path.stat().st_size:
        raise AudioCorruptError("音轨缺失或为空")
    result = _ffmpeg(path, "-map", "0:a:0", "-progress", "pipe:1", "-f", "null", "-")
    codec, rate, channels = _audio_info(result)
    stamps = re.findall(r"^out_time_us=(\d+)$", result.stdout, re.MULTILINE)
    if not stamps or int(stamps[-1]) <= 0 or "progress=end" not in result.stdout:
        raise AudioCorruptError("解码未完成或时长为零")
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    return AudioMeta(path.name, codec, rate, channels, path.stat().st_size,
                     digest, True, int(stamps[-1]) / 1_000_000)


def _extract_audio(source: Path) -> Path:
    if source.suffix.lower() in {".m4a", ".opus"}:
        return source.replace(source.with_name("audio" + source.suffix.lower()))
    # 非分离流（以及 WebM）只封装，不重采样、不重编码。
    probe = _ffmpeg(source, "-map", "0:a:0", "-frames:a", "1", "-f", "null", "-")
    codec, _, _ = _audio_info(probe)
    ext = {"aac": "m4a", "alac": "m4a", "opus": "opus", "flac": "flac", "mp3": "mp3"}
    target = source.with_name("audio." + ext.get(codec, "mka"))
    if _ffmpeg(source, "-map", "0:a:0", "-vn", "-c:a", "copy", str(target)).returncode:
        raise AudioCorruptError("提取原始音轨失败")
    return target


def _validate_url(url: str, platform: str | None = None):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or not host or parsed.username is not None
            or any(c.isspace() for c in url)):
        raise ValueError("无效媒体地址")
    if platform and not ("." + host).endswith(f".{platform}.com"):
        raise ValueError("非平台页面地址")


class _HttpsRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_wall(detail: str):
    detail = re.sub(r"\x1b\[[0-9;]*m", "", detail)
    for code in re.findall(
        r"(?:http(?:/[\d.]+)?(?: error)?|client error|status(?:[_ ]?code)?|状态码|code)"
        r"""["']?\s*[:：=]?\s*["']?(-?\d{3})\b""",
        detail, re.I,
    ):
        check_status(code)
    if re.search(r"-352\b|v_voucher|captcha|verify_check|verify_url|验证码|滑块|安全验证|风控|请求频繁|"
                 r"too many requests", detail, re.I):
        raise RiskControlError("媒体请求触发平台风控")
    if re.search(r"login required|sign in|not logged in|请.*登录|未登录|(?:cookie|登录).{0,20}"
                 r"(?:失效|过期|无效|expired|invalid)|(?:invalid|expired) cookies?", detail, re.I):
        raise CookieExpiredError("媒体请求需要登录")


def _check_response_body(prefix: bytes):
    text = prefix.decode("utf-8-sig", "replace")
    try:
        payload = json.loads(text)
    except ValueError:
        _check_wall(text)
        return
    # 按值判定 JSON 验证字段。空的 verify_url 或 captcha=false 不代表触发验证。
    try:
        check_payload(payload)
    except SearchParseError:
        pass
    if isinstance(payload, dict):
        _check_wall(" ".join(str(payload.get(k, "")) for k in ("message", "msg", "status_msg", "error")))


def _check_tool_output(result, candidate: Candidate):
    # 工具可能以 0 退出或超时。只移除与已知标题、简介逐字相同的回显，保留独立告警。
    for output in (result.stdout, result.stderr):
        if not output:
            continue
        if isinstance(output, bytes):
            output = output.decode("utf-8", "replace")
        for label, value in (("标题|title", candidate.title), ("描述|简介|description", candidate.description)):
            if value and value in output:
                output = re.sub(rf"(?:{label})\s*[:：]\s*{re.escape(value)}", "", output, flags=re.I)
        _check_wall(output)


def _cookie_jar(cookie_file: Path) -> MozillaCookieJar:
    jar = MozillaCookieJar()
    if cookie_file.exists():
        jar.load(str(cookie_file), ignore_discard=True, ignore_expires=True)
        # Netscape 的 0 表示会话，而标准库默认把它当作 1970 年已过期。
        for cookie in jar:
            if cookie.expires == 0:
                cookie.expires, cookie.discard = None, True
        jar.clear_expired_cookies()
    return jar


def _direct(candidate: Candidate, cookie_file: Path, target: Path):
    _validate_url(candidate.stream_url)
    jar = _cookie_jar(cookie_file)
    # 由 CookieJar 按域、路径和 HTTPS 标志选择，禁止手工复制 Cookie 到 CDN。
    opener = build_opener(HTTPCookieProcessor(jar), _HttpsRedirect())
    request = Request(candidate.stream_url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
        "Referer": f"https://www.{candidate.platform}.com/",
    })
    try:
        with opener.open(request, timeout=45) as response, target.open("wb") as out:
            kind = response.headers.get("Content-Type", "").lower()
            prefix = response.read(8192)
            if (kind.startswith("text/") or "json" in kind or "mpegurl" in kind
                    or prefix.removeprefix(b"\xef\xbb\xbf").lstrip().startswith((b"{", b"<"))):
                _check_response_body(prefix)
                raise ValueError("直链未返回媒体流")
            out.write(prefix)
            shutil.copyfileobj(response, out)
            if not out.tell() or out.tell() != int(response.headers.get("Content-Length", out.tell())):
                raise ValueError("直链媒体不完整")
    except HTTPError as exc:
        with exc:
            check_status(exc.code)
            _check_wall(str(exc.reason))
            _check_response_body(exc.read(8192))
        raise


def _f2_command(url: str, cookies: Path, work: Path) -> list[str]:
    request = Request(url)
    _cookie_jar(cookies).add_cookie_header(request)
    config = {"douyin": {
        "url": url, "mode": "one", "path": str(work), "interval": "all",
        "cookie": request.get_header("Cookie", ""), "max_retries": 1,
        "music": False, "cover": False, "desc": False, "lyric": False,
    }}
    # JSON 是 YAML 的子集，使用标准库转义 Cookie、引号和 Windows 路径。
    path = work.parent / "douyin.yaml"
    path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    return [sys.executable, "-m", "f2", "dy", "-M", "one", "-c", str(path)]


def _xhs_command(binary: str, url: str, work: Path) -> list[str]:
    # 上游按 --settings 的父目录读取固定文件名。仅传公开页，签名参数留给 yt-dlp。
    path = work.parent / "settings.json"
    path.write_text(json.dumps({
        "cookie": "", "download_record": False, "record_data": False, "max_retry": 0,
        "image_download": False, "video_download": True,
    }), encoding="utf-8")
    return [binary, "--url", url, "--work_path", str(work), "--settings", str(path)]


def _platform_video(candidate: Candidate, cookies: Path, destination: Path) -> Path | None:
    """隔离工具的临时配置和工作目录，只移出唯一非空视频，后续由 FFmpeg 校验。"""
    if candidate.platform == "douyin":
        if importlib.util.find_spec("f2") is None:
            return None
    elif candidate.platform == "xiaohongshu":
        binary = os.environ.get("KEYMIND_XHS_DOWNLOADER") or shutil.which("xhs-downloader")
        if not binary:
            return None
    else:
        return None

    cookies.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cookies.parent) as tmp:
        work = Path(tmp).resolve() / "media"
        work.mkdir()
        url = public_url(candidate.url)
        command = (_f2_command(url, cookies, work) if candidate.platform == "douyin"
                   else _xhs_command(binary, url, work))
        try:
            result = subprocess.run(command, cwd=work, stdin=subprocess.DEVNULL,
                                    capture_output=True, encoding="utf-8", errors="replace",
                                    timeout=1800, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
            result = exc
        # 部分平台工具会捕获异常并以 0 退出。判断风控优先于退出码和文件。
        _check_tool_output(result, candidate)
        if isinstance(result, subprocess.SubprocessError) or result.returncode:
            return None
        videos = [p for p in work.rglob("*") if p.suffix.lower() in {".mp4", ".webm", ".mov", ".mkv"}
                  and p.is_file() and p.resolve().is_relative_to(work) and p.stat().st_size]
        if len(videos) != 1:
            return None
        return videos[0].replace(destination / ("platform" + videos[0].suffix.lower()))


def _yt_dlp(candidate: Candidate, cookie_file: Path, work: Path, video: bool) -> Path:
    url = candidate.url
    if candidate.platform == "xiaohongshu" and candidate.xsec_token:
        url += ("&" if "?" in url else "?") + urlencode(
            {"xsec_token": candidate.xsec_token, "xsec_source": "pc_search"})
    fmt = "bestvideo[height<=360]/best[height<=360]/worstvideo/worst" if video else "bestaudio/best"
    if video and candidate.platform == "bilibili":
        # 竖屏 360p 按短边选择。没有低清独立画面时不回退到更高分辨率或音视频合流。
        fmt = "bestvideo[height<=360]/bestvideo[width<=360]"
    command = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist",
               "--no-cache-dir", "--no-progress", "--no-overwrites", "--socket-timeout", "30",
               "--retries", "0", "--fragment-retries", "0", "--abort-on-unavailable-fragments",
               "--ffmpeg-location", resolve_ffmpeg(), "-f", fmt, "-o", "source.%(ext)s",
               "--batch-file", "-"]
    with ExitStack() as stack:
        if cookie_file.exists():
            # yt-dlp 会回写 cookie。副本仅在 runtime 中短暂存在，不进入 raw。
            tmp = stack.enter_context(tempfile.TemporaryDirectory(dir=cookie_file.parent))
            copy = shutil.copyfile(cookie_file, Path(tmp) / "cookies.txt")
            command.extend(["--cookies", str(copy.resolve())])
        cc = ["--write-subs", "--sub-format", "srt", "--sub-langs", "zh.*,en.*,ai-zh.*,ai-en.*"]
        attempts = [cc, []] if candidate.platform == "bilibili" and not video else [[]]
        for options in attempts:
            # 带签名的 URL 走 stdin，避免出现在系统进程列表、超时异常和诊断日志中。
            try:
                result = subprocess.run(command + options, cwd=work, input=url + "\n", capture_output=True,
                                        encoding="utf-8", errors="replace", timeout=1800)
            except subprocess.TimeoutExpired as exc:
                _check_tool_output(exc, candidate)
                raise TimeoutError("yt-dlp 下载超时") from None
            _check_tool_output(result, candidate)
            if not result.returncode:
                break
            detail = result.stderr.lower()
            # 仅字幕失败时保留音轨路径，后续由本地 ASR 补齐字幕。
            if options and ("subtitle" in detail or "字幕" in detail):
                continue
            if "timed out" in detail or "timeout" in detail:
                raise TimeoutError("yt-dlp 网络超时")
            raise RuntimeError(f"yt-dlp 下载失败，退出码 {result.returncode}")
    files = [p for p in work.glob("source.*") if len(p.suffixes) == 1
             and p.suffix not in {".srt", ".part", ".ytdl"} and p.stat().st_size]
    if len(files) != 1:
        raise RuntimeError("无法定位唯一媒体文件")
    return files[0]


def _select_cc(work: Path, duration: float) -> Path | None:
    from .asr import validate_srt
    # 先中文后英文，优先人工字幕。无效字幕交由本地转写处理。
    def order(path):
        return "zh" not in path.name, ".ai-" in path.name, path.name

    for subtitle in sorted(work.glob("source.*.srt"), key=order):
        try:
            if validate_srt(subtitle.read_text(encoding="utf-8-sig"), duration):
                return subtitle
        except ValueError:
            continue
    return None


class Downloader:
    def __init__(self, config: IntakeConfig):
        self.config = config

    def _source(self, candidate: Candidate, work: Path, video: bool) -> Path:
        _validate_url(candidate.url, candidate.platform)
        cookies = self.config.cookie_file(candidate.platform)
        if candidate.platform != "bilibili" and candidate.stream_url:
            target = work / "direct.mp4"
            try:
                _direct(candidate, cookies, target)
                return target
            except (CookieExpiredError, RiskControlError):
                raise
            except (OSError, ValueError, HTTPException, RuntimeError):
                target.unlink(missing_ok=True)
        try:
            media = _platform_video(candidate, cookies, work)
        except (OSError, ValueError, ImportError):
            # 工具缺失、无法启动或配置不可用时，继续使用页面提取器。
            media = None
        if media is not None:
            return media
        return _yt_dlp(candidate, cookies, work, video)

    def fetch(self, candidate: Candidate, directory: Path) -> AudioMeta:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            work = Path(tmp)
            audio = _extract_audio(self._source(candidate, work, video=False))
            meta = verify_audio(audio)
            cc = _select_cc(work, meta.duration_sec) if candidate.platform == "bilibili" else None
            native = directory / "native.srt"
            if cc:
                cc.replace(native)
            else:
                native.unlink(missing_ok=True)
            audio.replace(directory / meta.file)
            return meta

    def fetch_video(self, candidate: Candidate, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            source = self._source(candidate, Path(tmp), video=True)
            output = Path(tmp) / "ocr.mp4"
            result = _ffmpeg(source, "-map", "0:v:0", "-an", "-vf", "scale=-2:min(360\\,ih)",
                             "-c:v", "libx264", "-preset", "veryfast", str(output))
            if result.returncode or not output.is_file() or not output.stat().st_size:
                raise RuntimeError("无法生成 OCR 视频")
            return output.replace(directory / output.name)

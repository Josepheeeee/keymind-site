import os
import re
import shutil
import subprocess
import sys
import json
from pathlib import Path

from .core import inspect_wav


def ffmpeg():
    exe = os.getenv("FFMPEG") or shutil.which("ffmpeg")
    if not exe:
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
            exe = get_ffmpeg_exe()
        except ImportError:
            raise RuntimeError("请安装独立依赖或设置 FFMPEG")
    return exe


def run(*args):
    r = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-xerror", "-y", *args],
                       capture_output=True)
    if r.returncode:
        raise ValueError("FFmpeg 解码失败")
    return r.stdout


def decode(src, wav):
    tmp = wav.with_suffix(".part.wav")
    try:
        run("-i", src, "-map", "0:a:0", "-c:a", "pcm_s16le", tmp)
        duration = inspect_wav(tmp)
        tmp.replace(wav)
        return duration
    finally:
        tmp.unlink(missing_ok=True)


def video_duration(src):
    data = run("-i", src, "-map", "0:v:0", "-progress", "pipe:1", "-f", "null", "-")
    times = re.findall(rb"out_time_us=(\d+)", data)
    if not times or int(times[-1]) <= 0:
        raise ValueError("视频时长无效")
    return int(times[-1])//1000


def frame(src, pos, dest):
    run("-ss", str(pos/1000), "-i", src, "-frames:v", "1", "-abort_on", "empty_output", dest)
    return dest.name


def failure(stderr):
    code = re.search(rb"HTTP Error (\d+)", stderr)
    if code:
        return "HTTP "+code[1].decode()
    if re.search(rb"sign.?in|log.?in|cookies|bot confirmation",stderr,re.I):
        return "需登录或平台验证"
    return "公开探测失败，待核权限或网络"


def probe(url):
    cmd = [sys.executable, "-m","yt_dlp","--ignore-config","--no-playlist","--dump-single-json",
           "--skip-download","--retries","0","--extractor-retries","0","--socket-timeout","10"]
    try:
        r = subprocess.run(cmd+[url],capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise RuntimeError("元数据探测超时")
    if r.returncode or re.search(rb"HTTP Error (?:412|429|403)|sign in|login required",r.stderr,re.I):
        raise RuntimeError(failure(r.stderr))
    data = json.loads(r.stdout)
    return dict(title=data.get("title"),duration=data.get("duration"),
                subtitles=sorted(data.get("subtitles") or {}),
                auto=sorted(data.get("automatic_captions") or {}),
                audioOnly=any(f.get("vcodec")=="none" and f.get("acodec") not in (None,"none")
                              for f in data.get("formats",[])))


def fetch(url, target, video):
    """分轨下载。仅允许公开请求，出错即暂停批次，不留临时 URL。"""
    if shutil.disk_usage(target.parent).free < 2*1024**3:
        raise RuntimeError("剩余空间不足 2 GiB")
    pattern = target.with_suffix(".download")
    args = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist",
            "--no-simulate", "--no-progress", "--retries", "0", "--extractor-retries", "0",
            "--fragment-retries", "0", "--abort-on-unavailable-fragments",
            "--socket-timeout", "15", "--max-filesize", "500M",
            "--print", "%(duration)s", "--format-sort-force", "-S", "+res" if video else "+abr",
            "-f", "bv*" if video else "ba",
            "-o", str(pattern), url]
    result = subprocess.run(args, capture_output=True)
    if result.returncode or not pattern.exists():
        raise RuntimeError(failure(result.stderr))
    try:
        expected = float(result.stdout.strip())*1000
        if video:
            actual = video_duration(pattern)
        else:
            test = target.with_suffix(".check.wav")
            try:
                actual = decode(pattern, test)
            finally:
                test.unlink(missing_ok=True)
        if abs(actual-expected) > 1500:
            raise ValueError("媒体与来源时长不符")
    except Exception:
        pattern.replace(target.with_suffix(".rejected"))
        raise
    pattern.replace(target)

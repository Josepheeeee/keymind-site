"""从 B 站评测的章节与时间线定位外观、拆解和细节，仅预切选中的短片。"""
from collections import deque
from dataclasses import dataclass
import math
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from .asr import read_cues
from .download import resolve_ffmpeg
from .preview_server import (_checked_path, _download_section, _nonempty, _precut_error, _precut_stop,
                             _quality_sufficient, _read_json, _rows, _run_tool, _validate_quality,
                             _validate_source)
from .schemas import RawMeta, now, sanitize_detail
from .state import IntakeState, atomic_json


_ANGLES = {
    "appearance": re.compile(
        r"外观|颜值|设计|配色|开箱|外壳|机身|背面|背板|底壳|底面|配重|侧面|边框|细节|灯效|RGB|阳极|电泳|工艺|"
        r"涂层|旋钮|屏幕|造型|展示|特写", re.I),
    "teardown": re.compile(
        r"拆解|拆机|内部|内胆|结构|定位板|PCB|主板|填充|消音棉|夹心棉|底棉|轴下垫|硅胶|Gasket|Top|船壳|"
        r"卫星轴|排线|电池|磁吸碰珠|快拆", re.I),
    "detail": re.compile(
        r"前高|脚撑|接口|三模开关|开关|尺寸|重量|键帽|铭牌|装饰条|灯条|做工|缝隙|公差|轮廓|角度"),
}
_NOISE = re.compile(r"打字音|试打|声音测试|音质对比|总结|优缺点|购买建议|价格|片头|片尾|开场|恰饭")
_SHOWCASE_QUALITY_PRESETS = {
    "480p": ("bv[height<=480]+ba/b[height<=480]/bv[width<=480]+ba/wv+wa/w", "24"),
    "1080p": ("bv[height<=1080]+ba/b[height<=1080]/bv[width<=1920]+ba/bv+ba/b", "18"),
    "best": ("bv+ba/b", "18"),
}


def locate_showcase_windows(meta: RawMeta, cues: list[tuple[float, float, str]], *,
                            max_clips: int = 3) -> list[dict]:
    """先按角度各挑一段，再按关键词数补齐。相邻片段之间至少留出五秒。"""
    if meta.platform != "bilibili" or meta.video_type != "review" or max_clips < 1:
        return []
    total = meta.audio.duration_sec or meta.duration_sec
    if total < 8:
        return []
    candidates = []

    def add(source, text, start, end):
        # 向区间内取整，保证传给下载器的两位小数不跨章节或越过片尾。
        start = math.ceil(start * 100 - 1e-8) / 100
        end = math.floor(end * 100 + 1e-8) / 100
        duration = round(end - start, 2)
        if not 8 <= duration <= 15:
            return
        label = sanitize_detail(" ".join(re.sub(r"[\x00-\x1f\x7f]", " ", text).split()))
        # 只排除纯噪声，保留「开箱与试打」等混合标题。
        content = _NOISE.sub(" ", label)
        hits = {angle: set(terms) for angle, pattern in _ANGLES.items()
                if (terms := pattern.findall(content))}
        if not hits:
            return
        # 词数相同时优先开头点明的主题，避免把「结构设计」「键帽细节」都归为外观。
        angle = max(hits, key=lambda key: (len(hits[key]), -min(content.index(t) for t in hits[key])))
        keywords = sorted(set.union(*hits.values()))
        score = len(keywords) + int(angle in ("appearance", "teardown"))
        window = dict(angle=angle, source=source, label=label[:80], keywords=keywords,
                      start_sec=start, end_sec=end, duration_sec=duration)
        candidates.append(((-score, source != "chapter", start), window))

    for chapter in meta.chapters:
        start = chapter["start_sec"]
        stop = min(total, chapter["end_sec"])
        if stop - start >= 18:
            start += 2
        add("chapter", chapter["title"], start, min(stop, start + 12))
    for start, end, text in cues:
        if not 0 <= start < end or start >= total:
            continue
        left, right = max(0, start - 1), min(total, start + 11)
        if right - left < 8:
            left = max(0, right - 12)
        add("subtitle", text, left, right)

    ranked = [window for _, window in sorted(candidates, key=lambda item: item[0])]
    selected = []
    for angle in (*_ANGLES, None):
        for window in ranked:
            if len(selected) >= min(max_clips, 3):
                break
            if angle and window["angle"] != angle:
                continue
            if all(window["start_sec"] >= round(other["end_sec"] + 5, 2)
                   or other["start_sec"] >= round(window["end_sec"] + 5, 2) for other in selected):
                selected.append(window)
                if angle:
                    break
    selected.sort(key=lambda window: window["start_sec"])
    return [dict(window, file=f"showcase_{i:02}.mp4") for i, window in enumerate(selected, 1)]


@dataclass
class _Plan:
    source_id: str
    product_ids: list[str]
    directory: Path
    windows: list[dict]
    entries: dict[str, dict]

    def cached(self, window, quality, upgrade_quality):
        name = window["file"]
        if not _nonempty(self.directory / name):
            return False
        if not upgrade_quality:
            return True
        old = self.entries.get(name, {})
        return (_quality_sufficient(old.get("quality"), quality)
                and all(type(old.get(key)) in (int, float) and abs(old[key] - window[key]) < .5
                        for key in ("start_sec", "end_sec")))

    def cut(self, config, window, quality, runner, ffmpeg_bin):
        fmt, crf = _SHOWCASE_QUALITY_PRESETS[quality]
        ffmpeg = ffmpeg_bin or resolve_ffmpeg()
        self.directory.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.directory) as work:
            raw, output = Path(work) / "review.mp4", Path(work) / "mux.mp4"
            _download_section(config, self.source_id, window["start_sec"], window["end_sec"],
                              fmt=fmt, ffmpeg=ffmpeg, runner=runner, raw=raw, merge=True)
            _run_tool("FFmpeg", runner, [
                ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                "-protocol_whitelist", "file,pipe", "-i", str(raw), "-map", "0:v:0", "-map", "0:a:0?",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", crf, "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", "-map_metadata", "-1", "-movflags", "+faststart",
                str(output),
            ], output)
            name = window["file"]
            entry = dict(window, quality=quality, crf=int(crf), size_bytes=output.stat().st_size,
                         updated_at=now())
            output.replace(self.directory / name)
        # 每段落盘即发布，后续失败或中断仍保留已完成的片段及其他旧片段的真实时间。
        self.entries[name] = entry
        atomic_json(self.directory / "showcase_clips.json", {
            "platform": "bilibili", "source_id": self.source_id,
            "product_ids": self.product_ids, "quality": quality,
            "clips": [self.entries[key] for key in sorted(self.entries)],
        })


def _plan(config, meta, asset_dir, max_clips):
    _validate_source("bilibili", meta.source_id)
    directory = config.derived_dir / "showcase_clips" / "bilibili" / meta.source_id
    manifest = _checked_path(config, directory / "showcase_clips.json")
    _checked_path(config, directory / "showcase_clips.json.tmp")
    timeline = _checked_path(config, Path(asset_dir) / "timeline.srt")
    try:
        cues = read_cues(timeline)
    except (OSError, ValueError):
        # 字幕不可读或格式损坏时，仍可依据章节选段。
        cues = []
    windows = locate_showcase_windows(meta, cues, max_clips=max_clips)
    # 缩小 max_clips 时，不能丢失本次未处理片段的画质和时间记录。
    names = {f"showcase_{i:02}.mp4" for i in range(1, 4)}
    entries = {row["file"]: row for row in _rows(_read_json(manifest).get("clips"))
               if isinstance(row.get("file"), str) and row["file"] in names}
    return _Plan(meta.source_id, list(meta.product_ids), manifest.parent, windows, entries)


def _summary(assets):
    return dict(total_assets=assets, total_targets=0, already_cached=0, newly_cut=0,
                failed=0, no_window=0, stopped_reason="completed")


def ensure_showcase_clips(config, meta, asset_dir, *, quality="1080p", upgrade_quality=False,
                          max_clips=3, runner=None, ffmpeg_bin=None):
    """为单条评测生成缓存。无章节或字幕证据时不下载。"""
    _validate_quality(quality)
    if meta.platform != "bilibili" or meta.video_type != "review":
        return dict(_summary(0), clips=[])
    plan = _plan(config, meta, asset_dir, max_clips)
    result = dict(_summary(1), total_targets=len(plan.windows), no_window=int(not plan.windows), clips=[])
    for window in plan.windows:
        if plan.cached(window, quality, upgrade_quality):
            result["already_cached"] += 1
        else:
            plan.cut(config, window, quality, runner or subprocess.run, ffmpeg_bin)
            result["newly_cut"] += 1
        result["clips"].append(plan.entries.get(window["file"], window))
    return result


def _reviews(state, product_ids):
    ids = tuple(product_ids or ())
    if product_ids is not None and not ids:
        return []
    condition = f" AND product_id IN ({','.join('?' for _ in ids)})" if ids else ""
    return state.rows("""SELECT DISTINCT source_id, meta_json FROM raw_assets
        JOIN asset_products USING(platform,source_id)
        WHERE platform='bilibili' AND video_type='review' AND fetch_status='done'"""
                      + condition + " ORDER BY source_id", ids)


def precut_showcase_clips(config, *, state=None, product_ids=None, quality="1080p", upgrade_quality=False,
                          max_clips=3, delay_sec=3.5, cooldown_sec=300.0, max_consecutive_failures=3,
                          limit=None, runner=None, ffmpeg_bin=None, sleep=time.sleep, out=sys.stdout):
    """按来源去重后串行预切，仅读取原料索引，不改采集或派生状态。"""
    _validate_quality(quality)
    if any(not 0 <= value < math.inf for value in (delay_sec, cooldown_sec)):
        raise ValueError("等待秒数必须是有限非负数")
    if max_consecutive_failures < 1 or (limit is not None and limit < 1):
        raise ValueError("预切次数无效")
    if state is None:
        with IntakeState(config) as local:
            rows = _reviews(local, product_ids)
    else:
        rows = _reviews(state, product_ids)
    result = _summary(len(rows))
    pending = deque()
    streak = 0

    def limited_run(command, **options):
        if command[1:3] == ["-m", "yt_dlp"] and delay_sec:
            sleep(delay_sec)
        return (runner or subprocess.run)(command, **options)

    try:
        for row in rows:
            try:
                meta = RawMeta.from_json(row["meta_json"])
                if meta.key != ("bilibili", row["source_id"]) or meta.video_type != "review":
                    raise ValueError("原料与索引不符")
                plan = _plan(config, meta, config.asset_dir(*meta.key), max_clips)
            except Exception:
                result["failed"] += 1
                print("评测原料或时间线无效，已跳过该来源。", file=out, flush=True)
                continue
            result["no_window"] += int(not plan.windows)
            result["total_targets"] += len(plan.windows)
            for window in plan.windows:
                if plan.cached(window, quality, upgrade_quality):
                    result["already_cached"] += 1
                else:
                    pending.append((plan, window))

        attempts = 0
        while pending:
            plan, window = pending.popleft()
            prefix = f"{plan.source_id} {window['file']}"
            try:
                plan.cut(config, window, quality, limited_run, ffmpeg_bin)
            except Exception as exc:
                result["failed"] += 1
                streak += 1
                print(prefix, "失败", _precut_error(exc), file=out, flush=True)
            else:
                result["newly_cut"] += 1
                streak = 0
                print(prefix, "预切完成", file=out, flush=True)
            attempts += 1
            reason = _precut_stop(streak, max_consecutive_failures, cooldown_sec, attempts, limit)
            if reason:
                result["stopped_reason"] = reason
                break
            if streak == max_consecutive_failures:
                print(f"连续失败 {streak} 次，冷却 {cooldown_sec:g} 秒后再试一次。", file=out, flush=True)
                sleep(cooldown_sec)
                if not pending:
                    pending.append((plan, window))
    except KeyboardInterrupt:
        result["stopped_reason"] = "interrupted"
    return result

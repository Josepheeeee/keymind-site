"""按型号歧义和分轴定位需要抽帧。临时画面的下载与清理由调度器负责。"""
from functools import cache
from pathlib import Path
import re
import subprocess

from .catalog import load_catalog
from .matcher import Matcher
from .schemas import OcrCard, Product, RawMeta
from .variants import extract_switches_from_text, normalize_switch_name

_RELEVANT = re.compile(r"试打|打字|声音|听感|敲击|轴体|键盘|拆解|参数|评测|实测|开箱|typing|sound", re.I)


@cache
def _matcher():
    return Matcher(load_catalog())


def _chapters(meta):
    return [c for c in meta.chapters if c["start_sec"] < meta.duration_sec]


def needs_switch_ocr(meta: RawMeta) -> bool:
    """一章列出多轴不能证明各轴的试听区间。章节须逐轴覆盖。"""
    hints = getattr(meta, "switch_hints", ())
    if len(hints) < 2:
        return False
    if meta.platform != "bilibili":
        return True
    remaining = {normalize_switch_name(name).casefold() for name in hints}
    for chapter in _chapters(meta):
        names = extract_switches_from_text(chapter["title"], hints)
        if len(names) == 1:
            remaining.discard(normalize_switch_name(names[0]).casefold())
    return bool(remaining)


def needs_ocr(meta: RawMeta, products: list[Product], srt_text: str = "") -> bool:
    """多个关联商品均有独立 B 站章节才能跳过合集 OCR。标签不能证明视频归属。"""
    if needs_switch_ocr(meta):
        return True
    if meta.is_compilation:
        if meta.platform != "bilibili":
            return True
        remaining = set(products)
        for c in _chapters(meta):
            matches = []
            for product in products:
                own, sibling = _matcher().evidence(product, c["title"])
                if own and not sibling:
                    matches.append(product)
            if len(matches) == 1:
                remaining.discard(matches[0])
        return bool(remaining)
    # 排除 SRT 序号和时间码，避免把数字型号误判为命中。
    speech = " ".join(line for line in srt_text.splitlines()
                      if not line.strip().isdigit() and "-->" not in line)
    for product in products:
        evidence = [_matcher().evidence(product, text)
                    for text in (meta.title, meta.description, speech) if text]
        if not any(own for own, _ in evidence) or any(sibling for _, sibling in evidence):
            return True
    return False


def sample_times(meta, products):
    """先取型号命中的章节，型号缺失时优先选试打、拆解等通用章节。"""
    chapters = _chapters(meta)
    dense = needs_switch_ocr(meta)
    step = (2.0 if meta.duration_sec <= 240 else 3.0) if dense else 5.0
    # 未分轴的章节外也可能有短暂的试打标题卡。
    if dense or not chapters:
        intervals = [(0, meta.duration_sec)]
    else:
        selected = []
        covered = set()
        for chapter in chapters:
            hits = {p for p in products if _matcher().evidence(p, chapter["title"])[0]}
            if hits:
                selected.append(chapter)
                covered.update(hits)
        if set(products) - covered:
            general = [c for c in chapters if c not in selected and
                       not any(_matcher().evidence(p, c["title"])[1] for p in products)]
            selected.extend([c for c in general if _RELEVANT.search(c["title"])] or general)
        intervals = sorted((c["start_sec"], min(c["end_sec"], meta.duration_sec)) for c in selected)
    for start, end in intervals:
        t = start + min(1.0, (end - start) / 2)
        while t < end:
            yield t
            t += step


def _frame(video, time_sec):
    from .download import resolve_ffmpeg

    cmd = [resolve_ffmpeg(), "-nostdin", "-v", "error", "-ss", f"{time_sec:.3f}",
           "-protocol_whitelist", "file,pipe", "-i", str(video), "-frames:v", "1",
           "-f", "image2pipe", "-c:v", "png", "pipe:1"]
    return subprocess.run(cmd, check=True, capture_output=True, timeout=45).stdout


def _scene_times(video, duration):
    """短对比片的换轴可能落在两次采样之间，补读切镜后的第一帧。"""
    from .download import resolve_ffmpeg

    cmd = [resolve_ffmpeg(), "-nostdin", "-hide_banner", "-protocol_whitelist", "file,pipe",
           "-i", str(video), "-vf", "fps=10,scale=128:72,format=gray,select='gt(scene,0.20)',showinfo",
           "-an", "-f", "null", "-"]
    result = subprocess.run(cmd, capture_output=True, timeout=180)
    last = -1
    for stamp in re.findall(rb"pts_time:([\d.]+)", result.stderr):
        moment = round(float(stamp) + 0.05, 2)
        if last + 1 <= moment < duration:
            yield moment
            last = moment


def _panel_frames(video, timestamp):
    from .download import resolve_ffmpeg

    cmd = [resolve_ffmpeg(), "-nostdin", "-v", "error", "-ss", str(timestamp),
           "-protocol_whitelist", "file,pipe", "-i", str(video), "-frames:v", "4",
           "-vf", "fps=8,scale=128:72,format=gray", "-f", "rawvideo", "pipe:1"]
    return subprocess.run(cmd, capture_output=True, timeout=45).stdout


def _moving_panel(data):
    """四格对比中，仅在同一格持续运动、其余三格静止时采信该格。跳过格顶文字。"""
    size = 128 * 72
    if len(data) != 4 * size:
        return None
    active = set()
    for offset in range(0, 3 * size, size):
        changes = [0] * 4
        for y in range(72):
            if y % 36 < 8:
                continue
            for x in range(128):
                i = offset + 128 * y + x
                if abs(data[i] - data[i + size]) > 12:
                    changes[y // 36 * 2 + x // 64] += 1
        # 约 2% 的区域有明显帧差。其它格须接近静止，不能仅凭相对亮度选轴。
        if max(changes) < 36 or sorted(changes)[-2] > 9:
            return None
        active.add(changes.index(max(changes)))
    return active.pop() if len(active) == 1 else None


def _panel_labels(rows, frame, video, timestamp, hints):
    labels = [(i, box) for i, (box, text, _) in enumerate(rows)
              if box and len(extract_switches_from_text(text, hints)) == 1]
    if len(labels) != 4:
        return {}
    # _frame 固定输出 PNG。IHDR 的宽高对应 RapidOCR 框的原始坐标。
    width, height = int.from_bytes(frame[16:20]), int.from_bytes(frame[20:24])
    panels = {i: 2 * (box[0][1] >= height / 2) + (box[0][0] >= width / 2) for i, box in labels}
    if set(panels.values()) != {0, 1, 2, 3}:
        return {}
    active = _moving_panel(_panel_frames(video, timestamp))
    return {i: panel == active for i, panel in panels.items()} if active is not None else {}


class OcrEngine:
    def __init__(self, config):
        self.reader = None

    def process(self, meta: RawMeta, products: list[Product], directory: Path) -> list[OcrCard]:
        video = directory / "ocr.mp4"
        if not video.is_file():
            raise FileNotFoundError(video)
        if self.reader is None:
            from rapidocr_onnxruntime import RapidOCR

            self.reader = RapidOCR(intra_op_num_threads=4, inter_op_num_threads=1)
        frames = 0
        cards = []
        times = set(sample_times(meta, products))
        dense = needs_switch_ocr(meta)
        if dense and meta.duration_sec <= 240:
            times.update(_scene_times(video, meta.duration_sec))
        for timestamp in sorted(times):
            frame = _frame(video, timestamp)
            if not frame:
                continue
            frames += 1
            rows, _ = self.reader(frame)
            rows = rows or []
            labels = _panel_labels(rows, frame, video, timestamp, meta.switch_hints) if dense else {}
            for i, (_, text, score) in enumerate(rows):
                if text.strip():
                    cards.append(OcrCard(timestamp, text.strip(), float(score), labels.get(i)))
        if not frames:
            raise ValueError("没有可识别的相关章节画面")
        return cards

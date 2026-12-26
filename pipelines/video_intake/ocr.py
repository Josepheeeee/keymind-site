"""仅在型号归属不明时对本地临时视频抽帧。下载与清理由调度器负责。"""
from functools import cache
from pathlib import Path
import re
import subprocess

from .catalog import load_catalog
from .matcher import Matcher
from .schemas import OcrCard, Product, RawMeta

_RELEVANT = re.compile(r"试打|打字|声音|听感|敲击|轴体|键盘|拆解|参数|评测|实测|开箱|typing|sound", re.I)


@cache
def _matcher():
    return Matcher(load_catalog())


def _chapters(meta):
    return [c for c in meta.chapters if c["start_sec"] < meta.duration_sec]


def needs_ocr(meta: RawMeta, products: list[Product], srt_text: str = "") -> bool:
    """多个关联商品均有独立 B 站章节才能跳过合集 OCR。标签不能证明视频归属。"""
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
    if not chapters:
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
            t += 5


def _frame(video, time_sec):
    from .download import resolve_ffmpeg

    cmd = [resolve_ffmpeg(), "-nostdin", "-v", "error", "-ss", f"{time_sec:.3f}",
           "-protocol_whitelist", "file,pipe", "-i", str(video), "-frames:v", "1",
           "-f", "image2pipe", "-c:v", "png", "pipe:1"]
    return subprocess.run(cmd, check=True, capture_output=True, timeout=45).stdout


class OcrEngine:
    def __init__(self, config):
        self.reader = None

    def process(self, meta: RawMeta, products: list[Product], directory: Path) -> list[OcrCard]:
        video = directory / "ocr.mp4"
        if not video.is_file():
            raise FileNotFoundError(video)
        if self.reader is None:
            from rapidocr_onnxruntime import RapidOCR

            self.reader = RapidOCR()
        frames = 0
        cards = []
        for timestamp in sample_times(meta, products):
            frame = _frame(video, timestamp)
            if not frame:
                continue
            frames += 1
            rows, _ = self.reader(frame)
            for _, text, score in rows or []:
                if text.strip():
                    cards.append(OcrCard(timestamp, text.strip(), float(score)))
        if not frames:
            raise ValueError("没有可识别的相关章节画面")
        return cards

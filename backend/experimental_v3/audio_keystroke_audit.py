"""V3 同版原声离线复核。运行 python -m backend.experimental_v3.audio_keystroke_audit --help。"""
import argparse
import json
import sqlite3
import wave
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

from backend.infrastructure.catalog_v3_adapter import _clip_file, _same_version


NOTES = {
    "ok_both": "已检出小键与独立大键",
    "missing_big_key": "已先放行最沉真实切片，未检出明确独立大键，待人工复核/补录",
    "no_onset_detected": "已先放行峰值原始切片，未检出清晰单键波峰，待人工复核",
    "missing_recording": "暂无同版实录，待补录",
}


@dataclass(frozen=True)
class Slice:
    start_sample: int
    end_sample: int
    weight: float
    peak_rms: float


@dataclass
class Analysis:
    status: str
    small: list[Slice]
    big: list[Slice]
    spectral_gap: float = 0.0

    @property
    def counts(self):
        # 放行的备用切片不能重复计为检测结果。
        small = len(self.small) if self.status in ("ok_both", "missing_big_key") else 0
        big = len(self.big) if self.status == "ok_both" else 0
        return small + big, small, big


def extract_keystroke_slices(samples, sample_rate):
    """与 keystrokeSampler.ts 同步。频谱只用于选段，源数据保持原样。"""
    if not len(samples):
        return Analysis("missing_recording", [], [])
    x = np.asarray(samples, dtype=np.float64)

    def ms(n):
        return (sample_rate * n + 500) // 1000

    hop = ms(10)
    frames = np.pad(x, (0, -len(x) % hop)).reshape(-1, hop)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    floor = np.sort(rms)[len(rms) // 4]
    threshold = max(1e-7, 2 * floor, .14 * rms.max())
    candidates = [
        i for i in range(1, len(rms))
        if rms[i] >= threshold and rms[i] > rms[i-1]
        and (i + 1 == len(rms) or rms[i] >= rms[i+1])
        and rms[i] >= 1.8 * min(rms[max(0, i-3):i])
    ]
    def start_of(i):
        return max(0, min(i * hop - ms(12), len(x) - ms(180)))

    # 尾部不足 180 ms 时只保留共用同一窗口的最强峰。
    peaks = []
    for i in sorted(candidates, key=lambda k: -rms[k]):
        if all(abs(i - j) * hop >= ms(80) and start_of(i) != start_of(j) for j in peaks):
            peaks.append(i)
    if not peaks:
        length = min(len(x), ms(180))
        start = max(0, min(int(np.argmax(np.abs(x))) - length // 2, len(x) - length))
        peak = Slice(start, start + length, 0, float(rms.max()))
        return Analysis("no_onset_detected", [peak], [peak])

    freq = np.fft.rfftfreq(2048, 1 / sample_rate)
    slices = []
    for i in sorted(peaks):
        attack = i * hop
        power = np.abs(np.fft.rfft(x[attack:attack + 2048], n=2048)) ** 2
        low = power[(freq > 0) & (freq < 600)].sum()
        high = power[freq > 1200].sum()
        weight = float(low / (low + high + 1e-18))
        start = start_of(i)
        slices.append(Slice(start, min(len(x), start + ms(200)), weight, float(rms[i])))

    ranked = sorted(slices, key=lambda s: s.weight)
    cut = len(ranked)
    gap = 0.0
    # 只考察高低频能量占比较高的少数派，避免把整段偏闷的录音硬分为两组。
    for i in range((len(ranked) + 1) // 2, len(ranked)):
        delta = ranked[i].weight - ranked[i-1].weight
        if delta > gap:
            gap, cut = delta, i
    small, big = ranked[:cut], ranked[cut:]
    if (gap >= .11 and big[0].weight >= .35
            and big[0].weight >= np.median([s.weight for s in small]) + .22
            and np.median([s.peak_rms for s in big]) >= .8 * np.median([s.peak_rms for s in small])):
        return Analysis("ok_both", small, big, gap)
    loudest = max(s.peak_rms for s in slices)
    deepest = max(slices, key=lambda s: s.weight + .15 * s.peak_rms / loudest)
    return Analysis("missing_big_key", slices, [deepest], gap)


def version_status(clips):
    # 网页只加载前三段。任何峰值兜底都要提示复核，其他段若有独立大键则优先使用。
    statuses = {c.status for c in clips[:3]}
    for status in ("no_onset_detected", "ok_both", "missing_big_key"):
        if status in statuses:
            return status
    return "missing_recording"


def read_clip(path):
    with wave.open(str(path), "rb") as wav:
        rate, size = wav.getframerate(), wav.getsampwidth()
        raw = wav.readframes(wav.getnframes())
        if size == 3:
            b = np.frombuffer(raw, dtype="u1").reshape(-1, 3).astype(np.int32)
            samples = (b[:, 0] << 8 | b[:, 1] << 16 | b[:, 2] << 24) >> 8
        elif size == 1:
            samples = np.frombuffer(raw, dtype="u1").astype(np.int16) - 128
        else:
            samples = np.frombuffer(raw, dtype=f"<i{size}")
        # 与浏览器相同，首声道只用于定位，实际播放器保留全部声道。
        mono = samples[::wav.getnchannels()].astype(np.float32) / (2.0 ** (8 * size - 1))
        return mono, rate


def review(status):
    return status, "否" if status == "ok_both" else "是", NOTES[status]


def scan(db, audio_root):
    versions, details = [], []
    for row in db.execute("""
            SELECT v.*, brand, model_name FROM product_versions v
            JOIN product_models USING(model_id, category)
            WHERE v.category='keyboard' ORDER BY version_id"""):
        identity = (row["model_id"], row["brand"], row["model_name"], row["version_id"])
        clips = []
        for clip in json.loads(row["audio_clips_json"]) or []:
            if not _same_version(clip, row):
                continue
            found = _clip_file(clip, None, audio_root)
            if not found or found[1].suffix.lower() != ".wav":
                continue
            path = found[1]
            samples, rate = read_clip(path)
            analysis = extract_keystroke_slices(samples, rate)
            clips.append(analysis)
            details.append((*identity, path.relative_to(audio_root).as_posix(), round(len(samples) / rate, 4),
                            rate, *analysis.counts, round(analysis.spectral_gap, 6), *review(analysis.status)))
        status = version_status(clips)
        counts = [sum(c.counts[i] for c in clips) for i in range(3)]
        distinct = any(c.status == "ok_both" for c in clips[:3])
        versions.append((*identity, row["variant_label"], row["switch_name_norm"] or "未知",
                         len(clips), *counts, "是" if distinct else "否", *review(status)))
    return versions, details


MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml."
child = ET.SubElement


def styles():
    root = ET.Element("styleSheet", xmlns=MAIN)
    fonts = child(root, "fonts", count="3")
    for color in ("243D38", "134E4A", "92400E"):
        font = child(fonts, "font")
        child(font, "name", val="Helvetica Neue")
        if color != "243D38":
            child(font, "b")
        child(font, "color", rgb="FF" + color)
        child(font, "sz", val="10")
    fills = child(root, "fills", count="4")
    for pattern, color in (("none", ""), ("gray125", ""), ("solid", "D8EFE9"), ("solid", "FEF3C7")):
        fill = child(child(fills, "fill"), "patternFill", patternType=pattern)
        if color:
            child(fill, "fgColor", rgb="FF" + color)
            child(fill, "bgColor", indexed="64")
    child(child(root, "borders", count="1"), "border")
    base = dict(numFmtId="0", borderId="0")
    child(child(root, "cellStyleXfs", count="1"), "xf", fontId="0", fillId="0", **base)
    formats = child(root, "cellXfs", count="3")
    for font, fill in (("0", "0"), ("1", "2"), ("2", "3")):
        xf = child(formats, "xf", **base, fontId=font, fillId=fill, xfId="0",
                   applyFont="1", applyFill="1", applyAlignment="1")
        align = child(xf, "alignment", vertical="center", wrapText="1")
        if font != "0":
            align.set("horizontal", "center")
    child(child(root, "cellStyles", count="1"), "cellStyle", name="Normal", xfId="0", builtinId="0")
    return root


@dataclass(frozen=True)
class Sheet:
    title: str
    rows: list[tuple]
    widths: list[int]
    highlight_col: int | None = None
    row_height: int = 36


def worksheet(rows, widths, highlight_col: int | None = None, *, row_height: int = 36):
    root = ET.Element("worksheet", xmlns=MAIN)
    area = f"A1:{chr(64 + len(widths))}{len(rows)}"
    child(root, "dimension", ref=area)
    view = child(child(root, "sheetViews"), "sheetView", workbookViewId="0")
    child(view, "pane", ySplit="1", topLeftCell="A2", activePane="bottomLeft", state="frozen")
    cols = child(root, "cols")
    for j, width in enumerate(widths, 1):
        child(cols, "col", min=str(j), max=str(j), width=str(width), customWidth="1")
    data = child(root, "sheetData")
    for i, values in enumerate(rows, 1):
        height = 26 if i == 1 else row_height
        row = child(data, "row", r=str(i), ht=str(height), customHeight="1")
        for j, value in enumerate(values):
            style = "1" if i == 1 else "2" if j == highlight_col and value == "是" else "0"
            cell = child(row, "c", r=chr(65+j) + str(i), s=style)
            if isinstance(value, (int, float)):
                child(cell, "v").text = str(value)
            else:
                cell.set("t", "inlineStr")
                child(child(cell, "is"), "t").text = str(value)
    child(root, "autoFilter", ref=area)
    return root


def write_workbook(out, tables: list[Sheet]):
    types = ET.Element("Types", xmlns=PACKAGE + "/content-types")
    child(types, "Default", Extension="rels", ContentType="application/vnd.openxmlformats-package.relationships+xml")
    child(types, "Default", Extension="xml", ContentType="application/xml")
    book = ET.Element("workbook", {"xmlns": MAIN, "xmlns:r": REL})
    sheets = child(book, "sheets")
    package = ET.Element("Relationships", xmlns=PACKAGE + "/relationships")
    relations = ET.Element("Relationships", xmlns=PACKAGE + "/relationships")

    def part(parent, index, kind, target, content):
        child(parent, "Relationship", Id=f"rId{index}", Type=REL + "/" + kind, Target=target)
        name = target if parent is package else "xl/" + target
        child(types, "Override", PartName="/" + name, ContentType=MIME + content + "+xml")
        return name

    out.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(out, "w", ZIP_DEFLATED) as archive:
        def save(name, root):
            archive.writestr(name, ET.tostring(root, encoding="utf-8", xml_declaration=True))

        for i, table in enumerate(tables, 1):
            child(sheets, "sheet", {"name": table.title, "sheetId": str(i), "r:id": f"rId{i}"})
            name = part(relations, i, "worksheet", f"worksheets/sheet{i}.xml", "worksheet")
            save(name, worksheet(table.rows, table.widths, highlight_col=table.highlight_col,
                                 row_height=table.row_height))
        save(part(relations, len(tables)+1, "styles", "styles.xml", "styles"), styles())
        save(part(package, 1, "officeDocument", "xl/workbook.xml", "sheet.main"), book)
        save("xl/_rels/workbook.xml.rels", relations)
        save("_rels/.rels", package)
        save("[Content_Types].xml", types)


def generate(db_path, audio_root, out):
    root = audio_root.resolve(strict=True)
    if not root.is_dir() or out.suffix.lower() != ".xlsx":
        raise ValueError("请指定录音目录和 .xlsx 输出文件")
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        models = db.execute("SELECT count(*) FROM product_models WHERE category='keyboard'").fetchone()[0]
        versions, details = scan(db, root)
    ids = ("型号编号", "品牌", "型号", "版本编号")
    peaks = ("总波峰数", "小键波峰数", "大键波峰数")
    flags = ("审计状态", "待复核", "复核说明")
    v_header = (*ids, "版本名称", "轴体", "录音数", *peaks, "独立大键", *flags)
    c_header = (*ids, "录音文件", "时长（秒）", "采样率（Hz）", *peaks, "频谱差值", *flags)
    status_col = v_header.index("审计状态")
    review_col = v_header.index("待复核")
    counts = Counter(row[status_col] for row in versions)
    pending = sum(row[review_col] == "是" for row in versions)
    summary = [
        ("审计项目", "统计结果", "说明"),
        ("型号数", models, db_path.name),
        ("版本数", len(versions), "版本状态按网页取样的前三段同版实录判断"),
        ("分析录音数", len(details), "波峰数合计涵盖全部录音，备用切片不重复计数"),
        *((status, counts[status], note) for status, note in NOTES.items()),
        ("待复核版本数", pending, "在版本复核清单中筛选「待复核」为「是」"),
        ("生成时间", datetime.now().astimezone().isoformat(timespec="seconds"), "本机时间"),
    ]
    common = [15, 20, 24, 36]
    tail = [13, 15, 15, 15, 25, 13, 54]
    write_workbook(out, [
        Sheet("汇总统计", summary, [28, 32, 72], row_height=23),
        Sheet("版本复核清单", [v_header, *versions], [*common, 40, 28, 12, *tail],
              highlight_col=review_col),
        Sheet("录音切段明细", [c_header, *details], [*common, 48, 15, 17, *tail],
              highlight_col=c_header.index("待复核")),
    ])
    return {key: value for key, value, _ in summary[1:]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("--db", "--audio-root", "--out"):
        parser.add_argument(flag, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(generate(args.db, args.audio_root, args.out), ensure_ascii=False))

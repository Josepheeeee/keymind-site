"""由 SQLite 导出可重建快照。校验不改写原料或问题账本。"""
from collections import Counter
import hashlib
import json
import math

from .catalog import PILOT_IDS
from .config import TYPES
from .schemas import IssueRecord, OcrCard, RawMeta, VoiceInfo, require, sanitize_detail
from .state import atomic_json, atomic_write


def _scope(ids, index):
    counts = {}
    for pid in ids:
        records = index.get(pid, [])
        done = [r for r in records if r["asr_status"] == "done"]
        counts[pid] = {"fetched": len(records), **{k: sum(r["video_type"] == k for r in done)
                                                    for k in TYPES}}
    missing = [pid for pid, c in counts.items() if not any(c[k] for k in TYPES)]
    return {"total_products": len(ids), "covered_products": len(ids) - len(missing),
            "zero_hit_products": missing, "counts": counts}


def export_snapshots(state, products):
    directory = state.config.index_dir
    with state.lock:
        rows = state.assets()
        issues = state.issues()
        runs = state.rows("SELECT * FROM runs ORDER BY id DESC LIMIT 1")
        index = {}
        for link in state.rows("""SELECT product_id,platform,source_id,video_type,asr_status,
            ocr_status,collected_pass FROM asset_products JOIN raw_assets USING(platform,source_id)
            ORDER BY product_id,platform,source_id"""):
            entry = dict(link)
            pid = entry.pop("product_id")
            entry["path"] = f"raw/{entry['platform']}/{entry['source_id']}"
            index.setdefault(pid, []).append(entry)
        full = _scope([p.product_id for p in products if p.category != "键帽"], index)
        done = [r for r in rows if r["asr_status"] == "done"]
        coverage = {
            "full": full, "pilot": _scope(PILOT_IDS, index),
            "fetched_assets": len(rows), "completed_assets": len(done),
            "by_platform_sources": dict(Counter(r["platform"] for r in done)),
            "by_pass": dict(Counter(str(r["collected_pass"]) for r in done)),
            "under_quota": [pid for pid, c in full["counts"].items()
                            if any(c[k] < state.config.target(k) for k in TYPES)],
        }
        groups = {}
        for issue in issues:
            group = groups.setdefault(issue.code, {"count": 0, "product_ids": set(),
                                                  "platforms": set(), "queries": set(), "urls": set()})
            group["count"] += 1
            for field, value in (("product_ids", issue.product_id), ("platforms", issue.platform),
                                 ("queries", issue.query), ("urls", issue.url)):
                if value:
                    group[field].add(value)
        summary = {"passes_completed": runs[0]["passes_completed"] if runs else 0,
                   "issues_by_code": {code: {k: sorted(v) if isinstance(v, set) else v
                                             for k, v in group.items()} for code, group in groups.items()}}
        atomic_json(directory / "products_raw.json", index)
        atomic_json(directory / "coverage.json", coverage)
        atomic_write(directory / "issues.jsonl", "".join(i.to_json() + "\n" for i in issues))
        atomic_json(directory / "issue_summary.json", summary)
    return coverage


def _verify_asset(state, row, decode):
    from .asr import parse_srt, validate_srt
    meta = RawMeta.from_json(row["meta_json"])
    require(meta.key == (row["platform"], row["source_id"]) and meta.video_type == row["video_type"]
            and meta.collected_pass == row["collected_pass"], "数据库字段与元数据不一致")
    require(row["fetch_status"] == row["asr_status"] == "done", "下载或转写未完成")
    require(row["ocr_status"] in ("failed", "skipped", "done")
            and (row["ocr_status"] == "done") == bool(meta.ocr_file), "OCR 状态冲突")
    ids = state.rows("SELECT product_id FROM asset_products WHERE platform=? AND source_id=? ORDER BY product_id",
                     meta.key)
    require([r[0] for r in ids] == meta.product_ids, "商品关联不一致")
    directory = state.config.asset_dir(*meta.key)
    require(json.loads((directory / "meta.json").read_text("utf-8")) == meta.to_dict(), "meta.json 不一致")
    audio = directory / meta.audio.file
    require(audio.is_file() and audio.stat().st_size == meta.audio.size_bytes, "音轨缺失或长度不符")
    with audio.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == meta.audio.sha256, "音轨摘要不符")
    decoded = decode(audio)
    require(decoded == meta.audio, "音轨解码结果不一致")
    voice = VoiceInfo.from_json((directory / meta.voice_file).read_text("utf-8"))
    require(voice.duration_sec == meta.duration_sec, "voice.json 时长不一致")
    sub = meta.subtitle
    timeline = directory / "timeline.srt"
    speech = round(math.fsum(b - a for a, b in voice.voice_spans), 6)
    if meta.video_type == "typing" and speech < 1.5:
        require(sub.source == "none" and not timeline.exists(), "短口播打字音不应生成字幕")
    else:
        require(sub.file and sub.source not in ("pending", "none"), "缺少字幕")
        data = timeline.read_bytes()
        text = data.decode("utf-8-sig")
        require(validate_srt(text, meta.duration_sec) and len(parse_srt(text)) == sub.line_count
                and hashlib.sha256(data).hexdigest() == sub.sha256, "字幕内容、时间轴或摘要错误")
    if meta.ocr_file:
        cards = json.loads((directory / meta.ocr_file).read_text("utf-8"))
        require(isinstance(cards, list) and all(OcrCard.from_dict(c).time_sec <= meta.duration_sec
                                               for c in cards), "OCR 卡片非法")


def verify(state, decode=None):
    if decode is None:
        from .download import verify_audio
        decode = verify_audio
    errors = []
    rows = state.assets()
    if not rows:
        errors.append("原料库为空")
    indexed = {(r["platform"], r["source_id"]) for r in rows}
    for path in (state.config.root / "raw").glob("*/*/meta.json"):
        if (path.parent.parent.name, path.parent.name) not in indexed:
            errors.append(f"缺少数据库记录 {path.parent.parent.name}/{path.parent.name}")
    if state.rows("PRAGMA integrity_check")[0][0] != "ok" or state.rows("PRAGMA foreign_key_check"):
        errors.append("SQLite 完整性检查失败")
    for row in rows:
        try:
            _verify_asset(state, row, decode)
        except Exception as exc:
            errors.append(f"{row['platform']}/{row['source_id']} {sanitize_detail(exc)}")
    try:
        lines = (state.config.index_dir / "issues.jsonl").read_text("utf-8").splitlines()
        expected = state.issues()
        require(len(lines) == len(expected), "快照行数不一致")
        for line, db_issue in zip(lines, expected):
            data = json.loads(line)
            require(line == db_issue.to_json() and data == IssueRecord.from_dict(data).to_dict()
                    and all(sanitize_detail(value) == value for value in data.values()
                            if isinstance(value, str)), "包含敏感字段或与 SQLite 不一致")
    except Exception:
        errors.append("issues.jsonl 缺失、不一致或存在敏感信息")
    return errors

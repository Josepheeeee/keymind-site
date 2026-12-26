"""只读环境诊断、快照导出与离线原料校验。"""
from collections import Counter
import hashlib
from importlib import metadata
import json
import math
from pathlib import Path
import shutil
import sys
import warnings

from .catalog import PILOT_IDS, load_catalog
from .config import ALL_PLATFORMS, DEFAULT_PLATFORMS, TYPES
from .derived_report import build_derived_reports
from .matcher import Matcher, normalize
from .schemas import Candidate, IssueRecord, OcrCard, RawMeta, VoiceInfo, archive_fields, require, sanitize_detail
from .state import atomic_json, atomic_write
from .variants import VariantExtractor


def _cuda_info():
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError(f"torch {torch.__version__}，CUDA 不可用")
    return f"{torch.__version__} / CUDA {torch.version.cuda} / {torch.cuda.get_device_name(0)}"


def _chromium_path():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        return Path(playwright.chromium.executable_path)


def _has_cookies(config, platform):
    from .browser import _LOGIN_COOKIES, _belongs_to
    from .download import _cookie_jar

    # 畸形 Netscape 文件的警告和异常可能包含原始行，不能带入诊断输出。
    try:
        with warnings.catch_warnings(action="ignore"):
            jar = _cookie_jar(config.cookie_file(platform))
        return any(c.value and c.name == _LOGIN_COOKIES[platform]
                   and _belongs_to(c.domain, platform) for c in jar)
    except (OSError, ValueError):
        return False


def check_env(config) -> tuple[bool, list[str]]:
    """只读检查本机 GPU 运行条件。Cookie 仅提示是否已导出，不验证在线会话。"""
    from .asr import CUDA_MODELS
    from .download import resolve_ffmpeg
    from .extractor import readiness

    checks = [(sys.version_info >= (3, 11), f"Python {sys.version.split()[0]}（需 3.11+）")]
    # 读发行包元数据，避免导入时检查更新、下载模型或初始化第三方日志。
    for dist in ("torchaudio", "yt-dlp", "playwright", "bilibili-api-python", "httpx",
                 "imageio-ffmpeg", "f2", "funasr", "modelscope", "rapidocr-onnxruntime"):
        name = dist.replace("-", "_") if dist != "bilibili-api-python" else "bilibili_api"
        try:
            checks.append((True, f"{name} {metadata.version(dist)}"))
        except metadata.PackageNotFoundError:
            checks.append((False, f"{name} 未安装（{dist}）"))
    try:
        checks.append((True, f"torch / CUDA {_cuda_info()}"))
    except Exception as exc:
        checks.append((False, f"torch / CUDA {sanitize_detail(exc)}"))
    for name, resolve in (("ffmpeg", resolve_ffmpeg), ("Chromium", _chromium_path)):
        try:
            path = resolve()
            checks.append((bool(shutil.which(str(path))), f"{name} {path}"))
        except Exception as exc:
            checks.append((False, f"{name} {sanitize_detail(exc)}"))
    for name, (_, resources) in CUDA_MODELS.items():
        directory = config.root / "models" / name
        missing = []
        for filename in ("model.pt", "config.yaml", *resources):
            path = directory / filename
            try:
                if path.is_file() and path.stat().st_size:
                    continue
            except OSError:
                pass
            missing.append(filename)
        detail = f" 缺失、为空或不可读的文件有 {', '.join(missing)}" if missing else ""
        checks.append((not missing, f"模型 {directory}{detail}"))
    lines = [("[通过] " if ok else "[失败] ") + text for ok, text in checks]
    for platform in ALL_PLATFORMS:
        role = "主平台" if platform in DEFAULT_PLATFORMS else "可选补漏"
        status = ("已有 Cookie（未联网验证）" if _has_cookies(config, platform)
                  else f"待执行 --login --platforms {platform}")
        lines.append(f"[提示] {role} {platform} {status}")
    try:
        ready, model = readiness()
        status = "已配置密钥（未联网验证）" if ready else "未配置密钥"
        lines.append(f"[提示] DeepSeek API {model} {status}")
    except Exception:
        lines.append("[提示] DeepSeek API 配置不可读")
    return all(ok for ok, _ in checks), lines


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
        metadata_by_key = {}
        for row in rows:
            try:
                meta = RawMeta.from_json(row["meta_json"])
            except (KeyError, TypeError, ValueError):
                # 损坏的条目仍在索引中显示状态，交给 --verify 定位。
                continue
            metadata_by_key[meta.key] = {"title": meta.title, "switch_hints": meta.switch_hints,
                                         "color_hints": meta.color_hints}
        for link in state.rows("""SELECT product_id,platform,source_id,video_type,asr_status,
            ocr_status,collected_pass FROM asset_products JOIN raw_assets USING(platform,source_id)
            ORDER BY product_id,platform,source_id"""):
            entry = dict(link)
            pid = entry.pop("product_id")
            entry.update(metadata_by_key.get((entry["platform"], entry["source_id"]), {}))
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


def _verify_asset(state, row, decode, matcher, products, variants, seen):
    from .asr import bgm_covers_speech, parse_srt, validate_srt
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
    disk = json.loads((directory / "meta.json").read_text("utf-8"))
    if meta.schema_version == "v3.1":
        disk = RawMeta.from_dict(disk).to_dict()
    require(disk == meta.to_dict(), "meta.json 不一致")
    require(archive_fields(meta.to_dict()) == meta.to_dict(), "元数据包含未脱敏信息")
    if meta.schema_version == "v3.2":
        require(variants.extract(meta) == (meta.switch_hints, meta.color_hints), "变体线索与归档文本不符")
    # 独立从归档证据重新判定，不把旧的分桶、合集标志当作输入证据。
    card = Candidate(meta.platform, meta.source_id, meta.url, meta.title, duration_sec=meta.duration_sec,
                     description=meta.description, tags=meta.tags, chapters=meta.chapters)
    for pid in meta.product_ids:
        title_key = pid, normalize(meta.title)
        require(title_key not in seen, f"{pid} 同款标题重复")
        seen.add(title_key)
        match = matcher.match(products[pid], card)
        require(match is not None, f"{pid} 型号证据或时长不符合要求")
        require((match.video_type, match.is_compilation) == (meta.video_type, meta.is_compilation),
                f"{pid} 分桶或合集标志与证据不一致")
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
    if meta.video_type == "typing" and (speech < 1.5 or sub.source == "none"):
        require(speech < 1.5 or bgm_covers_speech(voice.voice_spans, voice.bgm_spans), "打字音存在未转写的口播")
        require(sub.source == "none" and not timeline.exists(), "无字幕打字音不应保留字幕")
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
    products = {p.product_id: p for p in load_catalog()}
    matcher = Matcher(products.values(), state.config)
    variants = VariantExtractor(products.values())
    seen = set()
    if not rows:
        errors.append("原料库为空")
    indexed = {(r["platform"], r["source_id"]) for r in rows}
    for path in (state.config.root / "raw").glob("*/*"):
        if path.is_dir() and (path.parent.name, path.name) not in indexed:
            errors.append(f"缺少数据库记录 {path.parent.name}/{path.name}")
    if state.rows("PRAGMA integrity_check")[0][0] != "ok" or state.rows("PRAGMA foreign_key_check"):
        errors.append("SQLite 完整性检查失败")
    for row in rows:
        try:
            _verify_asset(state, row, decode, matcher, products, variants, seen)
        except Exception as exc:
            errors.append(f"{row['platform']}/{row['source_id']} {sanitize_detail(exc)}")
    try:
        lines = (state.config.index_dir / "issues.jsonl").read_text("utf-8").splitlines()
        expected = state.issues()
        require(len(lines) == len(expected), "快照行数不一致")
        for line, db_issue in zip(lines, expected):
            data = json.loads(line)
            require(line == db_issue.to_json() and data == IssueRecord.from_dict(data).to_dict()
                    and all(sanitize_detail(data[k]) == data[k] for k in ("query", "detail")),
                    "包含敏感字段或与 SQLite 不一致")
    except Exception:
        errors.append("issues.jsonl 缺失、不一致或存在敏感信息")
    return errors

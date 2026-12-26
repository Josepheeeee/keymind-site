"""按商品整理衍生证据。费用、成功率和切片总数按唯一视频统计。"""
from collections import Counter
import html
import json
import math
import re

from .catalog import PILOT_IDS
from .matcher import normalize
from .schemas import aliases
from .state import atomic_json, atomic_write

_QUARANTINE = {
    "multi_switch_ambiguous": "多轴对比（待分段定轴）",
    "unattributed": "未标明轴体（待复听）",
}
_UNKNOWN_BOARD = "未标明搭载整机"


def _read(root, path, errors):
    try:
        data = json.loads(path.read_text("utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    errors.append(path.relative_to(root).as_posix())
    return {}


def _add_evidence(product, source, specs, owners):
    """新关联的合集不能把旧提取结果分给其他商品。"""
    pid = product["product_id"]
    ids = specs.get("product_ids", owners)
    default = ids[0] if len(ids) == 1 else None
    for section in ("shared_specs", "variant_specs", "classified_segments", "pros", "cons"):
        group = product[section]
        for item in specs.get(section, []):
            if item.get("product_id", default) != pid:
                continue
            evidence = {**item, **source}
            if section == "shared_specs":
                group.setdefault(item["field"], []).append(evidence)
            elif section == "variant_specs":
                key = item["switch_name"], item["color_name"]
                group.setdefault(key, []).append(evidence)
            elif section == "classified_segments":
                group[item["category"]].append(evidence)
            else:
                group.append(evidence)


def _add_clips(owners, audio, directory, source, compilation, totals):
    """共享视频逐商品核对目标轴，范围内同一片段只统计一次。旧切片缺少证据时不猜轴。"""
    targets = {p["product_id"]: {normalize(name) for name in aliases(p["model"])}
               for p in owners if p["category"] == "轴体"}
    for item in audio.get("clips", []):
        clip = dict(attributed_switch=None, attribution_status="unattributed",
                    attribution_source="none", host_board_hint=None)
        clip.update(item, **source, path=(directory / item["file"]).as_posix(),
                    needs_attribution=compilation, version_verified=False,
                    switch_hints=audio.get("switch_hints", []), color_hints=audio.get("color_hints", []))
        switch = clip["attributed_switch"]
        status = clip["attribution_status"]
        attributed = bool(switch) and status in ("anchored", "single_switch")
        if not attributed and status != "other_switch":
            if status not in _QUARANTINE:
                status = "unattributed"
            clip.update(attributed_switch=None, attribution_status=status, attribution_source="none")
        included = False
        for product in owners:
            target = targets.get(product["product_id"])
            other = (status == "other_switch"
                     or (attributed and target is not None and normalize(switch) not in target))
            product["clips"].append(dict(clip, attribution_status="other_switch" if other else status))
            if not other:
                included = True
        if not included:
            totals["other_switch"] += 1
        elif attributed:
            totals["attributed"] += 1
            totals["source", clip["attribution_source"]] += 1
        else:
            totals[status] += 1


def _group_clips(product):
    """输入已按分数降序、路径升序排列。保留各组首次出现顺序，待复核组固定放在末尾。"""
    by_board = product["category"] == "轴体"
    groups = {}
    pending = {status: [] for status in _QUARANTINE}
    other = 0
    for clip in product["clips"]:
        status = clip["attribution_status"]
        if status == "other_switch":
            other += 1
        elif status in pending:
            pending[status].append(clip)
        else:
            label = (clip["host_board_hint"] or _UNKNOWN_BOARD) if by_board else clip["attributed_switch"]
            groups.setdefault(label, []).append(clip)

    def group(kind, label, items):
        return dict(variant_type=kind, variant_label=label,
                    attribution_status=kind if kind in _QUARANTINE else "attributed",
                    clip_count=len(items), best_clip=items[0]["path"], clips=items)

    kind = "host_board" if by_board else "switch"
    variants = [group(kind, label, items) for label, items in groups.items()]
    variants.extend(group(status, _QUARANTINE[status], items) for status, items in pending.items() if items)
    product["clips_by_variant"] = variants
    product["other_switch_count"] = other
    return {
        "attributed_switch_count": int(bool(groups)) if by_board else len(groups),
        "host_board_count": len(groups.keys() - {_UNKNOWN_BOARD}) if by_board else 0,
        "pending_clip_count": sum(map(len, pending.values())) + len(groups.get(_UNKNOWN_BOARD, [])),
        "other_switch_count": other,
    }


def _plain(value):
    # 模型产出的字段与原文只能作为文本，不能在审阅页注入链接或标签。
    text = html.escape(" ".join(str(value).split()))
    return re.sub(r"([\\*`_\[\]|])", r"\\\1", text)


def _preview(items, limit):
    values = list(dict.fromkeys(items))
    return "、".join(_plain(item) for item in values[:limit]) or "暂无"


def _value(item):
    value = f"{item['value']}{item.get('unit') or ''}"
    condition = item.get("condition")
    return f"{value}（{condition}）" if condition else value


def _details(product):
    shared = []
    for field, items in product["shared_specs"].items():
        values = list(dict.fromkeys(_value(item) for item in items))
        shared.append((len(values), f"{field} {' / '.join(values[:3])}"))
    # 有多个取值的字段优先展示，保留各自的单位、条件及完整 JSON 证据。
    shared.sort(key=lambda pair: -pair[0])
    variants = []
    for group in product["variant_specs"]:
        version = " / ".join(filter(None, (group["switch_name"], group["color_name"])))
        item = group["specs"][0]
        detail = "，".join(dict.fromkeys(filter(None, (
            f"{item['field']} {_value(item)}", item.get("sound_impression"), item.get("price_clue")))))
        variants.append(f"{version or '版本未明'} · {detail}")
    return [f"- 共用参数　{_preview((v for _, v in shared), 4)}",
            f"- 版本线索　{_preview(variants, 3)}",
            f"- 优点　{_preview((v['point'] for v in product['pros']), 2)}",
            f"- 不足　{_preview((v['point'] for v in product['cons']), 2)}"]


def _listening(product):
    heading = "分搭载整机试听" if product["category"] == "轴体" else "分轴体试听"
    lines = ["", f"### {heading}", ""]
    for group in product["clips_by_variant"]:
        best = group["clips"][0]
        label = _plain(group["variant_label"])
        sound = f"[{best['source_id']}/{best['file']}](../{group['best_clip']})"
        rate = f"{best['sample_rate'] / 1000:g} kHz"
        source = best["attribution_source"]
        note = "（合集待核对）" if best["needs_attribution"] else ""
        lines.append(f"- **{label}**　{group['clip_count']} 段 · {sound} · {rate} · 归属依据 `{source}`{note}")
    if not product["clips_by_variant"]:
        lines.append("暂无试听片段。")
    if product["other_switch_count"]:
        lines.append(f"- 另排除其他轴体 {product['other_switch_count']} 段。")
    return lines


def _inspection(summary, products):
    status = summary["specs_by_status"]
    rates = "、".join(f"{int(rate) / 1000:g} kHz 共 {count} 段"
                     for rate, count in sorted(summary["sample_rates"].items()))
    models = "、".join(_plain(name) for name in summary["models"])
    lines = [
        "# KeyMind · 打字音与字幕证据复核", "",
        f"本次范围共 {summary['total_products']} 款，其中 {summary['covered_products']} 款有原料。"
        f"按来源去重后共 {summary['total_assets']} 条视频。", "",
        f"- 打字音共 **{summary['total_clips']} 段**，来自 {summary['videos_with_clips']} 条视频。"
        f"无合适切片 {summary['no_clip']} 条，失败 {summary['audio_failed']} 条，待处理 {summary['audio_pending']} 条。"
        + (f"{rates}。" if rates else ""),
        f"- 已定轴体 {summary['attributed_clips']} 段，其中 OCR 定位 {summary['ocr_anchored_clips']} 段、"
        f"规格回填 {summary['specs_backfilled_clips']} 段。多轴待分段 {summary['multi_switch_ambiguous_clips']} 段，"
        f"未标明轴体 {summary['unattributed_clips']} 段，排除其他轴体 {summary['other_switch_clips']} 段。",
        f"- 字幕提取完成 {summary['specs_extracted']} 条，跳过 {summary['specs_skipped']} 条"
        f"（打字音 {status.get('skipped_typing', 0)} 条，字幕不足 {status.get('skipped_short_subtitle', 0)} 条），"
        f"失败 {summary['specs_failed']} 条，待处理 {summary['specs_pending']} 条。",
        f"- 已剔除引文缺失、取值缺乏依据或版本范围不符的条目 {summary['ungrounded_dropped']} 项，"
        f"另剔除结构或取值不合规的条目 {summary['invalid_dropped']} 项。",
        f"- {models or '模型'} 累计输入 {summary['prompt_tokens']:,}、输出 {summary['completion_tokens']:,}，"
        f"共 **{summary['total_tokens']:,} tokens**，估算费用 **¥{summary['cost_cny']:.8f}**。"
        "含重试与强制重跑的已记录用量，实际扣费以服务商账单为准。",
    ]
    if "projected_976_cny" in summary:
        latest = summary["latest_extractions"]
        estimate = summary["projected_976_cny"]
        lines.append(
            f"- 仅计当前保留的 {summary['specs_extracted']} 份提取结果，输入 {latest['prompt_tokens']:,}、"
            f"输出 {latest['completion_tokens']:,}，估算 **¥{latest['cost_cny']:.8f}**。"
            f"按试点每款平均成本乘以 976，估算 **¥{estimate:.2f}**。"
            "含零命中款，未计调试和重试。实际素材量、字幕长度、缓存与计价时段均会影响费用。")
    lines.extend([
        "", "点击编号查看全部来源、引文和时间。下方按轴体或搭载整机列出每组最高分片段及其归属依据。"
        "总切片数含排除的其他轴体。待定/未标明包含多轴未定位、未标明轴体或搭载整机的片段。"
        "同字段多值并列，需核对版本和条件。字幕可能误识别，原文命中也需复听。"
        "合集、配色、轴体及主观听感均待人工确认。", "",
        "| 商品 | 原料 | 已提取 | 分版本声音覆盖 | 总切片数 | 待定/未标明切片数 |",
        "| --- | ---: | ---: | --- | ---: | ---: |",
    ])
    details = []
    for pid, product in products.items():
        counts = summary["products"][pid]
        name = _plain(f"{product['brand']} {product['model']}")
        link = f"[{pid}](../products/{pid}.json)"
        coverage = (f"搭载整机数 {counts['host_board_count']}" if product["category"] == "轴体"
                    else f"已定轴体数 {counts['attributed_switch_count']}")
        lines.append(f"| {link} {name} | {counts['assets']} | {counts['specs_extracted']} | "
                     f"{coverage} | {counts['clip_count']} | {counts['pending_clip_count']} |")
        details.extend(["", f"## {link}　{name}", ""])
        if counts["assets"]:
            details.extend(_details(product))
        else:
            details.append("暂无原料。")
        details.extend(_listening(product))
    if summary["artifact_errors"]:
        lines.extend(["", "以下产物缺失或不可读，统计和摘录可能不完整。", ""])
        lines.extend(f"- `{path}`" for path in summary["artifact_errors"])
    return "\n".join(lines + details) + "\n"


def build_derived_reports(state, catalog):
    """按当前任务的商品编号建立快照，保留零命中商品和同字段的多来源证据。"""
    from .extractor import CATEGORIES

    config = state.config
    root = config.derived_dir
    for folder in ("products", "index"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    selected = catalog.values() if isinstance(catalog, dict) else catalog
    products = {p.product_id: {
        "schema_version": "v3.2", **p.to_dict(), "sources": [], "clips": [],
        "shared_specs": {}, "variant_specs": {}, "classified_segments": {c: [] for c in CATEGORIES},
        "pros": [], "cons": [],
    } for p in selected}
    rows = [row for row in state.derived_rows() if products.keys() & row["product_ids"]]
    errors = []
    rates = Counter()
    attribution = Counter()
    latest = Counter()
    dropped = invalid = 0
    for row in rows:
        key = row["platform"], row["source_id"]
        source = dict(platform=key[0], source_id=key[1])
        compilation = bool(row.get("is_compilation")) or len(row["product_ids"]) > 1
        audio_dir = config.clips_dir(*key)
        audio = specs = {}
        if row["audio_status"] == "done":
            audio = _read(root, audio_dir / "clips.json", errors)
            rates.update(str(c["sample_rate"]) for c in audio.get("clips", []))
        if row["specs_status"] == "done":
            specs = _read(root, config.specs_dir(*key) / "extracted.json", errors)
            for name in ("prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens", "cost_cny"):
                latest[name] += specs.get(name, 0)
            dropped += specs.get("ungrounded_dropped", 0)
            invalid += specs.get("invalid_dropped", 0)
        owners = [products[pid] for pid in products.keys() & row["product_ids"]]
        _add_clips(owners, audio, audio_dir.relative_to(root), source, compilation, attribution)
        for product in owners:
            product["sources"].append(dict(source, product_ids=row["product_ids"],
                                           audio_status=row["audio_status"], specs_status=row["specs_status"]))
            _add_evidence(product, source, specs, row["product_ids"])

    counts = {}
    for pid, product in products.items():
        product["variant_specs"] = [
            {"switch_name": switch, "color_name": color, "specs": items}
            for (switch, color), items in product["variant_specs"].items()]
        clips = product["clips"]
        clips.sort(key=lambda c: (-c["score"], c["path"]))
        for rank, clip in enumerate(clips, start=1):
            clip["product_rank"] = rank
        counts[pid] = {
            "assets": len(product["sources"]), "clip_count": len(clips),
            **_group_clips(product),
            "specs_extracted": sum(s["specs_status"] == "done" for s in product["sources"]),
        }
        atomic_json(root / "products" / f"{pid}.json", product)

    audio = Counter(r["audio_status"] or "pending" for r in rows)
    specs = Counter(r["specs_status"] or "pending" for r in rows)
    prompt = sum(r["prompt_tokens"] or 0 for r in rows)
    completion = sum(r["completion_tokens"] or 0 for r in rows)
    summary = {
        "schema_version": "v3.2", "total_products": len(products), "total_assets": len(rows),
        "covered_products": sum(bool(v["assets"]) for v in counts.values()),
        "total_clips": rates.total(), "sample_rates": dict(rates),
        "attributed_clips": attribution["attributed"], "ocr_anchored_clips": attribution["source", "ocr"],
        "specs_backfilled_clips": attribution["source", "specs_backfill"],
        "multi_switch_ambiguous_clips": attribution["multi_switch_ambiguous"],
        "unattributed_clips": attribution["unattributed"], "other_switch_clips": attribution["other_switch"],
        "videos_with_clips": audio["done"], "no_clip": audio["no_clip"],
        "audio_failed": audio["failed"], "audio_pending": audio["pending"],
        "specs_extracted": specs["done"], "specs_failed": specs["failed"],
        "specs_skipped": specs["skipped_typing"] + specs["skipped_short_subtitle"],
        "specs_pending": specs["pending"] + specs["deferred"], "specs_by_status": dict(specs),
        "models": sorted({r["model_name"] for r in rows if r["model_name"]}),
        "prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion,
        "cost_cny": round(math.fsum(r["cost_cny"] or 0 for r in rows), 8), "cost_is_estimate": True,
        "ungrounded_dropped": dropped, "invalid_dropped": invalid, "artifact_errors": errors,
        "products": counts,
    }
    if latest:
        latest["cost_cny"] = round(latest["cost_cny"], 8)
        summary["latest_extractions"] = dict(latest)
        if (set(products) == set(PILOT_IDS) and not errors
                and not summary["specs_pending"] and not summary["specs_failed"]):
            summary["projected_976_cny"] = round(latest["cost_cny"] * 976 / len(PILOT_IDS), 8)
    atomic_json(root / "index" / "derived_summary.json", summary)
    atomic_write(root / "index" / "pilot_inspection.md", _inspection(summary, products))
    return summary

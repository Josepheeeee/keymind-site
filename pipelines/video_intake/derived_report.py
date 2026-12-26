"""按商品整理衍生证据。费用、成功率和切片总数按唯一视频统计。"""
from collections import Counter
import html
import json
import math
import re

from .catalog import PILOT_IDS
from .state import atomic_json, atomic_write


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
        "", "点击编号查看全部来源、引文和时间，点击文件名试听最高分片段。"
        "同字段多值并列，需核对版本和条件。字幕可能误识别，原文命中也需复听。"
        "合集、配色、轴体及主观听感均待人工确认。", "",
        "| 商品 | 原料 | 已提取 | 切片 | 最佳试听 | 采样率 |",
        "| --- | ---: | ---: | ---: | --- | ---: |",
    ])
    details = []
    for pid, product in products.items():
        counts = summary["products"][pid]
        name = _plain(f"{product['brand']} {product['model']}")
        link = f"[{pid}](../products/{pid}.json)"
        sound = rate = "—"
        if product["clips"]:
            best = product["clips"][0]
            sound = f"[{best['source_id']}/{best['file']}](../{best['path']})"
            if best["needs_attribution"]:
                sound += "（合集待定位）"
            rate = f"{best['sample_rate'] / 1000:g} kHz"
        lines.append(f"| {link} {name} | {counts['assets']} | {counts['specs_extracted']} | "
                     f"{counts['clip_count']} | {sound} | {rate} |")
        details.extend(["", f"## {link}　{name}", ""])
        if counts["assets"]:
            details.extend(_details(product))
        else:
            details.append("暂无原料。")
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
        for pid in products.keys() & row["product_ids"]:
            product = products[pid]
            product["sources"].append(dict(source, product_ids=row["product_ids"],
                                           audio_status=row["audio_status"], specs_status=row["specs_status"]))
            for clip in audio.get("clips", []):
                path = (audio_dir / clip["file"]).relative_to(root).as_posix()
                product["clips"].append(dict(clip, **source, path=path,
                                             needs_attribution=compilation, version_verified=False,
                                             switch_hints=audio.get("switch_hints", []),
                                             color_hints=audio.get("color_hints", [])))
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
            "best_clip": clips[0]["path"] if clips else None,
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

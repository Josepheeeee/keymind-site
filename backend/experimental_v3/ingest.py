"""从只读的 v3.2 products 目录构建独立的实验快照。"""

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .intake_sanitize import sanitize_intake
from .normalize import Normalizer, compact, layout_numpad, raw_attribute, silent_switch
from .schema import KEYBOARD_SCHEMA, create_schema, register_schema
from .store import save_model, save_version
from .variants import Variant, bind_clips, match_variant, prefix_attribute, split_field, split_variants


def _has_content(data):
    return (any(data.get(k) for k in ("variant_specs", "clips", "clips_by_variant", "pros", "cons"))
            or any(data.get("shared_specs", {}).values())
            or any(data.get("classified_segments", {}).values()))


def _origin(item, inherited):
    seconds = [str(item[k]) for k in ("start_sec", "end_sec") if item.get(k) is not None]
    return dict(inherited_from_model=int(inherited), source_bvid=item.get("source_id"),
                source_ts="-".join(seconds) or None)


_NON_PRODUCT_PRICE = re.compile(r"单颗|每颗|一颗|第二颗|[元/每]颗|一包|改装|赠品|加价|差价|升级价|补差|拆机")


def _attributes(normalizer, spec, inherited):
    raw_key = spec["field"]
    key = raw_key if inherited else split_field(raw_key)[1]
    clue = spec.get("price_clue", "")
    source = dict(_origin(spec, inherited), source_quote=spec.get("quote"))
    unit = spec.get("unit", "")
    accessory = _NON_PRODUCT_PRICE.search(" ".join(
        [raw_key, spec.get("condition", ""), spec.get("quote", ""), clue]))
    is_price = normalizer.aliases.get(compact(key)) == "price_fen"
    if accessory and is_price:
        row = raw_attribute(raw_key, spec["value"], unit)
    else:
        row = normalizer.attribute(raw_key, spec["value"], unit, lookup_key=key, price_clue=clue)
    yield dict(row, **source)
    # 附带的口述价格可能是赠品、差价或单颗轴体价，不从整句中任取数字。
    if clue and row["canonical_key"] != "price_fen":
        hint = (raw_attribute if accessory or is_price else normalizer.attribute)("price_clue", clue)
        yield dict(hint, **source)


def _variant_attributes(normalizer, card):
    for raw in card.raw_keys:
        # 每个视频保留一份变体表头证据，不用其他版本的句子填充来源。
        origins = {}
        for spec in card.specs:
            if all(spec.get(k, "") == raw.get(k, "") for k in ("switch_name", "color_name")):
                origins.setdefault(spec.get("source_id"), spec)
        for key in ("switch_name", "color_name"):
            if raw.get(key):
                for item in origins.values() or [{}]:
                    yield dict(normalizer.attribute(key, raw[key]), **_origin(item, False),
                               source_quote=item.get("quote"))
    for spec in card.specs:
        if evidence := prefix_attribute(spec["field"]):
            key, value = evidence
            attr = normalizer.attribute("field_prefix", value, lookup_key=key)
            yield dict(attr, **_origin(spec, False), source_quote=spec.get("quote"))
        yield from _attributes(normalizer, spec, False)


def _version_flags(normalizer, attributes):
    """在版本展开后派生标记，保留每条证据的原文、来源及继承层级。"""
    def flag(row, key, value, raw_key=None):
        return dict(row, attr_tier="core_normalized", canonical_key=key,
                    raw_key=raw_key or row["raw_key"], value_norm_str=value,
                    value_norm_num=None, value_norm_num_max=None, unit=None)

    def effective(rows):
        return [r for r in rows if not r["inherited_from_model"]] or rows

    keys = {r["canonical_key"] for r in attributes}
    if "has_numpad" not in keys:
        layouts = [r for r in attributes if r["canonical_key"] == "layout_pct"]
        for row in effective(layouts):
            value = layout_numpad(row["value_norm_num"], row["value_norm_num_max"])
            if value is not None:
                yield flag(row, "has_numpad", value, "layout_pct_derived")

    if "quiet_flag" not in keys:
        # 「静音轴」未必属于某种已知轴体枚举。也要检查原字段，避免遗漏长尾类型。
        switches = []
        for row in attributes:
            key = row["canonical_key"]
            if key is None:
                key = normalizer.aliases.get(compact(split_field(row["raw_key"])[1]))
            if key in ("switch_name", "switch_type"):
                switches.append(row)
        for row in effective(switches):
            if silent_switch(row["value_raw"]):
                yield flag(row, "quiet_flag", "true")


def _filter_segments(data):
    """按源段计数，先于版本展开。部分竞品段自身的 is_competitor 为假。"""
    allowed = []
    blocked = set()
    counts = Counter(dropped_competitor_or_noise=0, dropped_other_competitor=0)
    for group, items in data.get("classified_segments", {}).items():
        for item in items:
            category = item.get("category", group)
            if "competitor_or_noise" in (group, category):
                counts["dropped_competitor_or_noise"] += 1
            elif item.get("is_competitor"):
                counts["dropped_other_competitor"] += 1
            else:
                allowed.append((category, item))
                continue
            blocked.update(item[k].strip() for k in ("summary", "quote", "text") if item.get(k))
    return allowed, blocked, counts


def _targets(cards, item, text, facet, bindings, phrases):
    """将重复引文、复述的听感及明确点名的轴体限制到对应版本。"""
    quote = item.get("quote") or ""
    bound = bindings.get((item.get("source_id"), quote.strip()))
    if not bound:
        # 最长的完整复述比短词（例如轴名里的「静音」）更具体。
        phrase = max((p for p in phrases if p in text or p in quote), key=len, default=None)
        bound = phrases.get(phrase)
    name = item.get("switch_name")
    if bound and not name:
        return [card for card in cards if card.version_id in bound]
    if not name:
        content = compact(text + quote)
        names = {c.switch for c in cards if c.switch and compact(c.switch) in content}
        for c in cards:
            for raw in c.raw_keys:
                alias = compact(raw.get("switch_name", ""))
                if len(alias) >= 2 and alias in content:
                    names.add(c.switch)
        if len(names) > 1:
            return []
        name = next(iter(names), None)
    if name:
        card = match_variant(cards, name, item.get("source_id"), item.get("color_name"))
        return [card] if card and (not bound or card.version_id in bound) else []
    if facet == "sound_impression" and len(cards) > 1:
        return []
    return cards


def _narratives(data: dict, cards: list[Variant], segments, blocked):
    by_card = defaultdict(list)
    bindings = defaultdict(set)
    phrases = defaultdict(set)

    def add(card, facet, text, item, inherited):
        quote = item.get("quote") or ""
        if not text or text.strip() in blocked or quote.strip() in blocked:
            return
        by_card[card.version_id].append(dict(facet=facet, text=text.strip(), quote=quote or None,
                                              **_origin(item, inherited)))

    for card in cards:
        for spec in card.specs:
            for key in ("sound_impression", "feel_impression"):
                if spec.get(key):
                    add(card, key, spec[key], spec, False)
                    phrases[spec[key].strip()].add(card.version_id)
                    if spec.get("quote"):
                        bindings[spec.get("source_id"), spec["quote"].strip()].add(card.version_id)

    entries = [(facet, item) for facet in ("pros", "cons") for item in data.get(facet, [])]
    entries.extend(segments)
    for category, item in entries:
        text = item.get("point") or item.get("summary") or item.get("text")
        if not text:
            continue
        facet = category if category in ("pros", "cons", "usage_scene", "sound_impression",
                                         "feel_impression") else "build_detail"
        targets = _targets(cards, item, text, facet, bindings, phrases)
        for card in targets:
            add(card, facet, text, item, targets is cards)
    return by_card


def _sanitize_rows(rows, group, stats):
    # 只送检待写入的外部文本，保持版本绑定、证据编号及归一化结果不变。
    inputs = []
    for row in rows:
        if group == "narratives":
            keys = ("text", "quote")
        elif row["attr_tier"] == "long_tail_raw":
            keys = ("raw_key", "value_raw", "unit", "source_quote")
        else:
            keys = ("source_quote",)
        inputs.append({k: row[k] for k in keys if k in row})
    cleaned, findings = sanitize_intake({group: inputs})
    if stats is not None:
        stats["sanitizedFields"] += len({issue["field"] for issue in findings})
        stats["findingCount"] += len(findings)
        stats["categories"].update(issue["kind"] for issue in findings)
    return [row | fields for row, fields in zip(rows, cleaned[group], strict=True)]


def ingest_product(db: sqlite3.Connection, data: dict, normalizer: Normalizer, updated_at: str,
                   *, sanitized=None) -> Counter:
    """v3.2 键盘适配器。其他品类可直接复用 schema 和 store。"""
    if data.get("category") != "键盘" or not _has_content(data):
        return Counter()
    if data.get("schema_version") != "v3.2" or normalizer.category != "keyboard":
        raise ValueError("仅支持 v3.2 键盘采集记录")
    model = dict(model_id=data["product_id"], category=normalizer.category, brand=data["brand"],
                 model_name=data["model"], aliases=data.get("aliases", []), data_tier="experimental_v3",
                 source_video_count=len(data.get("sources", [])), updated_at=updated_at)
    save_model(db, model)
    segments, blocked, counts = _filter_segments(data)
    cards = split_variants(data, normalizer)
    bind_clips(cards, data.get("clips_by_variant", []))
    narratives = _narratives(data, cards, segments, blocked)
    shared = [attr for field, group in data.get("shared_specs", {}).items() for spec in group
              for attr in _attributes(normalizer, {"field": field, **spec}, True)]
    for card in cards:
        # 单模无法推断一定有线，也不能沿用共享的三模声明。
        single_mode = any(raw["field_prefix"] == "单模" for raw in card.raw_keys)
        attributes = [*shared, *_variant_attributes(normalizer, card)]
        flags = list(_version_flags(normalizer, attributes))
        save_version(db, model, normalizer.fields, version_id=card.version_id,
                     label=card.label, switch_name_norm=card.switch or None,
                     exclude_shared=frozenset({"connectivity"}) if single_mode else frozenset(),
                     raw_keys=card.raw_keys, clips=card.clips,
                     attributes=_sanitize_rows(attributes, "longTailSpecs", sanitized) + flags,
                     narratives=_sanitize_rows(narratives[card.version_id], "narratives", sanitized))
    return counts


def _report(db, counts):
    report = dict(counts)
    for key, table in (("models", "product_models"), ("versions", "product_versions"),
                       ("narratives", "version_narratives")):
        report[key] = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    report["attributes"] = dict(core_normalized=0, long_tail_raw=0)
    report["attributes"].update(db.execute(
        "SELECT attr_tier,count(*) FROM version_attributes GROUP BY attr_tier"))
    report["coverage"] = {}
    for key in ("price_fen", "front_height_mm", "weight_g", "quiet_flag", "has_numpad", "layout_pct",
                "keycap_material", "hotswap", "mount_structure", "connectivity"):
        models, versions = db.execute("""
            SELECT count(DISTINCT model_id),count(DISTINCT version_id)
            FROM version_attributes JOIN product_versions USING(version_id)
            WHERE canonical_key=? AND attr_tier='core_normalized'""", (key,)).fetchone()
        report["coverage"][key] = dict(models=models, versions=versions)
    report["samples"] = {}
    for model in ("KM0001", "KM0028"):
        rows = db.execute("""SELECT version_id,variant_label,raw_variant_keys_json,audio_clips_json
                             FROM product_versions WHERE model_id=? ORDER BY version_id""", (model,))
        report["samples"][model] = [dict(version_id=key, label=label, blocks=len(json.loads(raw)),
                                         clips=len(json.loads(clips))) for key, label, raw, clips in rows]
    return report


def build_catalog(source: Path | str, output: Path | str) -> dict:
    source, output = Path(source).resolve(), Path(output).resolve()
    repo = Path(__file__).resolve().parents[2]
    protected = (source, Path(r"E:\keymind_intake_v3").resolve(), repo / "public", repo / "frontend")
    if (output.name.casefold() == "sample.db" or output.suffix.lower() not in (".db", ".sqlite", ".sqlite3")
            or any(output.is_relative_to(p) for p in protected)):
        raise ValueError(f"拒绝写入受保护的路径或非数据库文件 {output}")
    files = sorted(source.glob("*.json"))
    if not files:
        raise ValueError(f"没有输入 JSON 文件 {source}")
    output.parent.mkdir(parents=True, exist_ok=True)
    updated_at = datetime.now(timezone.utc).isoformat()
    counts = Counter(dropped_competitor_or_noise=0, dropped_other_competitor=0)
    # Windows 重命名会保留文件 ACL，直接在目标目录创建以继承其访问权限。
    snapshot = output.parent / f".{output.name}.{uuid4().hex}.tmp"
    snapshot.touch(exist_ok=False)
    try:
        with closing(sqlite3.connect(snapshot)) as db, db:
            create_schema(db)
            register_schema(db, "keyboard", KEYBOARD_SCHEMA)
            normalizer = Normalizer(db, "keyboard")
            sanitized = dict(sanitizedFields=0, findingCount=0, categories=Counter())
            for path in files:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                counts.update(ingest_product(db, data, normalizer, updated_at, sanitized=sanitized))
            report = _report(db, counts)
            report["sanitized"] = sanitized
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("实验台账外键检查失败")
        snapshot.replace(output)
    finally:
        snapshot.unlink(missing_ok=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build_catalog(args.source, args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

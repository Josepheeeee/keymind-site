"""版本级汇总与持久化。保留所有证据行，只对摘要应用继承优先级。"""

import hashlib
import sqlite3
from collections import defaultdict

from .schema import Field, encode


def _price(evidence: list[dict]):
    if not evidence:
        return None, None, "unknown"
    low = min(row["value_norm_num"] for row in evidence)
    bounds = [row["value_norm_num_max"] for row in evidence]
    return low, None if None in bounds else max(bounds), "video_estimate"


def _display(row: dict) -> str:
    if row["value_norm_str"] is not None:
        return row["value_norm_str"]
    low, high = row["value_norm_num"], row["value_norm_num_max"]
    value = str(low).removesuffix(".0")
    if high is None:
        value += "+"
    elif low != high:
        value += "~" + str(high).removesuffix(".0")
    return value + (row["unit"] or "")


def _search_doc(model, label, fields, core, attributes, narratives):
    header = [model["category"], model["brand"], model["model_name"], *model["aliases"], label]
    structured = [" ".join(header)]
    for key, rows in sorted(core.items()):
        values = sorted({_display(row) for row in rows})
        structured.append(f"{fields[key].label_zh} ({key}): {' / '.join(values)}")
    tail = [f'{r["raw_key"]}: {r["value_raw"]}{r["unit"] or ""}'
            for r in attributes if r["attr_tier"] == "long_tail_raw"]
    facets = defaultdict(list)
    for row in narratives:
        facets[row["facet"]].append(row["text"])
    for facet, texts in sorted(facets.items()):
        tail.append(f"[{facet}]\n" + "\n".join(dict.fromkeys(texts)))
    structured_text = "\n".join(structured)
    tail_text = "\n".join(dict.fromkeys(tail))
    full = structured_text + "\n" + tail_text
    return structured_text, tail_text, full, hashlib.sha256(full.encode("utf-8")).hexdigest()


def save_model(db: sqlite3.Connection, model: dict):
    db.execute("""INSERT INTO product_models VALUES
        (:model_id,:category,:brand,:model_name,:aliases_json,:data_tier,:source_video_count,:updated_at)""",
               dict(model, aliases_json=encode(model["aliases"])))


def save_version(db: sqlite3.Connection, model: dict, fields: dict[str, Field], *,
                 version_id: str, label: str, attributes: list[dict], narratives: list[dict],
                 raw_keys: list, clips: list, switch_name_norm: str | None = None,
                 exclude_shared: frozenset[str] = frozenset()):
    specific = {a["canonical_key"] for a in attributes if not a["inherited_from_model"]}
    specific.update(exclude_shared)
    core = defaultdict(list)
    for row in attributes:
        key = row["canonical_key"]
        if key and (key not in specific or not row["inherited_from_model"]):
            core[key].append(row)
    unknown = sorted(fields.keys() - core.keys())
    db.execute("INSERT INTO product_versions VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
        version_id, model["model_id"], model["category"], label, switch_name_norm,
        *_price(core.get("price_fen", [])), encode(unknown), encode(clips), encode(raw_keys)))
    db.executemany("""INSERT INTO version_attributes
        (version_id,attr_tier,canonical_key,raw_key,value_raw,value_norm_num,value_norm_num_max,
         value_norm_str,unit,inherited_from_model,asr_corrected,source_bvid,source_ts,source_quote)
        VALUES (:version_id,:attr_tier,:canonical_key,:raw_key,:value_raw,:value_norm_num,:value_norm_num_max,
                :value_norm_str,:unit,:inherited_from_model,:asr_corrected,:source_bvid,:source_ts,:source_quote)""",
        (dict(a, version_id=version_id) for a in attributes))
    db.executemany("""INSERT INTO version_narratives
        (version_id,facet,text,quote,inherited_from_model,source_bvid,source_ts)
        VALUES (:version_id,:facet,:text,:quote,:inherited_from_model,:source_bvid,:source_ts)""",
        (dict(n, version_id=version_id) for n in narratives))
    db.execute("INSERT INTO version_search_docs VALUES (?,?,?,?,?)",
               (version_id, *_search_doc(model, label, fields, core, attributes, narratives)))

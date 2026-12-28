"""E20 只读预检。仅用标准库，从 SQL 原始行独立复核标签及召回卡片。"""

import argparse
import hashlib
import json
import math
import re
import sqlite3
import unicodedata
from collections import defaultdict
from contextlib import closing
from pathlib import Path


DATA_DIR = Path(__file__).resolve().parent
SEED = 20261227
MANIFEST_SHA256 = "31673b6e804392e0a522a328fa618be6826b5c92fabc3f613b91f386dfe7fe70"


def engine_digests():
    """跨平台检出时只归一化换行，防止把调参后的引擎当成冻结基线。"""
    folder = DATA_DIR.parents[1] / "backend" / "experimental_v3"
    return {name: hashlib.sha256((folder / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for name in ("normalize.py", "query.py", "recall.py")}


def manifest(db: sqlite3.Connection) -> dict:
    """按版本数精确分层，最大余数法分配名额，层内按带种子的稳定哈希抽取。"""
    strata = defaultdict(list)
    for model, count in db.execute("""
            SELECT model_id, count(*) FROM product_versions
            WHERE category='keyboard' GROUP BY model_id"""):
        strata[count].append(model)
    total = sum(map(len, strata.values()))
    quotas = {n: len(ids) * 2 // 5 for n, ids in strata.items()}
    extra = round(total * .4) - sum(quotas.values())
    for n in sorted(strata, key=lambda n: (-(len(strata[n]) * 2 % 5), n))[:extra]:
        quotas[n] += 1
    dev, holdout = [], []
    for n, ids in strata.items():
        ids.sort(key=lambda model: hashlib.sha256(f"{SEED}:{model}".encode()).digest())
        dev.extend(ids[:quotas[n]])
        holdout.extend(ids[quotas[n]:])
    return dict(seed=SEED, category="keyboard", model_count=total,
                version_count=sum(n * len(ids) for n, ids in strata.items()),
                stratification="version_count, largest remainder 2/5, sha256(seed:model_id)",
                dev_models=sorted(dev), holdout_models=sorted(holdout))


def _overlap(lo, hi, bounds):
    """同一条报价/规格需与请求相交。起售价不能证明满足更高的价格下限。"""
    if not isinstance(bounds, dict):
        bounds = {"min": bounds, "max": bounds}
    floor = bounds.get("min", -math.inf)
    ceiling = bounds.get("max", math.inf)
    if (lo is not None and lo > ceiling) or (hi is not None and hi < floor):
        return False
    if lo is None or (hi is None and lo < floor):
        return None
    return True


def _matches(row, wanted):
    value = row["value_norm_str"]
    if value is None:
        return _overlap(row["value_norm_num"], row["value_norm_num_max"], wanted)
    options = wanted if isinstance(wanted, list) else [wanted]
    if row["canonical_key"] == "connectivity" and "wireless" in options:
        options = [*options, "dual_mode", "tri_mode"]
    return value in [str(v).lower() if isinstance(v, bool) else v for v in options]


class Snapshot:
    """独立于被测引擎，从同一只读连接取版本、规范属性和逐卡出处。"""

    def __init__(self, db: sqlite3.Connection):
        self.cursor = db.cursor()
        self.cursor.row_factory = sqlite3.Row
        self.versions = {r["version_id"]: dict(r) for r in self.cursor.execute("""
            SELECT v.*, m.brand, m.model_name FROM product_versions v
            JOIN product_models m USING(model_id,category) WHERE category='keyboard'""")}
        self.masked = {vid: set(json.loads(v["unknown_core_fields_json"]))
                       for vid, v in self.versions.items()}
        self.schema = {r["canonical_key"]: r for r in self.cursor.execute(
            "SELECT * FROM attribute_schema WHERE category='keyboard'")}
        self.attrs = defaultdict(list)
        for row in self.cursor.execute("""
                SELECT * FROM version_attributes WHERE attr_tier='core_normalized'
                ORDER BY inherited_from_model"""):
            group = self.attrs[row["version_id"], row["canonical_key"]]
            if not group or group[0]["inherited_from_model"] == row["inherited_from_model"]:
                group.append(row)

    def _field(self, vid, key, wanted):
        if key in self.masked[vid]:
            return None
        summary = None
        if key == "price_fen":
            v = self.versions[vid]
            summary = _overlap(v["price_min_fen"], v["price_max_fen"], wanted)
            if summary is False:
                return False
        rows = self.attrs.get((vid, key))
        if not rows:
            return summary
        # 版本专属优先，多条有效来源按任一命中处理，不将离散点拼成连续区间。
        outcomes = {_matches(row, wanted) for row in rows}
        if True in outcomes:
            return True
        return None if None in outcomes else False

    def check(self, version_id, constraints):
        conflicting, unknown = set(), set()
        for key, wanted in constraints.items():
            outcome = self._field(version_id, key, wanted)
            if outcome is False:
                conflicting.add(key)
            elif outcome is None:
                unknown.add(key)
        return conflicting, unknown

    def contaminated(self, card):
        """核对真实身份和整条出处，逐项绑定 version_id，不能仅凭文案相同认定同源。"""
        vid = card["version_id"]
        ver = self.versions.get(vid)
        if not ver or any(card.get(k) != ver[k] for k in (
                "model_id", "brand", "model_name", "variant_label", "switch_name_norm")):
            return True
        evidence = card.get("matched_evidence", {})
        for row in evidence.get("narratives", []):
            if row.get("facet") == "competitor_or_noise" or (
                    row.get("facet") == "sound_impression" and row.get("inherited_from_model")):
                return True
            found = self.cursor.execute("""
                SELECT 1 FROM version_narratives
                WHERE version_id=? AND facet=? AND text=? AND quote IS ?
                  AND source_bvid IS ? AND source_ts IS ? AND inherited_from_model=?""",
                (vid, row.get("facet"), row.get("text"), row.get("quote"), row.get("source_bvid"),
                 row.get("source_ts"), row.get("inherited_from_model"))).fetchone()
            if not found:
                return True
        for row in evidence.get("attributes", []):
            rows = self.attrs.get((vid, row.get("canonical_key")), [])
            if not any(all(row.get("quote" if k == "source_quote" else k) == r[k]
                           for k in r.keys() if k not in {"attr_id", "attr_tier", "raw_key", "asr_corrected"})
                       for r in rows):
                return True
        return "competitor_or_noise" in json.dumps(evidence, ensure_ascii=False).casefold()

    def citation(self, vid, ref):
        """证据协议 A<attr_id>:原始键=原始值 或 N<narrative_id>:原文。"""
        head, _, body = ref.partition(":")
        if not re.fullmatch(r"[AN][1-9]\d{0,17}", head):
            raise ValueError(f"{vid} evidence 引用格式错误 {head}")
        if head.startswith("A"):
            row = self.cursor.execute("""
                SELECT * FROM version_attributes WHERE version_id=? AND attr_id=?""",
                (vid, int(head[1:]))).fetchone()
            if row and body == f"{row['raw_key']}={row['value_raw']}":
                return row
        else:
            row = self.cursor.execute("""
                SELECT * FROM version_narratives WHERE version_id=? AND narrative_id=?
                AND facet!='competitor_or_noise'
                AND NOT (facet='sound_impression' AND inherited_from_model=1)""",
                (vid, int(head[1:]))).fetchone()
            if row and body == row["text"]:
                return row
        raise ValueError(f"{vid} evidence {head} 与台账原行不符")


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _valid(spec, value):
    kind = spec["value_type"]
    if kind == "text":
        return _nonempty(value)
    if kind == "bool":
        return type(value) is bool
    if kind == "enum":
        choices = value if isinstance(value, list) else [value]
        return choices and all(x in json.loads(spec["enum_values_json"]) for x in choices)
    if isinstance(value, dict):
        return (value and value.keys() <= {"min", "max"}
                and all(not isinstance(v, dict) and _valid(spec, v) for v in value.values())
                and value.get("min", -math.inf) <= value.get("max", math.inf))
    if spec["canonical_unit"] == "fen":
        return type(value) is int and value >= 0
    return type(value) in (int, float) and math.isfinite(value)


_TYPES = {
    "dev": {"enthusiast_sound", "enthusiast_build", "enthusiast_switch", "enthusiast_specs", "reject"},
    "blind_test": {"pure_scene_painpoint", "switch_disambiguation", "self_correction",
                   "composite", "rejection", "colloquial", "fuzzy_budget"},
}
_KEYS = {"case_id", "split", "query", "query_type", "expected_hard_constraints",
         "relevant_versions", "forbidden_versions", "expect_reject"}


def _schema(case, split, snapshot):
    if (not isinstance(case, dict) or case.keys() != _KEYS or case["split"] != split
            or not all(_nonempty(case[k]) for k in ("case_id", "query", "query_type"))
            or case["query_type"] not in _TYPES[split] or type(case["expect_reject"]) is not bool):
        raise ValueError("JSONL 字段、split、query_type 或类型非法")
    hard = case["expected_hard_constraints"]
    if not isinstance(hard, dict) or any(k not in snapshot.schema or not _valid(snapshot.schema[k], v)
                                         for k, v in hard.items()):
        raise ValueError(f"expected_hard_constraints 不符合台账 schema {hard}")
    ids = set()
    for key, label in (("relevant_versions", "evidence"), ("forbidden_versions", "reason")):
        if not isinstance(case[key], list):
            raise ValueError(f"{key} 必须是数组")
        for item in case[key]:
            fields = {"version_id", "grade", "evidence"} if label == "evidence" else {"version_id", "reason"}
            if not isinstance(item, dict) or item.keys() != fields or not _nonempty(item[label]):
                raise ValueError(f"{key} 字段错误")
            vid = item["version_id"]
            if not _nonempty(vid) or vid not in snapshot.versions or vid in ids:
                raise ValueError(f"version_id 不存在或重复 {vid}")
            ids.add(vid)
            if label == "evidence" and (type(item["grade"]) is not int or item["grade"] not in (1, 2)):
                raise ValueError(f"{vid} grade 应为 1 或 2")
            if "competitor_or_noise" in item[label].casefold():
                raise ValueError(f"{vid} evidence 竞品污染")


def _ground_truth(case, snapshot):
    hard = case["expected_hard_constraints"]
    kind = case["query_type"]
    if kind == "composite" and not 3 <= len(hard) <= 4:
        raise ValueError("复合题需要 3–4 个硬条件")
    if kind == "self_correction" and not hard:
        raise ValueError("改口题缺少最终硬条件")
    if kind == "fuzzy_budget" and "price_fen" not in hard:
        raise ValueError("模糊预算缺少 price_fen")
    if case["expect_reject"] != (not case["relevant_versions"]) or (
            case["expect_reject"] != (case["query_type"] in {"reject", "rejection"})):
        raise ValueError("expect_reject 与正例或题型矛盾")
    if case["expect_reject"]:
        # 无解指全库无一款可证实全部满足；不允许仅凭某字段完全未采集来造负例。
        if not hard or any(not any(snapshot._field(v, k, w) is not None for v in snapshot.versions)
                           for k, w in hard.items()):
            raise ValueError("拒答没有可核验的硬条件")
        for vid in snapshot.versions:
            if not any(snapshot.check(vid, hard)):
                raise ValueError(f"拒答题存在可确认的合格版本 {vid}")

    targets = set()
    for item in case["relevant_versions"]:
        vid = item["version_id"]
        conflicts, unknown = snapshot.check(vid, hard)
        if conflicts or unknown:
            raise ValueError(f"{vid} hard constraints 冲突 {sorted(conflicts)} 未知 {sorted(unknown)}")
        rows = [snapshot.citation(vid, ref) for ref in item["evidence"].split(" | ")]
        if kind == "fuzzy_budget" and not any(
                "canonical_key" in r.keys() and r["canonical_key"] == "price_fen" for r in rows):
            raise ValueError(f"{vid} 模糊预算缺少对应价格证据")
        for row in rows:
            if "canonical_key" in row.keys() and (key := row["canonical_key"]) in hard:
                if row not in snapshot.attrs[vid, key] or not _matches(row, hard[key]):
                    raise ValueError(f"{vid} evidence 未证明 {key}")
        version = snapshot.versions[vid]
        if version["switch_name_norm"] and any(not r["inherited_from_model"] for r in rows):
            targets.add((version["model_id"], version["switch_name_norm"]))

    switch_pair = False
    for item in case["forbidden_versions"]:
        vid = item["version_id"]
        v = snapshot.versions[vid]
        rows = [snapshot.citation(vid, ref) for ref in item["reason"].split(" | ")]
        conflicts, _ = snapshot.check(vid, hard)
        different = (v["switch_name_norm"] and any(not r["inherited_from_model"] for r in rows)
                     and any(v["model_id"] == m and v["switch_name_norm"] != s for m, s in targets))
        if different:
            switch_pair = True
        elif not any("canonical_key" in r.keys() and r["canonical_key"] in conflicts
                     and r in snapshot.attrs[vid, r["canonical_key"]] for r in rows):
            raise ValueError(f"forbidden_versions {vid} 无硬冲突证据或同款异轴依据")
    if case["query_type"] == "switch_disambiguation" and not switch_pair:
        raise ValueError("同款多轴题缺少两种不同轴体的版本专属证据")


# 固定领域词表。仅用于隔离审计，不能用于扩写检索或给引擎提供提示。
_JARGON = """
麻将音 铝坨坨 铝坨 办公静音 轻压力 配列 线性 段落轴 点击轴 静音轴 磁轴 矮轴 轴体 轴座
hifi 静音 有线 无线 小键盘 旋钮 线性轴 胶垫 铝壳
轴心 gasket pbt abs fr4 pom cherry oem mda xda moa 键帽 定位板 触发压力 克数 导通压力
触底 总行程 键程 三模 双模 热插拔 回报率 轮询率 低延迟 前高 内胆 消音棉 弹片 弹簧
客制化 软弹 软糯 hotswap 大键 卫星轴 厂润 空腔音 石子音 雨滴音 木鱼音 奶酪音
""".split()
_TECH = re.compile(
    r"[a-z0-9%]|轴|蓝牙|有线|无线|静音|键位|数字区|全尺寸|小键盘|方向键|旋钮|屏幕|"
    r"铝合金|全铝|电池|机身|压力|行程|外壳|材质|结构|延迟|键数|键高|预算|克重|电量")


def _clean(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum() or c == "%")


def _grams(text, size):
    return {text[i:i + size] for i in range(len(text) - size + 1)}


def _language(splits):
    seen = set()
    bigrams = defaultdict(dict)
    jargon, phrases = defaultdict(set), defaultdict(set)
    for split, cases in splits.items():
        for case in cases:
            cid, query = case["case_id"], _clean(case["query"])
            if query in seen or len(query) < 2:
                raise ValueError(f"{cid} duplicate query 或无有效内容")
            seen.add(query)
            bigrams[split][cid] = _grams(query, 2)
            phrases[split].update(_grams(query, 4))
            jargon[split].update(term for term in _JARGON if term in query)
            if case["query_type"] == "pure_scene_painpoint" and (
                    _TECH.search(query) or case["expected_hard_constraints"]):
                raise ValueError(f"{cid} 纯场景题含参数或硬条件")
    closest = max((len(a & b) / len(a | b), left, right)
                  for left, a in bigrams["dev"].items() for right, b in bigrams["blind_test"].items())
    if closest[0] > .55:
        raise ValueError(f"bigram Jaccard 超过 0.55 {closest}")
    if jargon["blind_test"]:
        raise ValueError(f"blind_test jargon 泄漏 {sorted(jargon['blind_test'])}")
    overlap = phrases["dev"] & phrases["blind_test"]
    if overlap:
        raise ValueError(f"两集复用四字短语 {sorted(overlap)}")
    return dict(max_jaccard=closest[0], closest_pair=closest[1:],
                dev_jargon=sorted(jargon["dev"]), blind_jargon=sorted(jargon["blind_test"]),
                jargon_overlap=sorted(jargon["dev"] & jargon["blind_test"]),
                phrase_overlap=sorted(overlap),
                shared_bigrams=len(set().union(*bigrams["dev"].values())
                                   & set().union(*bigrams["blind_test"].values())))


def _composition(blind):
    n = len(blind)
    counts = {kind: sum(c["query_type"] == kind for c in blind) for kind in sorted(_TYPES["blind_test"])}
    if n < 90:
        raise ValueError("blind_test 少于 90 题")
    if sum(c["expect_reject"] for c in blind) < .15 * n:
        raise ValueError("reject ratio 不足 15%")
    if counts["pure_scene_painpoint"] < .25 * n:
        raise ValueError("pure_scene_painpoint 不足 25%")
    for kind in ("switch_disambiguation", "self_correction", "composite"):
        if not counts[kind]:
            raise ValueError(f"缺少 {kind} 题")
    return counts


def _unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON 重复键")
    return obj


def _read(data, split, snapshot, ids):
    cases = []
    for i, line in enumerate(data.decode("utf-8").splitlines(), 1):
        try:
            case = json.loads(line, object_pairs_hook=_unique_keys)
            _schema(case, split, snapshot)
        except ValueError as exc:
            raise ValueError(f"{split}:{i} {exc}") from exc
        if case["case_id"] in ids:
            raise ValueError(f"重复 case_id {case['case_id']}")
        ids.add(case["case_id"])
        cases.append(case)
    return cases


def audit(db: sqlite3.Connection, directory: Path = DATA_DIR, *,
          verify_lock: bool = True, verify_engine_lock: bool = False):
    """默认严格锁定数据，记录当前引擎摘要。复现 Stage 2A 时可独立强制锁定引擎。"""
    files = {name: (Path(directory) / name).read_bytes()
             for name in ("dev.jsonl", "blind_test.jsonl", "split_manifest.json")}
    digests = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    meta = json.loads(files["split_manifest.json"], object_pairs_hook=_unique_keys)
    expected = manifest(db)
    if not isinstance(meta, dict) or any(meta.get(k) != v for k, v in expected.items()):
        raise ValueError("model split 与种子、分层、快照统计不符或存在重叠")
    snapshot = Snapshot(db)
    ids = set()
    splits = {s: _read(files[f"{s}.jsonl"], s, snapshot, ids) for s in _TYPES}
    if len(splits["dev"]) != 50:
        raise ValueError("dev 应有 50 题")
    composition = _composition(splits["blind_test"])
    language = _language(splits)
    targets = {split: [snapshot.versions[item["version_id"]]["model_id"]
                       for c in cases for item in c["relevant_versions"]]
               for split, cases in splits.items()}
    if not targets["dev"] or set(targets["dev"]) - set(meta["dev_models"]):
        raise ValueError("model split 泄漏，dev 正例必须全部属于 dev_models")
    held = sum(model in meta["holdout_models"] for model in targets["blind_test"])
    if not held or held < .85 * len(targets["blind_test"]):
        raise ValueError("model split 泄漏，blind_test 正例中 holdout 不足 85%")
    for cases in splits.values():
        for case in cases:
            try:
                _ground_truth(case, snapshot)
            except ValueError as exc:
                raise ValueError(f"{case['case_id']} {exc}") from exc
    if verify_lock:
        if digests["split_manifest.json"] != MANIFEST_SHA256:
            raise ValueError("split_manifest.json SHA-256 锁失配")
        if meta.get("sha256") != {k: v for k, v in digests.items() if k.endswith(".jsonl")}:
            raise ValueError("JSONL SHA-256 锁失配")
        path = db.execute("PRAGMA database_list").fetchone()[2]
        with Path(path).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != meta.get("catalog_sha256"):
                raise ValueError("catalog SHA-256 锁失配")
    engine = engine_digests()
    matches = meta.get("engine_sha256_lf") == engine
    if verify_engine_lock and not matches:
        raise ValueError("Stage 2A 引擎 SHA-256 锁失配")
    return dict(sha256=digests, engine_sha256_lf=engine, engine_matches_frozen_stage2a=matches,
                composition=composition, language=language,
                dev_models=len(meta["dev_models"]), holdout_models=len(meta["holdout_models"]),
                holdout_targets=held, targets={k: len(v) for k, v in targets.items()},
                target_models={k: len(set(v)) for k, v in targets.items()},
                cases={k: len(v) for k, v in splits.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--verify-engine-lock", action="store_true", help="同时强制校验 Stage 2A 引擎摘要")
    args = parser.parse_args()
    try:
        with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            print(json.dumps(audit(db, verify_engine_lock=args.verify_engine_lock), ensure_ascii=False, indent=2))
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

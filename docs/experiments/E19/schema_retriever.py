"""E19 v2 的纯本地字段索引。合成测量项只用于压测，不属于商品事实。"""

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from heapq import nlargest
from itertools import count, cycle, product
from time import perf_counter_ns

from .schema import SCHEMA_REGISTRY, CategorySchema, FieldSpec

# 工况、部件、测量项和统计口径独立组合。干扰项与真实字段共享旋钮、屏幕、轴壳等词。
_PARTS = {
    "keyboard": "定位板 机壳 旋钮 显示屏 键帽 无线接收器 电池 卫星轴 轴座 脚撑",
    "mouse": "左键 右键 滚轮 侧键 掌托 无线接收器 脚贴 微动 电池 外壳",
    "switch": "轴壳 上盖 底壳 轴心 弹簧 触点 导轨 导光柱 插脚 缓冲垫",
    "keycap": "键顶 侧壁 十字柱 字符层 透光层 涂层 内衬 嵌件 加强筋 裙边",
}
_METRICS = (
    ("Width", "宽度", "mm"),
    ("Height", "高度", "mm"),
    ("Length", "长度", "mm"),
    ("Mass", "质量", "g"),
    ("Roughness", "表面粗糙度", "μm"),
    ("Area", "投影面积", "mm²"),
    ("Volume", "体积", "mm³"),
    ("Shift", "受力位移", "mm"),
    ("ColorDelta", "色差", "ΔE"),
    ("Thickness", "厚度", "mm"),
)
_CONDITIONS = (
    "常温",
    "高温",
    "低温",
    "高湿",
    "干燥",
    "盐雾后",
    "磨耗后",
    "跌落后",
    "老化后",
    "温度循环后",
)
_STATS = (("Min", "最小"), ("Mean", "平均"), ("Max", "最大"), ("Median", "中位"))


def _measurements(category):
    parts = _PARTS[category].split()
    for batch in count(1):
        for (cid, mode), (agg, stat), (suffix, metric, unit), (pid, part) in product(
            enumerate(_CONDITIONS), _STATS, _METRICS, enumerate(parts)
        ):
            label = f"{mode}{part}{stat}{metric}" + (f"第{batch}批" if batch > 1 else "")
            name = f"{category}B{batch}C{cid}P{pid}{agg}{suffix}"
            yield name, FieldSpec(label, "number", units={unit: 1}, prefixes=(label,))


def build_scaled_category(name: str, total_fields=10000) -> CategorySchema:
    """独立单品类压力探针。CLI 的规模另按四品类合计，不把两种口径混在一起。"""
    schema = SCHEMA_REGISTRY[name]
    fields = schema.fields.copy()
    if total_fields < len(fields):
        raise ValueError("不能移除真实字段")
    synthetic = _measurements(name)
    while len(fields) < total_fields:
        key, spec = next(synthetic)
        fields[key] = spec
    return replace(schema, fields=fields)


def build_scaled_registry(total_fields=10000) -> dict[str, CategorySchema]:
    """总数包括四类原始字段，按 4:4:1:1 将新增测量项分配给键盘、鼠标、轴体、键帽。"""
    native = sum(len(category.fields) for category in SCHEMA_REGISTRY.values())
    if total_fields == 0:
        total_fields = native
    if total_fields < native:
        raise ValueError(f"字段池不能小于原始字段数 {native}")
    registry = {k: replace(v, fields=v.fields.copy()) for k, v in SCHEMA_REGISTRY.items()}
    generators = {k: _measurements(k) for k in _PARTS}
    order = cycle(("keyboard", "mouse") * 4 + ("switch", "keycap"))
    for _ in range(total_fields - native):
        category = next(order)
        name, spec = next(generators[category])
        registry[category].fields[name] = spec
    return registry


@dataclass(frozen=True)
class Selection:
    core: CategorySchema
    dynamic: CategorySchema
    schema: CategorySchema
    retrievalMs: float
    bypassed: bool


_TOKEN = re.compile(r"[a-z]+[a-z0-9]*|\d+(?:\.\d+)?%?|[\u4e00-\u9fff]+")


def _terms(text):
    # 独立保留 PA66 等型号，同时允许 8K、1600DPI 分离数字和单位。
    for part in _TOKEN.findall(text.casefold()):
        if part.isascii():
            yield part
        else:
            for size in (1, 2, 3):
                for i in range(len(part) - size + 1):
                    yield part[i : i + size]


def _index(fields):
    """按品类倒排。预先计算 BM25 项权重，在线只累加与当前转写相交的表。"""
    counts = defaultdict(list)
    lengths = {}
    for name, spec in fields.items():
        text = " ".join(
            (
                name,
                spec.label,
                *spec.choices,
                *spec.units,
                *spec.prefixes,
                *spec.aliases,
                *spec.hints,
            )
        )
        frequencies = Counter(_terms(text))
        # 另建完整词例项。同一串中文会命中多个重叠 n-gram，完整的型号与口语短语不能被淹没。
        for phrase in (*spec.aliases, *spec.hints):
            frequencies["=" + phrase.casefold()] += 1
        lengths[name] = frequencies.total()
        for term, frequency in frequencies.items():
            counts[term].append((name, frequency))
    size = len(fields)
    avg = (sum(lengths.values()) / size if size else 0) or 1
    k1, b = 1.2, 0.75
    norm = {name: k1 * (1 - b + b * length / avg) for name, length in lengths.items()}
    for term, rows in counts.items():
        idf = math.log((size + 1) / (len(rows) + 0.5))
        if term.startswith("="):
            idf *= 2
        elif not term.isascii():
            idf *= len(term) / 3
        counts[term] = [(name, idf * tf * (k1 + 1) / (tf + norm[name])) for name, tf in rows]
    return dict(counts), sorted({len(term) - 1 for term in counts if term.startswith("=")})


def _query_terms(text, phrase_lengths):
    yield from _terms(text)
    folded = text.casefold()
    for length in phrase_lengths:
        for i in range(len(folded) - length + 1):
            yield "=" + folded[i : i + length]


class SchemaRetriever:
    """一个压力池只构建一次索引。核心前缀固定，动态槽优先容纳基线和锁。"""

    def __init__(self, registry, top_k=18, force=False):
        if type(top_k) is not int or top_k < 1:
            raise ValueError("top_k 必须是正整数")
        self.registry = registry
        self.top_k = top_k
        self._cores = {}
        self._postings = {}
        self._pairs = {}
        for category, schema in registry.items():
            fields = schema.fields
            if len(fields) <= 40 and not force:
                continue
            pairs = {name: spec.exclude for name, spec in fields.items() if spec.exclude in fields}
            pairs.update({v: k for k, v in pairs.items()})
            self._pairs[category] = pairs
            # 高频词表优先。同优先级沿用声明顺序，正反条件成对放入。
            pinned = {}
            for name in sorted(fields, key=lambda key: not fields[key].baseline):
                group = (name, pairs[name]) if name in pairs else (name,)
                if len(pinned) + len(group) <= 10:
                    pinned.update((key, fields[key]) for key in group)
                if len(pinned) == 10:
                    break
            self._cores[category] = replace(schema, fields=pinned)
            self._postings[category] = _index(fields)

    def retrieve(self, category: str, text: str, baseCriteria=None, lockedFields=()) -> Selection:
        schema = self.registry[category]
        if category not in self._cores:
            return Selection(schema, replace(schema, fields={}), schema, 0.0, True)
        start = perf_counter_ns()
        core = self._cores[category]
        pairs = self._pairs[category]
        fields = schema.fields
        dynamic = {}

        def include(name, mandatory=False):
            if name in dynamic or name in core.fields or name not in fields:
                return
            group = (name, pairs[name]) if name in pairs else (name,)
            if mandatory or len(dynamic) + len(group) <= self.top_k:
                dynamic.update((key, fields[key]) for key in group)

        for name in sorted(set(baseCriteria or ()) | set(lockedFields)):
            include(name, mandatory=True)

        if len(dynamic) < self.top_k:
            scores = defaultdict(float)
            index, lengths = self._postings[category]
            for term in dict.fromkeys(_query_terms(text, lengths)):
                for name, weight in index.get(term, ()):
                    scores[name] += weight
            for name in core.fields.keys() | dynamic.keys():
                scores.pop(name, None)
            for name in nlargest(self.top_k, scores, key=scores.get):
                include(name)
        slot = replace(schema, fields=dynamic)
        combined = replace(schema, fields=core.fields | dynamic)
        return Selection(core, slot, combined, (perf_counter_ns() - start) / 1e6, False)

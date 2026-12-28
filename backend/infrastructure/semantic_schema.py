"""主站语义筛选的品类字段、模型金额协议与本地 BM25 检索。"""

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field


@dataclass(frozen=True)
class FieldSpec:
    label: str
    aliases: dict = field(default_factory=dict)
    hints: dict = field(default_factory=dict)
    choices: tuple = ()
    kind: str = ""
    dimension: str = ""


LAYOUT_ALIASES = {
    **{f"{n}{unit}": f"{n}%" for n in (60, 65, 75, 98, 100) for unit in ("%", "配列")},
    "61键": "60%",
    "68键": "65%",
    "87键": "TKL",
    "TKL": "TKL",
    "104键": "100%",
    "108键": "100%",
    "全尺寸": "100%",
}
COLORS = {c: c + "色" for c in "黑白灰红粉蓝绿紫橙棕金"}
MONEY_WIRE = {"minFen": "minYuan", "maxFen": "maxYuan"}
WIRE_TO_INTERNAL = {wire: name for name, wire in MONEY_WIRE.items()}
_COMMON = {
    "minFen": FieldSpec("预算下限 元 number 至少 高于 以上", kind="number", dimension="预算"),
    "maxFen": FieldSpec("预算上限 元 number 不超过 低于 以内", kind="number", dimension="预算"),
    "colors": FieldSpec(
        "可选色系 字符串数组",
        COLORS,
        {"适合女生用": ["粉色", "白色"]},
        tuple(COLORS.values()),
    ),
    "preference": FieldSpec(
        "单项优先排序",
        {
            "价格优先": "price",
            "从低到高": "price",
            "低价优先": "price",
            "从高到低": "price_desc",
            "高价优先": "price_desc",
            "从贵到便宜": "price_desc",
            "安静优先": "quiet",
            "默认排序": None,
            "恢复默认排序": None,
        },
        choices=("price", "price_desc", "quiet"),
    ),
    "equalPriorityGroups": FieldSpec('并列优先 [["price","quiet"]]'),
}
_QUIET = FieldSpec(
    "静音轴 bool",
    {"静音轴": True, "不要静音轴": False, "取消静音轴": None},
    {
        "办公室别吵": True,
        "宿舍用": True,
        "不扰民": True,
        "麻将音": False,
        "敲起来比较响": False,
    },
)
_LEGACY_REGISTRY = {
    "keyboard": {
        **_COMMON,
        "layout": FieldSpec(
            "配列",
            LAYOUT_ALIASES,
            choices=tuple(dict.fromkeys(LAYOUT_ALIASES.values())),
        ),
        "quiet": _QUIET,
        "wireless": FieldSpec(
            "连接",
            {
                "无线": "must",
                "不要无线": "wired_only",
                "纯有线": "wired_only",
                "取消无线": None,
            },
            choices=("must", "wired_only"),
        ),
        "numpad": FieldSpec("数字区 bool", {"小键盘": True, "不要数字区": False}),
    },
    "switch": {
        **_COMMON,
        "quiet": _QUIET,
        "requiredQty": FieldSpec("需求颗数 正整数 忽略每包颗数", kind="int", dimension="需求颗数"),
    },
    "keycap": {**_COMMON, "material": FieldSpec("键帽材质", choices=("PBT", "ABS"))},
}
V3_KEYBOARD_FIELDS = {
    "switchType": FieldSpec(
        "轴体类型",
        {
            "线性轴": "linear",
            "段落轴": "tactile",
            "有声段落轴": "clicky",
            "点击轴": "clicky",
            "磁轴": "magnetic",
            "磁性轴": "magnetic",
            "矮轴": "low_profile",
        },
        choices=("linear", "tactile", "clicky", "magnetic", "low_profile"),
        hints={"麻将音": "linear", "敲起来比较响": "clicky"},
    ),
    "caseMaterial": FieldSpec(
        "外壳材质",
        {
            "全铝": "aluminum",
            "铝壳": "aluminum",
            "铝合金": "aluminum",
            "铝合金外壳": "aluminum",
            "塑料外壳": "plastic",
            "塑料壳": "plastic",
            "塑胶壳": "plastic",
            "pc外壳": "pc",
            "pc壳": "pc",
            "亚克力外壳": "acrylic",
            "亚克力壳": "acrylic",
            "木质外壳": "wood",
            "木壳": "wood",
        },
        choices=("aluminum", "plastic", "pc", "acrylic", "wood"),
    ),
    "mountStructure": FieldSpec(
        "安装结构",
        {
            "gasket": "gasket",
            "gasket结构": "gasket",
            "top结构": "top",
            "tray结构": "tray",
            "船壳": "tray",
            "板簧": "leaf_spring",
        },
        choices=("gasket", "top", "tray", "leaf_spring"),
    ),
    "connectivity": FieldSpec(
        "具体连接模式",
        {"单模有线": "wired_only", "双模": "dual_mode", "三模": "tri_mode", "蓝牙": "wireless"},
        choices=("wired_only", "dual_mode", "tri_mode", "wireless"),
    ),
    "hasKnob": FieldSpec("旋钮 bool", {"旋钮": True, "音量旋钮": True}),
    "hasScreen": FieldSpec(
        "屏幕 bool", {"屏幕": True, "带屏": True, "小屏": True, "小屏幕": True, "显示屏": True, "彩屏": True}
    ),
}
SCHEMA_REGISTRY = {
    **_LEGACY_REGISTRY,
    "keyboard": _LEGACY_REGISTRY["keyboard"] | V3_KEYBOARD_FIELDS,
}


def _terms(text):
    for part in re.findall(r"[a-z]+|\d+%?|[\u4e00-\u9fff]+", text.casefold()):
        if part.isascii():
            yield part
        else:
            for n in (1, 2, 3):
                for i in range(len(part) - n + 1):
                    yield part[i : i + n]


class SchemaRetriever:
    """原生品类的 BM25 倒排索引。字段类型常驻提示前缀，只召回相关词例。"""

    def __init__(self, registry=SCHEMA_REGISTRY):
        self.registry = registry
        self.index = {}
        for category, specs in registry.items():
            docs = {}
            for name, spec in specs.items():
                phrases = [*spec.aliases, *spec.hints]
                terms = Counter(
                    _terms(" ".join([name, spec.label, *spec.choices, *phrases]))
                )
                terms.update("=" + word.casefold() for word in phrases)
                docs[name] = terms
            df = Counter(term for doc in docs.values() for term in doc)
            avg = sum(doc.total() for doc in docs.values()) / len(docs)
            postings = defaultdict(list)
            for name, doc in docs.items():
                norm = 1.2 * (0.25 + 0.75 * doc.total() / avg)
                for term, freq in doc.items():
                    idf = math.log((len(docs) + 1) / (df[term] + 0.5))
                    weight = (
                        2
                        if term.startswith("=")
                        else 1
                        if term.isascii()
                        else len(term) / 3
                    )
                    postings[term].append(
                        (name, weight * idf * freq * 2.2 / (freq + norm))
                    )
            self.index[category] = postings

    def retrieve(self, category, text, top_k=5):
        postings = self.index[category]
        terms = set(_terms(text))
        folded = text.casefold()
        terms.update(
            key for key in postings if key.startswith("=") and key[1:] in folded
        )
        scores = Counter()
        for term in sorted(terms):
            for name, weight in postings.get(term, ()):
                scores[name] += weight
        return [name for name, _ in scores.most_common(top_k)]


DEFAULT_RETRIEVER = SchemaRetriever()
LEGACY_RETRIEVER = SchemaRetriever(_LEGACY_REGISTRY)


def from_wire(key, value):
    if key in MONEY_WIRE:
        raise ValueError("不接受内部金额字段")
    if key in WIRE_TO_INTERNAL:
        key = WIRE_TO_INTERNAL[key]
        if value is not None:
            # 与 SearchCriteria 的分金额上限一致，先检查范围再做乘法。
            if type(value) not in (int, float) or not 0 <= value <= 1_000_000:
                raise ValueError("金额必须为非负有限数")
            value = round(value * 100)
    return key, value

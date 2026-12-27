"""按品类声明归一化证据。无法可靠解释的值仍可作为原始长尾检索。"""

import re
import sqlite3
import unicodedata
from decimal import Decimal

from .schema import Field, load_schema


def compact(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split()).casefold()


def switch_name(raw: str) -> str:
    name = raw.strip()
    if not name:
        return ""
    if name.endswith(("轴", "轴体")):
        return re.sub(r"(?:轴体?)+$", "轴", name)
    return name if "轴" in name else name + "轴"


def silent_switch(value: str) -> bool:
    text = compact(value)
    return "静音" in text and not re.search(r"(?:非|不|不是|不算|并非|没有|无|不支持)静音", text)


def layout_numpad(low, high) -> str | None:
    if low == high:
        if low in (98, 100, 104, 108):
            return "true"
        if low in (60, 65, 68, 75, 80, 84, 87):
            return "false"
    return None


# 只在具有明确字段和单位的上下文中换算，未知单位不能退回默认倍率。
_FACTORS = {
    "fen": {"元": 100, "块": 100, "块钱": 100, "人民币": 100, "rmb": 100, "分": 1, "fen": 1},
    "g": {"g": 1, "克": 1, "kg": 1000, "千克": 1000, "公斤": 1000, "斤": 500},
    "mm": {"mm": 1, "毫米": 1, "cm": 10, "厘米": 10},
    "gf": {"gf": 1, "g": 1, "克": 1, "克力": 1},
    "mAh": {"mah": 1, "ma": 1, "ma时": 1, "毫安时": 1, "毫安": 1, "ah": 1000},
    "Hz": {"hz": 1, "赫兹": 1, "khz": 1000, "k": 1000},
    "°": {"°": 1, "度": 1},
    "%": {"%": 1, "键": 1, "配列": 1, "%配列": 1},
}
_NUMBER = r"(\d+(?:\.\d+)?)([a-z\u4e00-\u9fff°%]*?)"
_INTERVAL = re.compile(_NUMBER + r"(?:[~～至到—–-]" + _NUMBER + r")?")
_START = re.compile(r"(?:起售|起步|起|以上|多)$")


def _numbers(target: str | None, text: str, unit: str, raw_key: str, clue: str):
    if target == "fen":
        text = re.sub(r"^(?:[¥￥]|人民币|售价|价格|首发价|起售价|到手价)", "", text)
    text = re.sub(r"^(?:约|大约|接近|将近)", "", text).removesuffix("左右")
    unit = unit.removesuffix("左右")
    open_end = bool(_START.search(text) or _START.search(unit) or "起售价" in raw_key)
    match = _INTERVAL.fullmatch(_START.sub("", text))
    if not match:
        return None
    left, left_unit, right, right_unit = match.groups()
    if target == "fen" and not right and re.search(
            rf"(?<![\d.]){re.escape(left)}(?:元|块钱?)?起(?:售|步)?", clue):
        open_end = True
    factors = _FACTORS.get(target, {compact(target or ""): 1})
    unit = _START.sub("", unit)
    if unit and unit not in factors:
        return None
    default = "元" if target == "fen" and raw_key != "price_fen" else compact(target or "")
    common = unit or right_unit or left_unit or default

    def convert(value, suffix):
        factor = factors.get(suffix or common)
        if factor is None:
            return None
        n = Decimal(value) * factor
        if target == "fen":
            if n != n.to_integral_value() or n > 2**53 - 1:
                return None
            return int(n)
        return float(n)

    low = convert(left, left_unit)
    high = convert(right, right_unit) if right else low
    if low is None or high is None or high < low or (right and open_end):
        return None
    return low, None if open_end else high


# 仅在候选字段允许的枚举中匹配。多种材质或结构并列时保留原文。
_ENUM_TERMS = {
    "aluminum": ("铝",), "plastic": ("塑料", "塑胶"), "acrylic": ("亚克力",),
    "wood": ("木质", "实木"), "brass": ("黄铜",), "pc": ("聚碳酸酯",),
    "tray": ("船壳",), "leaf_spring": ("板簧",), "cherry": ("原厂",),
    "linear": ("线性",), "tactile": ("段落",), "clicky": ("有声段落", "点击轴"),
    "magnetic": ("磁轴", "磁性轴"), "low_profile": ("矮轴",),
}


def _connectivity(text: str, raw_key: str) -> str | None:
    # 先排除多版本选项，避免「单模和三模可选」被关键词命中。
    modes = set(re.findall(r"[单双三四]模", text))
    if len(modes) > 1 or re.search(r"可选|任选|二选一|或|[单双]/三模", text):
        return None
    if "三模" in modes or (raw_key == "三模" and text in ("支持", "有", "是")):
        return "tri_mode"
    if text in ("有线", "仅有线", "单模有线", "有线单模", "有线版", "纯有线"):
        return "wired_only"
    if "单模" in modes or "四模" in modes:
        return None

    parts = re.split(r"[,、/+;和与]", text)
    wired = "有线" in text or any(p in ("usb", "type-c", "usbtype-c") for p in parts)
    bluetooth = "蓝牙" in text
    # 「有线、无线、蓝牙」将无线单列为 2.4G，不能把「蓝牙无线」算作两个通道。
    radio = "2.4g" in text or (wired and bluetooth and "无线" in parts)
    if wired and radio and bluetooth:
        return "tri_mode"
    if "双模" in modes or sum((wired, radio, bluetooth)) == 2:
        return "dual_mode"
    if text in ("无线", "蓝牙", "2.4g", "2.4g无线"):
        return "wireless"
    return None


def _enum(key: str, definition: Field, text: str, raw_key: str) -> str | None:
    allowed = definition.enum_values
    for option in allowed:
        if compact(option) == text:
            return option
    if re.search(r"并非|不是|不支持|非|没有|无此", text):
        return None
    if key == "connectivity":
        return _connectivity(text, raw_key)
    if key == "switch_type" and text in ("有声段落", "有声段落轴"):
        return "clicky"
    matches = [value for value in allowed
               if re.search(rf"(?<![a-z]){re.escape(compact(value))}(?![a-z])", text)
               or any(term in text for term in _ENUM_TERMS.get(value, ()))]
    if (key == "mount_structure" and set(matches) == {"leaf_spring", "gasket"}
            and ("板簧gasket" in text or "gasket板簧" in text)):
        return "leaf_spring"
    return matches[0] if len(matches) == 1 else None


def _boolean(key: str, text: str, field: str) -> str | None:
    if key == "hotswap":
        if text in ("热插拔", "全键支持", "全键轴座热插拔", "轴座热插拔", "五脚热插拔",
                    "凯华热插拔", "凯华热插拔轴座", "全键热插拔", "全键位热插拔", "支持热插拔",
                    "支持三脚和五脚轴", "支持三脚五脚轴", "支持三脚五脚"):
            return "true"
        if text in ("非全键", "焊接", "不带热插拔", "不支持热插拔"):
            return "false"
        if field in ("轴座", "轴体安装方式"):
            return None
    if text in ("是", "有", "支持", "带", "true", "1", "全键", "静音", "静音轴",
                "有旋钮", "音量旋钮", "有屏幕", "有数字区", "有小键盘"):
        return "true"
    if text in ("否", "无", "不支持", "没有", "不带", "false", "0", "非静音", "不静音",
                "无旋钮", "无屏幕", "无数字区", "无小键盘"):
        return "false"
    return None


def raw_attribute(raw_key: str, value: str, unit: str = "") -> dict:
    return dict(raw_key=raw_key, value_raw=str(value), attr_tier="long_tail_raw",
                canonical_key=None, value_norm_num=None, value_norm_num_max=None,
                value_norm_str=None, unit=unit or None, asr_corrected=0)


class Normalizer:
    def __init__(self, db: sqlite3.Connection, category: str):
        self.category = category
        self.fields = load_schema(db, category)
        self.aliases = {compact(alias): key for key, f in self.fields.items()
                        for alias in (key, f.label_zh, *f.aliases)}

    def corrected(self, key: str, value: str) -> str:
        for before, after in self.fields[key].asr_fix_rules.items():
            if before.isascii() and before.isalpha():
                # 英文缩写可以紧邻中文，不能命中 PPPT、PPTX 或 gasket 的一部分。
                value = re.sub(rf"\b{re.escape(before)}\b", after, value, flags=re.ASCII | re.I)
            else:
                value = value.replace(before, after)
        return value

    def attribute(self, raw_key: str, value: str, unit: str = "", *,
                  lookup_key: str = "", price_clue: str = "") -> dict:
        """lookup_key 可去掉已拆出的配置前缀，审计字段仍用采集原名。"""
        raw = str(value)
        row = raw_attribute(raw_key, raw, unit)
        key = self.aliases.get(compact(lookup_key or raw_key))
        if not key or compact(raw) in ("", "未知", "不详", "待定", "未提及", "未说明", "n/a", "无数据"):
            return row
        definition = self.fields[key]
        cleaned = self.corrected(key, raw)
        text = compact(cleaned)
        if key == "layout_pct":
            text = text.removeprefix("标准")
        if definition.value_type in ("number", "range"):
            numbers = _numbers(definition.canonical_unit, text, compact(unit), raw_key, compact(price_clue))
            if numbers is None:
                return row
            row["value_norm_num"], row["value_norm_num_max"] = numbers
        else:
            if definition.value_type == "enum":
                result = _enum(key, definition, text, raw_key)
                if result not in definition.enum_values:
                    return row
            elif definition.value_type == "bool":
                result = _boolean(key, text, compact(lookup_key or raw_key))
            elif key == "switch_name":
                result = switch_name(cleaned) if raw_key in ("switch_name", "switch_name_norm") or "轴" in text else None
            else:
                result = cleaned.strip()
            if result is None:
                return row
            row["value_norm_str"] = result
        row.update(attr_tier="core_normalized", canonical_key=key, unit=definition.canonical_unit,
                   asr_corrected=int(raw != cleaned))
        return row

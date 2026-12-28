"""同一版转写中的数值和原词证据判定。只依赖文本与码点区间。"""

import re


EVIDENCE_PROMPT = (
    "取消/去掉/不限某条件必须输出 null（清除该条件），绝不能改写成相反枚举值。"
    "只输出每个字段在全文改口后的最终生效值，不要按时间顺序先输出已作废旧值。"
    "金额和其他数值只有约数（左右、上下、大概、大约、差不多、约、前后）而无明确上下限或区间时，"
    "跳过该数值，用 a 追问确切范围，保留其余明确条件。后续明确界限后不再追问。"
    "同一原词可推断多个字段，sharedHints 汇总这些映射。逐项输出所有无冲突的推断，每项单独一行，s 用 i。"
)


def shared_hints(text, fields):
    """只汇总本轮命中的多字段词例，保留 false 等有效推断值。"""
    groups = {}
    for name, spec in fields.items():
        for phrase, value in spec.hints.items():
            if phrase in text:
                groups.setdefault(phrase, {})[name] = value
    return {phrase: values for phrase, values in groups.items() if len(values) > 1}


_APPROX = re.compile(r"左右|上下|大概|大约|差不多|约|前后")
_PREFIX = r"不超|不要超|别超|最多|至多|至少|不低于|高于|低于|小于|大于|少于|多于|最高|最低|上限|下限"
_SUFFIX = r"以内|以下|以上|起|封顶|封底"
_BOUND = re.compile(rf"{_PREFIX}|{_SUFFIX}|[~～至到—–-]")
_CLAUSE = re.compile(r"[，,。；;！？!?、\n]|然后|不对|改成|改为|改到")
_NUMBER = re.compile(r"\d+(?:\.\d+)?|[零一二两三四五六七八九十百千万]+")
_PREVIOUS = re.compile(rf"{_SUFFIX}|左右|上下|前后")
_NEXT = re.compile(rf"{_PREFIX}|大概|大约|差不多|约")


def approximate(text: str, start: int, end: int) -> bool:
    """w 可能只含数字。向两边补齐单位、修饰词，遇到分句或相邻数值即止。"""
    if not _APPROX.search(text):
        return False
    left = _NUMBER.split(_CLAUSE.split(text[:start])[-1])
    right = _NUMBER.split(_CLAUSE.split(text[end:], maxsplit=1)[0], maxsplit=1)
    # ASR 可能省略逗号，如“500以内大概60克至少800DPI”。相邻数字各用自己的修饰词。
    prefix = _PREVIOUS.split(left[-1])[-1] if len(left) > 1 else left[-1]
    suffix = _NEXT.split(right[0], maxsplit=1)[0] if len(right) > 1 else right[0]
    context = re.sub(r"\s+", "", prefix + text[start:end] + suffix)
    return bool(_APPROX.search(context) and not _BOUND.search(context))


def numeric_hint(dimension: str) -> str:
    return f"请确认{dimension}的确切数值或范围。"


def resolved_hint(question: str, dimension: str, text: str, start: int) -> bool:
    """只消除同一维度的约数追问。模型自由措辞需同时有前文约数和维度名。"""
    return dimension in question and _APPROX.search(text, 0, start) is not None


def allows_update(previous: tuple[int, int], cleared: bool, start: int, end: int) -> bool:
    """同字段的显式证据只可向后推进。清除后必须另有一处独立的显式表达。"""
    return start >= previous[1] if cleared else end > previous[0]

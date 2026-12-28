import re
from dataclasses import replace

from backend.domain.semantic_evidence import approximate, numeric_hint
from backend.infrastructure.semantic_schema import LAYOUT_ALIASES, SCHEMA_REGISTRY

PREFERENCE = re.compile("(?P<quiet>安静|静音优先)|(?P<price>便宜|省钱|低价)")
WIRELESS_HINT = "请说明是“预算不限”还是“必须无线”。"
_COMPREHENSION = (
    r"没看懂|没听懂|看不懂|听不懂|不懂|啥意思|什么意思|是啥|介绍一下|讲讲|科普|解释"
)
QUESTION = re.compile(
    rf"是不是|是否|什么|为什么|怎么|区别|差别|意思|{_COMPREHENSION}|[吗呢][？?]?$"
)
_FOLLOW_UP = re.compile(
    rf"(?:我|请|帮我)?(?:[这那]个?)?是?(?:{_COMPREHENSION})(?:一下)?"
    r"(?:[这那]个?)?(?:意思)?[啊呀呢吗？?！!]*"
)
_FILTER_EDIT = re.compile(
    r"要|必须|改到|改成|改为|换成|预算|以内|以下|以上|不超过|至少|最低|最高|"
    r"取消|去掉|不用"
)
_VALUE = r"(?:\d{1,9}(?:\.\d+)?(?![\d.])|[零一二两三四五六七八九十百千]+)"
_SPEC = re.compile(
    r"(?P<reset>取消(?:一下)?(?:预算|最低|最高|下限|上限|配列)|预算不限)"
    r"|(?P<layout>TKL|全尺寸)"
    r"|(?:(最低|最高|下限|上限|预算|不超过|至少|不对|改到|改成|改为)(?:的?(?:改到|改成|改为|为|是))?)?"
    rf"(?<![\d.\-])({_VALUE})(元|块)?(?:[到至~～—–-]({_VALUE})[元块]?)?"
    r"(以内|以下|以上|起|颗|%|％|配列|键|左右|上下|前后)?",
    re.IGNORECASE,
)
_OPTION = re.compile(
    r"(取消(?:一下)?|去掉|不用|不限|不要|必须要?|一定要|要)?(无线|静音轴|(?:独立)?数字区)(不限)?"
    r"|仅有线|只要有线|纯有线"
)


def number(text):
    if text[0].isdecimal():
        return float(text) if "." in text else int(text)
    text = text.replace("两", "二")
    total = digit = 0
    unit = 1
    for char in text:
        if char in "十百千":
            unit = 10 ** "零十百千".index(char)
            total += (digit or 1) * unit
            digit = 0
        else:
            digit = digit * 10 + "零一二三四五六七八九".index(char)
    if total and unit > 10 and "零" not in text and digit < 10:
        digit *= unit // 10
    return total + digit


def preview_transcript(text, base, category, locked=()):
    criteria, hint, _ = rule_preview(text, base, category, locked)
    return criteria, hint


def filter_text(text):
    """等长遮住问句及其回指的术语，让规则匹配与模型证据沿用原文坐标。"""
    positions = [i for i, ch in enumerate(text) if not ch.isspace()]
    scan = "".join(text[i] for i in positions)
    segments = list(re.finditer(r"[^，,。；;？?]+[？?]?", scan))
    masked = list(text)
    for i, match in enumerate(segments):
        part = match[0]
        start, end = match.span()
        question = QUESTION.search(part)
        if question:
            # “预算500以内什么是TKL”保留前半句，“为什么要无线”中的“要”不算改口。
            if _FILTER_EDIT.search(part, 0, question.start()):
                start += question.start()
            # ASR 也可能在问句后漏掉停顿，只保留有明确改口或上下限的数值条件。
            for spec in _SPEC.finditer(part, question.end()):
                if _FILTER_EDIT.search(spec[0]):
                    end = match.start() + spec.start()
                    break
        elif (
            i + 1 == len(segments)
            or not _FOLLOW_UP.fullmatch(segments[i + 1][0])
            or _FILTER_EDIT.search(part)
            or part.endswith(("元", "块", "块钱", "颗"))
        ):
            continue
        left, right = positions[start], positions[end - 1] + 1
        masked[left:right] = " " * (right - left)
    return "".join(masked)


def rule_preview(text, base, category, locked=()):
    """返回条件、提示及各字段最后生效的原文码点区间，含显式撤销。"""
    return parse_filter_text(filter_text(text), base, category, locked)


def parse_filter_text(text, base, category, locked):
    # 只在匹配后解释数字，等长纠正 ASR 同音字，保留去空格前的坐标。
    positions = [i for i, ch in enumerate(text) if not ch.isspace()]
    scan = "".join(text[i] for i in positions)
    scan = scan.replace("预算无限", "预算不限").replace("必须无限", "必须无线")
    edits, spans, preferences = {}, {}, {}
    interval = None
    specs = SCHEMA_REGISTRY.get(category, {})
    pending = {}

    def span(match):
        return positions[start + match.start()], positions[start + match.end() - 1] + 1

    def record(field, value, match):
        if field in locked:
            return
        spec = specs.get(field)
        if spec and spec.kind in ("int", "number"):
            dimension = spec.dimension or spec.label
            if value is not None and approximate(part, *match.span()):
                pending[dimension] = numeric_hint(dimension)
                return
            pending.pop(dimension, None)
        edits[field] = value
        spans[field] = span(match)

    # 每次预览都会重放整轮转写。保留未解答的歧义，允许后续明确的口述消除提示。
    budget_hint = wireless_hint = None
    for segment in re.finditer("[^，,。；;]+", scan):
        part, start = segment[0], segment.start()
        if "预算无线" in part:
            wireless_hint = WIRELESS_HINT
            part = part.replace("预算无线", " " * 4)
        for m in _SPEC.finditer(part):
            reset, layout, prefix, first, unit, end, suffix = m.groups()
            if reset:
                if "预算" in reset:
                    budget_hint = wireless_hint = None
                    record("minFen", None, m)
                    record("maxFen", None, m)
                elif reset.endswith("配列"):
                    if category == "keyboard":
                        record("layout", None, m)
                else:
                    record(
                        "minFen" if reset.endswith(("最低", "下限")) else "maxFen",
                        None,
                        m,
                    )
                continue
            if layout:
                if category == "keyboard":
                    record("layout", LAYOUT_ALIASES[layout.upper()], m)
                continue
            num = number(first)
            if suffix == "颗":
                if "requiredQty" in specs and not re.search(
                    r"(?:每|一|1)包(?:装|含|有|是|为|：|:)?$", part[: m.start()]
                ):
                    record("requiredQty", num, m)
            elif suffix in ("%", "％", "配列", "键"):
                alias = str(num) + suffix.replace("％", "%")
                if category == "keyboard" and alias in LAYOUT_ALIASES:
                    record("layout", LAYOUT_ALIASES[alias], m)
            elif end:
                budget_hint = None
                interval = span(m)
                record("minFen", round(num * 100), m)
                record("maxFen", round(number(end) * 100), m)
            elif suffix in ("以上", "起") or prefix in ("最低", "下限", "至少"):
                budget_hint = None
                record("minFen", round(num * 100), m)
            elif prefix or suffix or unit or (
                first[0].isdigit() and approximate(part, *m.span())
            ):
                if (
                    edits.get("minFen", base.minFen) is not None
                    and edits.get("maxFen", base.maxFen) is not None
                    and prefix in ("改成", "改到", "改为")
                    and not suffix
                ):
                    budget_hint = "要改预算下限还是上限？"
                    continue
                budget_hint = None
                record("maxFen", round(num * 100), m)
        for m in _OPTION.finditer(part):
            action, name, unlimited = m.groups()
            clear = unlimited or action in ("取消", "取消一下", "去掉", "不用", "不限")
            value = None if clear else action != "不要"
            if name == "静音轴" and category in ("keyboard", "switch"):
                record("quiet", value, m)
            elif category == "keyboard" and name in ("数字区", "独立数字区"):
                record("numpad", value, m)
            elif category == "keyboard" and name in (None, "无线"):
                wireless_hint = None
                mode = "must" if name and value else "wired_only"
                record("wireless", None if clear else mode, m)
        for m in PREFERENCE.finditer(part):
            preferences[m.lastgroup] = span(m)
    if wireless_hint:
        return base, wireless_hint, {}
    # 区间只有两端仍同时生效时，才能将整段标成命中。
    if interval and spans.get("minFen") != spans.get("maxFen"):
        for field in ("minFen", "maxFen"):
            if spans.get(field) == interval:
                del spans[field]
    if preferences:
        single = len(preferences) == 1
        if "preference" not in locked:
            edits["preference"] = next(iter(preferences)) if single else None
            if single:
                spans["preference"] = next(iter(preferences.values()))
        if "equalPriorityGroups" not in locked:
            edits["equalPriorityGroups"] = [] if single else [["quiet", "price"]]
            if not single:
                first, last = sorted(preferences.values())
                spans["equalPriorityGroups"] = (first[0], last[1])
    try:
        return replace(base, **edits), budget_hint or next(iter(pending.values()), None), spans
    except ValueError:
        return base, "请核对预算区间或购买数量。", {}

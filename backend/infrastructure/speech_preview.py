import re
from dataclasses import replace

from backend.infrastructure.semantic_schema import LAYOUT_ALIASES

PREFERENCE = re.compile("(?P<quiet>安静|静音优先)|(?P<price>便宜|省钱|低价)")
WIRELESS_HINT = "请说明是“预算不限”还是“必须无线”。"
QUESTION = re.compile(r"是不是|是否|什么|为什么|怎么|区别|差别|解释|意思|吗[？?]?$")
_VALUE = r"(?:\d{1,9}(?:\.\d+)?(?![\d.])|[零一二两三四五六七八九十百千]+)"
_SPEC = re.compile(
    r"(?P<reset>取消(?:一下)?(?:预算|最低|最高|下限|上限|配列)|预算不限)"
    r"|(?P<layout>TKL|全尺寸)"
    r"|(?:(最低|最高|下限|上限|预算|不超过|至少|不对|改到|改成|改为)(?:的?(?:改到|改成|改为|为|是))?)?"
    rf"(?<![\d.\-])({_VALUE})(元|块)?(?:[到至~～-]({_VALUE})[元块]?)?"
    r"(以内|以下|以上|起|颗|%|％|配列|键|左右)?",
    re.IGNORECASE,
)
_OPTION = re.compile(
    r"(取消(?:一下)?|去掉|不用|不要|必须要?|一定要|要)?(无线|静音轴|(?:独立)?数字区)(不限)?"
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


def rule_preview(text, base, category, locked=()):
    """返回条件、提示及各字段最后生效的原文码点区间，含显式撤销。"""
    # 只在匹配后解释数字，等长纠正 ASR 同音字，保留去空格前的坐标。
    positions = [i for i, ch in enumerate(text) if not ch.isspace()]
    scan = "".join(text[i] for i in positions)
    scan = scan.replace("预算无限", "预算不限").replace("必须无限", "必须无线")
    edits, spans, preferences = {}, {}, {}
    interval = None

    def span(match):
        return positions[start + match.start()], positions[start + match.end() - 1] + 1

    def record(field, value, match):
        if field not in locked:
            edits[field] = value
            spans[field] = span(match)

    # 每次预览都会重放整轮转写。保留未解答的歧义，允许后续明确的口述消除提示。
    budget_hint = wireless_hint = None
    for segment in re.finditer("[^，,。；;]+", scan):
        part, start = segment[0], segment.start()
        if QUESTION.search(part) and not re.search(
            r"(?:预算|改到|改成|改为|以内|以下|以上|不超过|至少|最低|最高)", part
        ):
            continue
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
            if suffix == "左右":
                budget_hint = "请说明明确的预算区间。"
            elif suffix == "颗":
                if category == "switch" and not re.search(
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
            elif prefix or suffix in ("以内", "以下") or unit:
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
            clear = unlimited or action in ("取消", "取消一下", "去掉", "不用")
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
        return replace(base, **edits), budget_hint, spans
    except ValueError:
        return base, "请核对预算区间或购买数量。", {}

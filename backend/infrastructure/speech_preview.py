import re
from dataclasses import replace


def number(match):
    text = match[0].replace("两", "二")
    total = digit = 0
    unit = 1
    for char in text:
        if char in "十百千":
            unit = 10 ** "零十百千".index(char)
            total += (digit or 1) * unit
            digit = 0
        else:
            digit = digit * 10 + "零一二三四五六七八九".index(char)
    return str(
        total
        + (digit * unit // 10 if total and unit > 10 and "零" not in text else digit)
    )


def preview_transcript(text, base, category, locked=()):
    text = re.sub("[零一二两三四五六七八九十百千]+", number, text.replace(" ", ""))
    edits = {}
    if re.search(r"\d+左右", text):
        return base, "请说明明确的预算区间。"
    for part in re.split("[，,。；]", text):
        if "预算不限" in part or "取消预算" in part:
            edits.update(minFen=None, maxFen=None)
        if re.search("取消(最低|下限)", part):
            edits["minFen"] = None
        if re.search("取消(最高|上限)", part):
            edits["maxFen"] = None
        for m in re.finditer(
            r"(?:(最低|最高|下限|上限|预算|不超过|至少|不对|改到|改成|改为)(?:改到|改成|为|是)?)?(\d+)元?(?:(?:到|至|-)(\d+)元?)?(以内|以下|以上|起|颗|%)?",
            part,
        ):
            prefix, num, end, suffix = m.groups()
            if suffix == "颗" and category == "switch":
                edits["requiredQty"] = int(num)
            elif suffix == "%" and category == "keyboard":
                edits["layout"] = num + "%"
            elif end:
                edits.update(minFen=int(num) * 100, maxFen=int(end) * 100)
            elif suffix in ("以上", "起") or prefix in ("最低", "下限", "至少"):
                edits["minFen"] = int(num) * 100
            elif prefix or suffix in ("以内", "以下") or m[0].endswith("元"):
                if (
                    base.minFen != None
                    and base.maxFen != None
                    and prefix in ("改成", "改到", "改为")
                    and not suffix
                ):
                    return base, "要改预算下限还是上限？"
                edits["maxFen"] = int(num) * 100
        if category == "keyboard":
            if "无线" in part:
                edits["wireless"] = (
                    None
                    if re.search("取消无线|无线不限|去掉无线|不用无线", part)
                    else "must"
                )
            if "仅有线" in part or "只要有线" in part:
                edits["wireless"] = "wired_only"
            if "数字区" in part:
                edits["numpad"] = (
                    None if "取消数字区" in part else "不要数字区" not in part
                )
            if "TKL" in part.upper():
                edits["layout"] = "TKL"
            if "取消配列" in part:
                edits["layout"] = None
        if "静音轴" in part:
            edits["quiet"] = None if "取消静音轴" in part else True
    prefs = [
        p
        for p, words in [("quiet", "安静|静音优先"), ("price", "便宜|省钱|低价")]
        if re.search(words, text)
    ]
    if prefs:
        edits.update(
            preference=prefs[0] if len(prefs) == 1 else None,
            equalPriorityGroups=[prefs] if len(prefs) == 2 else [],
        )
    try:
        return replace(
            base, **{k: v for k, v in edits.items() if k not in locked}
        ), None
    except ValueError:
        return base, "请核对预算区间或购买数量。"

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
    # 在数字归一化前消除口语插词，防止“一下”变成“1下”。
    text = text.replace(" ", "").replace("取消一下", "取消")
    text = re.sub("[零一二两三四五六七八九十百千]+", number, text)
    # 百炼会把口述区间写成波浪号，把“预算不限”转成“预算无限”。
    text = text.replace("预算无限", "预算不限").replace("必须无限", "必须无线")
    text = re.sub(r"(?<=\d)[~～](?=\d)", "到", text)
    edits = {}
    # 每次预览都会重放整轮转写。保留未解答的歧义，允许后续明确的口述消除提示。
    budget_hint = wireless_hint = None
    for part in re.split("[，,。；]", text):
        if re.search(r"(?:是不是|是否|什么|为什么|怎么|区别)", part) and not re.search(
            r"(?:预算|改到|改成|改为|以内|以下|以上|不超过|至少|最低|最高)", part
        ):
            continue
        if "预算无线" in part:
            wireless_hint = "请说明是“预算不限”还是“必须无线”。"
            part = part.replace("预算无线", "")
        if "预算不限" in part or "取消预算" in part:
            budget_hint = wireless_hint = None
            edits.update(minFen=None, maxFen=None)
        if re.search("取消(最低|下限)", part):
            edits["minFen"] = None
        if re.search("取消(最高|上限)", part):
            edits["maxFen"] = None
        for m in re.finditer(
            r"(?:(最低|最高|下限|上限|预算|不超过|至少|不对|改到|改成|改为)(?:的?(?:改到|改成|改为|为|是))?)?"
            r"(\d+)元?(?:(?:到|至|-)(\d+)元?)?(以内|以下|以上|起|颗|%|左右)?",
            part,
        ):
            prefix, num, end, suffix = m.groups()
            if suffix == "左右":
                budget_hint = "请说明明确的预算区间。"
            elif suffix == "颗" and category == "switch":
                if not part[:m.start()].endswith(("每包", "1包")):
                    edits["requiredQty"] = int(num)
            elif suffix == "%" and category == "keyboard":
                edits["layout"] = num + "%"
            elif end:
                budget_hint = None
                edits.update(minFen=int(num) * 100, maxFen=int(end) * 100)
            elif suffix in ("以上", "起") or prefix in ("最低", "下限", "至少"):
                budget_hint = None
                edits["minFen"] = int(num) * 100
            elif prefix or suffix in ("以内", "以下") or m[0].endswith("元"):
                if (
                    edits.get("minFen", base.minFen) is not None
                    and edits.get("maxFen", base.maxFen) is not None
                    and prefix in ("改成", "改到", "改为")
                    and not suffix
                ):
                    budget_hint = "要改预算下限还是上限？"
                    continue
                budget_hint = None
                edits["maxFen"] = int(num) * 100
        if category == "keyboard":
            if "无线" in part:
                wireless_hint = None
                edits["wireless"] = (
                    None
                    if re.search("取消无线|无线不限|去掉无线|不用无线", part)
                    else "must"
                )
            if re.search("仅有线|只要有线|纯有线|不要无线", part):
                wireless_hint = None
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
    if budget_hint or wireless_hint:
        return base, budget_hint or wireless_hint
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

"""仅在派发边界复核通过后，从本轮结构化工具事实生成导购文字。"""

from backend.domain.catalog import difference

from .guard import VerificationError


def yuan(fen):
    whole, cents = divmod(fen, 100)
    return f"{whole}.{cents:02d} 元" if cents else f"{whole} 元"


def describe(row):
    price = row["subtotalFen"]
    return f"{row['name']}（{row['versionId']}）参考小计" + (
        yuan(price) if price is not None else "待核价"
    )


def enrich_summary(text, blackboard):
    """零命中仅提出备选条件。对同一冲突只提示一次，不能由模型省略。"""
    if blackboard is None:
        return text
    options = [
        f"{item.label}（{item.matchCount} 款）"
        for item in blackboard.relaxationOptions[:3]
        if item.matchCount > 0
    ]
    if options:
        suggestion = "可尝试" + "、".join(options) + "，尚未修改筛选条件。"
        if suggestion not in text:
            text += suggestion
    for conflict in blackboard.conflicts:
        resolution = conflict.resolution.rstrip("。")
        if resolution and resolution not in text:
            text += resolution + "。"
    return text


def summarize(guard, delivery, baseline, blackboard=None):
    return enrich_summary(_verified_summary(guard, delivery, baseline), blackboard)


def _verified_summary(guard, delivery, baseline):
    items = delivery["items"]
    rows = items + ([delivery["alternative"]] if delivery.get("alternative") else [])
    if baseline:
        rows.append(baseline)
    guard.verify([row["versionId"] for row in rows], [])
    if (
        any(row not in guard.facts for row in rows)
        or delivery["catalogRevision"] != guard.revision
    ):
        raise VerificationError("商品事实或快照与本轮工具结果不一致")
    if delivery["difference"] != difference(items):
        raise VerificationError("价差或声级差与同版证据不一致")
    if not items:
        if delivery["status"] != "empty":
            raise VerificationError("候选为空但查询未确认无匹配")
        return "没有符合全部条件的版本，可以放宽一项条件再查。"
    first = items[0]
    if baseline and baseline["quiet"] and first["quiet"] is not True:
        gap = difference([baseline, first])
        delivery["confirm"] = dict(
            old=baseline["name"],
            new=first["name"],
            difference=gap,
            newQuiet=first["quiet"],
        )
        guard.pending_switch = True
        cost = "价差待核实"
        if gap["priceFen"] is not None:
            cost = (
                "可省" if first["subtotalFen"] < baseline["subtotalFen"] else "价差为"
            ) + yuan(gap["priceFen"])
        sound = "普通轴" if first["quiet"] is False else "静音属性未核实的轴体"
        return f"从{baseline['name']}换到{first['name']}，{cost}，但会从静音轴换为{sound}。确认前保留原方案。"
    if len(items) == 1:
        return f"本次核对到一款，{describe(first)}。"
    second = items[1]
    gap = delivery["difference"]
    prefix = (
        "安静与低价同等重要，可以并排看这两款"
        if delivery["criteria"].get("equalPriorityGroups")
        else "可以对比这两款"
    )
    price = "暂时无法比较价格"
    if gap["priceFen"] is not None:
        cheaper = min(items, key=lambda v: v["subtotalFen"])
        price = (
            f"{cheaper['name']}便宜{yuan(gap['priceFen'])}"
            if gap["priceFen"]
            else "两款同价"
        )
    sound = "缺少同条件实测，无法比较声级"
    if gap["dba"] is not None:
        quieter = min(items, key=lambda v: v["dba"])
        sound = (
            f"同条件下{quieter['name']}的声级低 {gap['dba']} dBA"
            if gap["dba"]
            else "同条件实测声级相同"
        )
    return f"{prefix}，{describe(first)}，{describe(second)}。{price}，{sound}。"

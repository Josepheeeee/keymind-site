"""在同一目录和排除范围内只读试算放宽方案。每个方案只改一个硬条件。"""

import asyncio
from dataclasses import asdict, replace

from backend.domain.catalog import SearchCriteria
from backend.domain.contracts import RelaxationOption

from .query import recommend


_LABELS = {
    "minFen": "预算下限", "maxFen": "预算上限", "wireless": "无线连接",
    "numpad": "数字区", "quiet": "静音轴", "layout": "配列", "colors": "色系",
    "material": "键帽材质", "switchType": "轴体类型", "caseMaterial": "外壳材质",
    "mountStructure": "安装结构", "connectivity": "连接模式",
    "hasKnob": "旋钮", "hasScreen": "屏幕",
}


def _probes(criteria, locked):
    # 严格按分计算。若两个步长相同只试一次，同命中数优先较小的预算变动。
    limit = criteria.maxFen
    if limit is not None and "maxFen" not in locked:
        steps = {limit + 10000: "增加 100 元", (limit * 11 + 9) // 10: "增加 10%"}
        for amount, step in sorted(steps.items()):
            if limit < amount <= 100_000_000:
                yuan, fen = divmod(amount, 100)
                price = f"{yuan}.{fen:02d}" if fen else str(yuan)
                yield "maxFen", f"预算上限{step}至 {price} 元", replace(criteria, maxFen=amount)
    # 采购颗数决定小计，排序偏好不影响命中，均不作为可撤销条件。
    defaults = SearchCriteria()
    for key, label in _LABELS.items():
        empty = getattr(defaults, key)
        if key not in locked and getattr(criteria, key) != empty:
            yield key, f"取消{label}限制", replace(criteria, **{key: empty})


def _check(deadline, cancelled):
    if cancelled and cancelled():
        raise asyncio.CancelledError
    if deadline and deadline.is_expired():
        raise TimeoutError("放宽试算已超时")


async def _count(catalog, category, candidate, **options):
    if hasattr(catalog, "count_matches"):
        # V3 只查离线索引，不发起向量或重排请求，不加载商品详情。
        return await asyncio.to_thread(catalog.count_matches, category, candidate, **options)
    return (await recommend(catalog, category, candidate, **options))["total"]


def _json_criteria(candidate: SearchCriteria) -> dict:
    def norm(value):
        if isinstance(value, tuple):
            return [norm(item) for item in value]
        if isinstance(value, list):
            return [norm(item) for item in value]
        if isinstance(value, dict):
            return {k: norm(v) for k, v in value.items()}
        return value

    return norm(asdict(candidate))


async def probe_relaxations(catalog, category, criteria: SearchCriteria, *, excluded_ids=(),
                            deadline=None, cancelled=None, locked=(), query="", total=0
                            ) -> list[RelaxationOption]:
    if total != 0:
        return []
    options = []
    excluded = tuple(excluded_ids)
    for key, label, candidate in _probes(criteria, locked):
        _check(deadline, cancelled)
        count = await _count(catalog, category, candidate, query=query,
                             excluded_ids=excluded, cancelled=cancelled, deadline=deadline)
        _check(deadline, cancelled)
        if count > 0:
            options.append(RelaxationOption(
                dimension=key, label=label, relaxedCriteria=_json_criteria(candidate),
                matchCount=count, deltaSummary=f"{label}可匹配 {count} 款",
            ))
    return sorted(options, key=lambda option: -option.matchCount)[:3]

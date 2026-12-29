"""目录协议适配。核价、硬条件、排序、差值均由现有目录和领域函数处理。"""

import asyncio
import json
from dataclasses import replace

from pydantic import TypeAdapter, ValidationError

from backend.application.guard import Fact
from backend.domain.catalog import SearchCriteria, difference
from backend.infrastructure.semantic_schema import all_field_names


_CRITERIA = TypeAdapter(SearchCriteria)
_CORE_SPECS = {
    "switchType": "switch_type",
    "caseMaterial": "case_material",
    "mountStructure": "mount_structure",
}


class InvalidArguments(ValueError):
    """仅使用可向调用方公开的诊断，不回显用户输入。"""


def _criteria(category, changes, v3):
    if not changes.keys() <= set(all_field_names(category, v3=v3)):
        raise InvalidArguments("当前目录或品类不支持该条件")
    try:
        return _CRITERIA.validate_json(json.dumps(changes), strict=True)
    except ValidationError as exc:
        raise InvalidArguments("筛选条件无效，金额须为非负整数分，区间与数量须合法") from exc


def _excluded(item, exclusions):
    # Wave 0 的排除项独立于 SearchCriteria。只核对返回的事实，未知值无法证明已经避开。
    for exclusion in exclusions:
        field = exclusion["field"]
        if field in _CORE_SPECS:
            value = item.get("coreSpecs", {}).get(_CORE_SPECS[field], {}).get("value")
        else:
            value = item.get("colorFamily" if field == "color" else field)
        if value is None or str(value).casefold() == exclusion["value"].strip().casefold():
            return True
    return False


async def _verified_page(browse, page, exclusions):
    """保留目录顺序，仅暂存请求页。未知匹配可能在偏好排序后出现在任意一页。"""
    first = await browse(1)
    width = len(first["items"])
    if not width:
        return first
    start = (page - 1) * width
    items, total = [], 0
    for offset in range(0, first["total"], width):
        batch = await browse(offset // width + 1) if offset else first
        for item in batch["items"]:
            if item.get("matchTier") == "lenient_unknown" or item["priceFen"] is None:
                continue
            if _excluded(item, exclusions):
                continue
            if start <= total < start + width:
                items.append(item)
            total += 1
    return dict(first, items=items, total=total, status="ok" if total else "empty",
                difference=difference(items[:2]))


def _requires_v3_review(catalog, changes):
    # 仅排序或清空条件且全库均有标价时，不必重复执行 V3 召回。
    return any(
        key not in ("preference", "equalPriorityGroups") and value is not None and value != []
        for key, value in changes.items()
    ) or any(getattr(v, "price", None) is None for v in catalog.by_id.values())


async def search(catalog, v3, category, changes, semanticQuery="", negativeExclusions=None, page=1):
    criteria = _criteria(category, changes, v3)
    exclusions = negativeExclusions or []
    if any(not row["value"].strip() for row in exclusions):
        raise InvalidArguments("排除项不能为空")

    lenient_catalog = v3 or getattr(catalog, "catalog_mode", None) == "v3"
    if not lenient_catalog and criteria.minFen is None and criteria.maxFen is None:
        # 普通总览允许待核价。用目录自身的非负预算区间要求搜索结果具备有效报价。
        criteria = replace(criteria, minFen=0)

    async def browse(number):
        return await asyncio.to_thread(catalog.browse, category, criteria, page=number, query=semanticQuery)

    if exclusions or (lenient_catalog and _requires_v3_review(catalog, changes)):
        result = await _verified_page(browse, page, exclusions)
    else:
        result = await browse(page)
    for item in result["items"]:
        fact = Fact.model_validate(item)
        if fact.subtotalFen is None or fact.priceFen is None:
            raise ValueError("目录未返回整数分报价")
    return {key: result[key] for key in ("status", "catalogRevision", "total", "items", "difference")}


async def compare(catalog, v3, versionIds, criteria=None):
    left, right = (catalog.by_id.get(key) for key in versionIds)
    if left is None or right is None:
        raise InvalidArguments("版本不存在或已下架")
    if left.category != right.category:
        raise InvalidArguments("仅支持同品类版本对比")
    validated = _criteria(left.category, criteria or {}, v3)
    result = await asyncio.to_thread(catalog.compare_versions, *versionIds, validated)
    for item in result["items"]:
        Fact.model_validate(item)
    return result

"""零匹配试算独立限时，保留原查询与手动锁。"""

import asyncio
from functools import partial

from backend.application.relaxation import probe_relaxations
from backend.domain.contracts import TurnDeadline


class _BrowseCounts:
    """旧目录用与页面相同的检索口径，复用试算器的工作线程隔离同步查询。"""

    def __init__(self, catalog):
        self.catalog = catalog

    def count_matches(self, category, criteria, *, query, **_):
        return self.catalog.browse(category, criteria, 1, query)["total"]


_PROBE_BUDGET_S = 0.8


async def attach_options(catalog, request, criteria, result):
    if result.get("total") != 0 or not getattr(request, "isFinal", True):
        return
    probe = getattr(catalog, "probe_relaxations", None)
    if probe is None:
        if not hasattr(catalog, "count_matches"):
            if request.category != "keyboard":
                return
            catalog = _BrowseCounts(catalog)
        probe = partial(probe_relaxations, catalog)
    result["relaxationOptions"] = []
    try:
        async with asyncio.timeout(_PROBE_BUDGET_S):
            options = await probe(
                request.category, criteria, query=request.query,
                locked=getattr(request, "locked", ()), deadline=TurnDeadline.from_budget(_PROBE_BUDGET_S),
            )
            result["relaxationOptions"] = [item.model_dump(mode="json") for item in options]
    except Exception:
        pass

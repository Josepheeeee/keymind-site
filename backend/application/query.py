"""QueryAgent 与确定性直查共用同一组目录操作。"""
import asyncio
from dataclasses import asdict

from pydantic import TypeAdapter

from backend.domain.catalog import SearchCriteria
from backend.domain.contracts import QueryTask
from backend.infrastructure.semantic_schema import V3_KEYBOARD_FIELDS, all_field_names

from .context import compact_json
from .guard import VerificationError
from .memory import excluded_ids

_CRITERIA = TypeAdapter(SearchCriteria)


def merge_criteria(page, changes):
    if not changes.keys() <= set(all_field_names(page.category)):
        raise ValueError("筛选字段不适用于当前品类")
    delta = {k: v for k, v in changes.items() if k not in page.locked}
    return _CRITERIA.validate_json(compact_json({**asdict(page.criteria), **delta}), strict=True)


def _legacy_unsupported(criteria):
    return any(getattr(criteria, key) is not None for key in V3_KEYBOARD_FIELDS)


async def recommend(catalog, category, criteria, *, query="", excluded_ids=(),
                    cancelled=None, deadline=None):
    if cancelled and cancelled():
        raise asyncio.CancelledError()
    if deadline and deadline.is_expired():
        raise TimeoutError()
    if hasattr(catalog, "arecommend"):
        return await catalog.arecommend(category, criteria, query=query, excluded_ids=excluded_ids,
                                        cancelled=cancelled, deadline=deadline)
    # 旧目录缺少 V3 硬条件的证据，不能交给忽略这些字段的旧过滤器。
    if _legacy_unsupported(criteria):
        excluded_ids = catalog.by_id.keys()
    if query:
        res = catalog._search(category, criteria, 1, True, excluded_ids, query=query)
        if res["total"] > 0 or any(c.isascii() and c.isalnum() for c in query):
            return res
    if excluded_ids:
        return catalog.find_alternative(category, criteria, excluded_ids)
    return catalog.recommend(category, criteria)


async def candidate_pool(ctx):
    page, catalog = ctx.page, ctx.catalog
    criteria = page.criteria
    blocked = excluded_ids(catalog, ctx.ledger)
    if hasattr(catalog, "candidates"):
        return await asyncio.to_thread(catalog.candidates, page.category, criteria,
                                       excluded_ids=blocked, deadline=ctx.deadline,
                                       cancelled=ctx.cancelled)
    rows = []
    if not _legacy_unsupported(criteria):
        for key, v in catalog.by_id.items():
            if key not in blocked and v.category == page.category:
                amount = v.quote(criteria.requiredQty)["subtotalFen"]
                if not v.exclude(criteria, amount, True):
                    rows.append(dict(subtotalFen=amount, layout=v.layout,
                                     wireless=v.wireless, quiet=v.quiet))
    return rows


class CatalogTools:
    def __init__(self, ctx, task: QueryTask):
        self.ctx, self.task = ctx, task
        self.results = []
        self.fixed = ctx.page.visibleIds

    def tools(self):
        tools = [self.catalog_search]
        if self.fixed:
            tools.extend([self.get_versions, self.find_alternative])
        if len(self.fixed) == 2:
            tools.append(self.compare_versions)
        return tools

    async def catalog_search(self, changes: dict, semanticQuery: str = "", negativeExclusions: list | None = None):
        """按增量条件查全库，单位为整数分。明确排除项单独传递。"""
        task = QueryTask(criteriaDelta={**changes, **self.task.criteriaDelta},
                         semanticQuery=self.task.semanticQuery or semanticQuery,
                         negativeExclusions=[*self.task.negativeExclusions, *(negativeExclusions or [])],
                         excludeIds=self.task.excludeIds)
        return await self.lookup(task)

    async def compare_versions(self):
        """核验并对比页面固定两款。"""
        return await self.lookup(self.task.model_copy(update={"mode": "compare"}))

    async def get_versions(self):
        """读取页面可见版本。"""
        return await self.lookup(self.task.model_copy(update={"mode": "versions"}))

    async def find_alternative(self):
        """排除原有两款查同类备选。"""
        return await self.lookup(self.task.model_copy(update={"mode": "alternative"}))

    async def lookup(self, task):
        ctx, fixed = self.ctx, self.fixed
        page, catalog = ctx.page, ctx.catalog
        ctx.guard.current()
        criteria = merge_criteria(page, task.criteriaDelta)
        blocked = excluded_ids(catalog, ctx.ledger, task.negativeExclusions).union(task.excludeIds)
        if task.mode in ("compare", "versions"):
            if not fixed or any(k not in catalog.by_id for k in fixed):
                raise ValueError("版本已失效")
            data = (catalog.compare_versions(*fixed, criteria) if task.mode == "compare"
                    else catalog.get_versions(fixed, criteria))
            data.update(total=len(fixed), checked=len(fixed), excluded={})
        else:
            if task.mode == "alternative":
                blocked.update(fixed)
            data = await recommend(catalog, page.category, criteria, query=task.semanticQuery,
                                   excluded_ids=blocked, deadline=ctx.deadline, cancelled=ctx.cancelled)
        rows = data["items"] + ([data["alternative"]] if data.get("alternative") else [])
        if any(v.get("category") != page.category for v in rows):
            raise VerificationError("候选品类不一致")
        payload = dict(status=data["status"], items=rows, total=data["total"])
        if ctx.confirmation:
            if not rows or rows[0]["versionId"] != ctx.confirmation.payload.get("versionId"):
                raise VerificationError("重新查库后候选已改变，请重新确认")
        elif fixed and task.mode in ("search", "alternative"):
            old = catalog.by_id.get(fixed[0])
            if old and old.category == page.category:
                payload["baseline"] = old.present(criteria)
        self.results.append((task, criteria, data, payload, blocked))
        return ctx.chunk(payload)

    async def verified(self, selected):
        g = self.ctx.guard
        if "QueryAgent" in g.failed or selected.refs or not self.results:
            raise VerificationError("查询工具未成功调用或跨角色引用")
        for task, criteria, data, payload, blocked in reversed(self.results):
            if [r["versionId"] for r in payload["items"]] == selected.versionIds:
                break
        else:
            raise VerificationError("商品编号或顺序不一致")
        if task.mode == "compare":
            if (any(word in task.reason for word in ("备选", "替代", "其他款"))
                    and not any(t.mode == "alternative" for t, *_ in self.results)):
                await self.ctx.invoke("QueryAgent", self.find_alternative, {})
            alt = next((d["items"] for t, _, d, _, _ in self.results if t.mode == "alternative"), [])
            data["alternative"] = alt[0] if alt else None
            if alt:
                g.verify([alt[0]["versionId"]], [])
        data["criteria"] = asdict(criteria)
        self.ctx.query_result = task, criteria, blocked
        return payload, data

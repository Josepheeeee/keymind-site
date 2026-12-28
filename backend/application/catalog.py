from collections import Counter

from backend.domain.catalog import SearchCriteria, difference, rank

CATEGORY_LABELS = {"keyboard": "键盘", "keycap": "键帽", "switch": "轴体"}


def category_label(category: str) -> str:
    return CATEGORY_LABELS.get(category, category)


def _search_key(text):
    return "".join(text.casefold().split())


class CatalogQueryUseCase:
    def __init__(self, revision, versions):
        self.revision = revision
        self.by_id = {v.versionId: v for v in versions}
        if not self.by_id or len(self.by_id) != len(versions):
            raise ValueError("目录为空或编号重复")

    def _search(self, category, c, page, formal, excluded=(), *, query=""):
        rows = []
        reasons = Counter()
        term = _search_key(query)
        for v in self.by_id.values():
            if v.category != category or v.versionId in excluded:
                continue
            if (
                term
                and term not in _search_key(v.versionId)
                and term not in _search_key(v.name)
            ):
                reasons["名称或编号不符"] += 1
                continue
            p = v.quote(c.requiredQty)["subtotalFen"]
            reason = v.exclude(c, p, formal)
            if reason:
                reasons[reason] += 1
            else:
                rows.append((v, p))
        ordered = rank(rows, c)
        start = (page - 1) * 12
        items = [
            v.present(c) for v, _ in ordered[start : start + (3 if formal else 12)]
        ]
        return dict(
            status="ok" if rows else "empty",
            catalogRevision=self.revision,
            total=len(rows),
            checked=len(rows) + sum(reasons.values()),
            excluded=dict(reasons),
            items=items[:2] if formal else items,
            alternative=items[2] if formal and len(items) > 2 else None,
            difference=difference(items[:2]),
        )

    def browse(self, category, criteria, page=1, query=""):
        result = self._search(category, criteria, page, False, query=query)
        result["catalogSize"] = result["checked"]
        return result

    def recommend(self, category, criteria):
        return self._search(category, criteria, 1, True)

    def find_alternative(self, category, criteria, excluded_ids):
        return self._search(category, criteria, 1, True, excluded_ids)

    def get_versions(self, ids, c=SearchCriteria()):
        items = [
            self.by_id[k].present(c)
            if k in self.by_id
            else dict(versionId=k, name="已下架", reason="已下架", subtotalFen=None)
            for k in ids
        ]
        if len({r.get("category") for r in items if r.get("category")}) > 1:
            raise ValueError("仅支持同品类对比")
        return dict(
            status="ok",
            catalogRevision=self.revision,
            items=items,
            difference=difference(items),
        )

    def compare_versions(self, left_id, right_id, c=SearchCriteria()):
        return self.get_versions([left_id, right_id], c)

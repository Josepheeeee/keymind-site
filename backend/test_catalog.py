import unittest
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from backend.application.catalog import CatalogQueryUseCase
from backend.domain.catalog import OfficialOffer, SearchCriteria, Version
from backend.presentation.api import create


def product(key, price, **kwargs):
    return Version(key, "keyboard", key, (OfficialOffer("website", price),), **kwargs)


def query(*items):
    return CatalogQueryUseCase("test", items)


class Rules(unittest.TestCase):
    def test_browse_query_and_counts(self):
        catalog = query(
            replace(product("K01", 40000, wireless=True), name="KeyMind 雾白 75"),
            replace(product("K02", 30000, wireless=False), name="KeyMind 雾白 75"),
            replace(product("K03", 35000, wireless=True), name="暮蓝 98"),
            replace(product("C01", 8000), category="keycap", name="雾白"),
        )
        c = SearchCriteria(wireless="must")
        for text, expected in [
            ("  k 0 1 ", ["K01"]),
            ("MIND 雾 白7", ["K01"]),
            ("蓝98", ["K03"]),
            ("  ", ["K01", "K03"]),
            ("K02", []),
            ("不存在", []),
        ]:
            with self.subTest(text=text):
                r = catalog.browse("keyboard", c, query=text)
                self.assertEqual([v["versionId"] for v in r["items"]], expected)
                self.assertEqual((r["catalogSize"], r["checked"]), (3, 3))
                self.assertEqual(r["total"], len(expected))
                self.assertEqual(sum(r["excluded"].values()), 3 - r["total"])
                self.assertEqual(r["status"], "ok" if expected else "empty")

    def test_preview_and_browse_paginate_same_filtered_catalog(self):
        catalog = query(
            product("Other", 39000),
            product("K99", 51000),
            *(product(f"K{i:02}", 40000) for i in range(1, 14)),
        )
        c = SearchCriteria(maxFen=50000)

        def preview(text, criteria, category, locked):
            self.assertEqual(text, "五百以内")
            return c, "预算已识别"

        app = create(catalog, None, None, preview, None, Path(__file__))
        meta = dict(
            requestId="request",
            criteriaRevision=2,
            viewActionRevision=3,
        )
        with TestClient(app) as client:
            default = client.post(
                "/api/v1/catalog/preview",
                json=dict(**meta, category="keyboard", transcript="五百以内"),
            ).json()
            self.assertEqual(len(default["items"]), 12)
            self.assertEqual(default["total"], 14)
            for route, extra in [
                ("preview", dict(transcript="五百以内")),
                ("browse", dict(criteria={"maxFen": 50000})),
            ]:
                for page, expected in [(1, range(1, 13)), (2, [13])]:
                    body = dict(
                        **meta, **extra, category="keyboard", page=page, query="k"
                    )
                    response = client.post(f"/api/v1/catalog/{route}", json=body)
                    self.assertEqual(response.status_code, 200)
                    r = response.json()
                    self.assertEqual({k: r[k] for k in meta}, meta)
                    self.assertNotIn("mode", r)
                    self.assertEqual(
                        (r["catalogSize"], r["checked"], r["total"]), (15, 15, 13)
                    )
                    self.assertEqual(
                        [v["versionId"] for v in r["items"]],
                        [f"K{i:02}" for i in expected],
                    )
                    if route == "preview":
                        self.assertEqual(r["criteria"]["maxFen"], 50000)
                        self.assertEqual(r["hint"], "预算已识别")
        result = catalog.recommend("keyboard", c)
        self.assertEqual([v["versionId"] for v in result["items"]], ["Other", "K01"])
        self.assertEqual(result["alternative"]["versionId"], "K02")

    def test_feedback_requires_known_version(self):
        saved = []

        def save(*args):
            saved.append(args)
            return {"status": "pending"}

        app = create(
            query(product("K01", 40000)), None, None, None, save, Path(__file__)
        )
        data = dict(
            requestId="test", submissionId="one", kind="missing", detail="缺录音"
        )
        with TestClient(app) as client:
            for version, code in [("K01", 200), ("K99", 403)]:
                response = client.post(
                    "/api/v1/feedback", json=dict(data, versionId=version)
                )
                self.assertEqual(response.status_code, code)
        self.assertEqual(saved, [("one", "K01", "missing", "缺录音")])

    def test_official(self):
        site = OfficialOffer("website", 49900)
        store = OfficialOffer("flagship", 47900)
        v = Version("a", "keyboard", "a", (store, site))
        self.assertEqual(v.quote(1)["subtotalFen"], 49900)
        self.assertIsNone(replace(v, offers=(store,)).quote(1)["subtotalFen"])
        self.assertEqual(
            replace(v, offers=(store,), siteAbsent=True).quote(1)["subtotalFen"], 47900
        )
        self.assertIsNone(
            replace(v, offers=(store, replace(site, available=False))).quote(1)[
                "subtotalFen"
            ]
        )
        self.assertEqual(
            query(v).recommend("keyboard", SearchCriteria(minFen=49900, maxFen=49900))[
                "total"
            ],
            1,
        )

    def test_pack(self):
        a, b = [
            replace(product(k, p), category="switch", packSize=n)
            for k, p, n in [("a", 3000, 10), ("b", 7000, 35)]
        ]
        self.assertEqual(a.quote(87)["subtotalFen"], 27000)
        r = query(a, b).recommend(
            "switch", SearchCriteria(requiredQty=87, maxFen=23000)
        )
        self.assertEqual(
            [(v["versionId"], v["subtotalFen"]) for v in r["items"]], [("b", 21000)]
        )

    def test_last_unknown_and_tie(self):
        items = [product(str(i), 100) for i in range(999)]
        last = product("1000", 45000, wireless=True, quiet=True, dba=35, condition="A")
        c = SearchCriteria(
            wireless="must", maxFen=50000, equalPriorityGroups=[["quiet", "price"]]
        )
        result = query(*items, last).recommend("keyboard", c)
        self.assertEqual([r["versionId"] for r in result["items"]], ["1000"])
        cheap = replace(
            product("low", 30000), wireless=True, quiet=False, dba=42, condition="A"
        )
        r = query(cheap, last).recommend("keyboard", c)
        self.assertEqual(r["difference"], {"priceFen": 15000, "dba": 7})
        self.assertIsNone(
            query(cheap, replace(last, condition="B")).recommend("keyboard", c)[
                "difference"
            ]["dba"]
        )
        self.assertEqual(
            query(*items).browse("keyboard", SearchCriteria(wireless="wired_only"))[
                "total"
            ],
            0,
        )

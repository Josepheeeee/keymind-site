import unittest
from dataclasses import replace

from backend.application.catalog import CatalogQueryUseCase
from backend.domain.catalog import OfficialOffer, SearchCriteria, Version


def product(key, price, **kwargs):
    return Version(key, "keyboard", key, (OfficialOffer("website", price),), **kwargs)


def query(*items):
    return CatalogQueryUseCase("test", items)


class Rules(unittest.TestCase):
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

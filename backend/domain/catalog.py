from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Literal

Money = int
Category = Literal["keyboard", "keycap", "switch"]


@dataclass(frozen=True)
class OfficialOffer:
    source: Literal["website", "flagship"]
    priceFen: Money
    available: bool = True
    verified: bool = True
    verifiedAt: str | None = None
    expires: str | None = None

    def valid(self):
        return (
            self.verified
            and self.available
            and type(self.priceFen) is int
            and self.priceFen > 0
            and (not self.expires or date.fromisoformat(self.expires) >= date.today())
        )


@dataclass(frozen=True)
class SearchCriteria:
    minFen: int | None = None
    maxFen: int | None = None
    requiredQty: int = 1
    wireless: Literal["must", "wired_only"] | None = None
    numpad: bool | None = None
    quiet: bool | None = None
    layout: str | None = None
    colors: list[str] = field(default_factory=list)
    material: str | None = None
    preference: Literal["price", "price_desc", "quiet"] | None = None
    equalPriorityGroups: list[list[Literal["price", "quiet"]]] = field(
        default_factory=list
    )
    switchType: Literal["linear", "tactile", "clicky", "magnetic", "low_profile"] | None = None
    caseMaterial: Literal["aluminum", "plastic", "pc", "acrylic", "wood"] | None = None
    mountStructure: Literal["gasket", "top", "tray", "leaf_spring"] | None = None
    connectivity: Literal["wired_only", "dual_mode", "tri_mode", "wireless"] | None = None
    hasKnob: bool | None = None
    hasScreen: bool | None = None
    hasAudio: bool | None = None  # TEMP_TEST_ONLY 仅 V3 键盘浏览使用

    def __post_init__(self):
        for n in (self.minFen, self.maxFen, self.requiredQty):
            if n is not None and (type(n) != int or not 0 <= n <= 100000000):
                raise ValueError("金额或数量无效")
        if not 1 <= self.requiredQty <= 10000 or (
            self.maxFen is not None and (self.minFen or 0) > self.maxFen
        ):
            raise ValueError("区间或数量无效")
        if self.equalPriorityGroups and self.equalPriorityGroups not in (
            [["quiet", "price"]],
            [["price", "quiet"]],
        ):
            raise ValueError("偏好分组无效")


@dataclass(frozen=True)
class Version:
    versionId: str
    category: Category
    name: str
    offers: tuple[OfficialOffer, ...]
    siteAbsent: bool = False
    packSize: int = 1
    wireless: bool | None = None
    quiet: bool | None = None
    numpad: bool | None = None
    layout: str | None = None
    colorFamily: str | None = None
    color: str = "#accabb"
    switchName: str | None = None
    material: str | None = None
    dba: float | None = None
    condition: str | None = None
    recording: str | None = None
    simulated: bool = True
    configuration: str | None = None
    coverage: str | None = None
    photo: str | None = None
    curve: str | None = None

    def quote(self, qty):
        sites = [o for o in self.offers if o.source == "website"]
        offers = sites or [
            o for o in self.offers if self.siteAbsent and o.source == "flagship"
        ]
        offer = offers[0] if len(offers) == 1 and offers[0].valid() else None
        units = (
            (qty + self.packSize - 1) // self.packSize
            if self.category == "switch"
            else 1
        )
        return dict(
            units=units,
            priceFen=offer.priceFen if offer else None,
            subtotalFen=units * offer.priceFen if offer else None,
            source=offer.source if offer else None,
            verifiedAt=offer.verifiedAt if offer else None,
        )

    def exclude(self, c, p, formal):
        if p is None and (formal or c.minFen is not None or c.maxFen is not None):
            return "待核价"
        if p is not None and (
            p < (c.minFen or 0) or c.maxFen is not None and p > c.maxFen
        ):
            return "预算范围外"
        if c.colors and self.colorFamily not in c.colors:
            return "色系不符或未知"
        if c.wireless and self.wireless is not (c.wireless == "must"):
            return "连接不符或未知"
        for key, label in [
            ("layout", "配列"),
            ("quiet", "静音轴"),
            ("numpad", "数字区"),
            ("material", "材质"),
        ]:
            if getattr(c, key) is not None and getattr(c, key) != getattr(self, key):
                return label + "不符或未知"

    def present(self, c):
        data = asdict(self)
        del data["offers"]
        data.update(self.quote(c.requiredQty))
        data["reason"] = self.exclude(c, data["subtotalFen"], True)
        return data


def comparable(a, b):
    return bool(
        a.condition
        and a.condition == b.condition
        and a.dba is not None
        and b.dba is not None
    )


def difference(items):
    price = db = None
    if len(items) == 2:
        a, b = items
        if None not in (a.get("subtotalFen"), b.get("subtotalFen")):
            price = abs(a["subtotalFen"] - b["subtotalFen"])
        if (
            a.get("condition")
            and a["condition"] == b.get("condition")
            and None not in (a["dba"], b["dba"])
        ):
            db = round(abs(a["dba"] - b["dba"]), 3)
    return dict(priceFen=price, dba=db)


def rank(rows, c):
    if not (c.preference or c.equalPriorityGroups):
        return rows
    if c.preference == "price_desc" and not c.equalPriorityGroups:
        # 先排已核价商品，再按小计降序，同价和待核价均保留目录顺序。
        return sorted(
            rows, key=lambda pair: (pair[1] is not None, pair[1]), reverse=True
        )
    prices = sorted(rows, key=lambda pair: pair[1] if pair[1] != None else float("inf"))
    if c.preference == "price" and not c.equalPriorityGroups:
        return prices
    # 仅在统一测量口径内按声级排序，否则按静音轴标签优先。
    measured = [v for v, _ in rows if v.dba is not None and v.condition]
    use_db = measured and all(comparable(measured[0], v) for v in measured)

    def quiet(pair):
        v = pair[0]
        if use_db:
            return v.dba if v.condition and v.dba is not None else float("inf")
        return v.quiet is not True

    ordered = sorted(rows, key=quiet)
    if c.equalPriorityGroups and ordered and prices[0] != ordered[0]:
        ordered.remove(prices[0])
        ordered.insert(1, prices[0])
    return ordered

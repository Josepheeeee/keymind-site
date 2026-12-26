"""仓库 CSV 是编号与别名的唯一来源，过滤必须晚于编号。"""
import csv
from collections import Counter
from pathlib import Path
import re

from .schemas import Product

CATALOG_PATH = Path(__file__).resolve().parents[2] / "docs" / "all-catalog-checklist.csv"
COUNTS = {"键盘": 819, "轴体": 157, "键帽": 112}
PILOT_IDS = ("KM0001", "KM0031", "KM0033", "KM0034", "KM0042", "KM0119", "KM0125",
             "KM0456", "KM0507", "KM0508", "KM0515", "KM0757", "KM0904", "KM0949")


def load_catalog(path=CATALOG_PATH) -> list[Product]:
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        products = [Product(f"KM{i:04d}", row["所属大类"].strip(), row["品牌/工作室"].strip(),
                            row["产品名称"].strip())
                    for i, row in enumerate(csv.DictReader(stream), 1)]
    if Counter(p.category for p in products) != COUNTS:
        raise ValueError("目录行数或品类数量有误，请先核实 KM 编号")
    return products


def video_products(products):
    return [p for p in products if p.category != "键帽"]


def model_forms(model):
    compact = re.sub(r"(?<=[a-zA-Z])\s+(?=\d)", "", model)
    spaced = re.sub(r"(?<=[a-zA-Z])(?=\d)", " ", compact)
    return dict.fromkeys((model, compact, spaced))


def build_queries(product: Product, pass_no: int) -> dict[str, list[str]]:
    brand, model = product.brand_aliases[0], product.model_aliases[0]
    standard = {
        "review": [f"{brand} {model} 评测", f"{brand} {model} 拆解", f"{model} 测评"],
        "typing": [f"{brand} {model} 打字音", f"{model} 打字音", f"{model} sound test"],
    }
    if pass_no == 1:
        return standard
    if pass_no != 2:
        raise ValueError("仅支持两遍采集")
    models = list(dict.fromkeys(m for name in product.model_aliases for m in model_forms(name)))
    pairs = [f"{b} {m}" for b in product.brand_aliases for m in models]
    expanded = {
        "review": [f"{v} 评测" for v in pairs] + models
                  + [f"{b} {product.category} 横评" for b in product.brand_aliases],
        "typing": [f"{v} 打字音" for v in pairs + models] + [f"{m} sound test" for m in models]
                  + [f"{b} {product.category} 打字音合集" for b in product.brand_aliases],
    }
    return {k: [q for q in dict.fromkeys(queries) if q not in standard[k]]
            for k, queries in expanded.items()}

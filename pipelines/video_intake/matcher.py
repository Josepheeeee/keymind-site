"""先比较完整型号占用的文本区间，再判断同品牌兄弟型号与视频桶。"""
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
import re
import unicodedata

from .config import IntakeConfig
from .schemas import Candidate, Product

_COMPILATION = re.compile(r"横评|合集|全系|对比|盘点|多款|(?<![a-z])(?:vs|pk)(?![a-z])|"
                          r"(?:[两二三四五六七八九十]|[2-9]|\d{2,})[款把种]", re.I)
_TYPING = re.compile(r"打字音|打字声|敲击音|听音|试打|原声|纯享|sound\s*test|typing|asmr", re.I)
_REVIEW = re.compile(r"评测|测评|拆解|开箱|体验|横评|解析|review|对比|推荐|教程", re.I)


def normalize(text):
    return re.sub(r"[^\w+]|_", "", unicodedata.normalize("NFKC", text).casefold())


@lru_cache(maxsize=4096)
def _pattern(name):
    # 中文标题经常把品牌、型号、评测词连写。只在英数段外缘强制边界。
    middle = r"(?:[^\w+]|_)*".join(map(re.escape, normalize(name)))
    return re.compile(r"(?<![a-z0-9])" + middle + r"(?![a-z0-9])", re.I)


def _text(product, text):
    text = unicodedata.normalize("NFKC", text).casefold()
    for brand in product.brand_aliases:
        brand_re = r"[\W_]*".join(map(re.escape, normalize(brand)))
        text = re.sub(brand_re, r" \g<0> ", text)
    return text


@lru_cache(maxsize=2048)
def _names(product):
    # 两款有相同短名时，保留带括号限定语的全名作为更强的匹配证据。
    names = product.model_aliases
    return names if len(names) == 1 else (*names, product.model)


def classify(title):
    return "typing" if _TYPING.search(title) and not _REVIEW.search(title) else "review"


class Matcher:
    def __init__(self, products, config=None):
        products = list(products)
        self.config = config or IntakeConfig()
        self.noise = re.compile(self.config.title_noise, re.I)
        by_brand, by_model = defaultdict(set), defaultdict(set)
        for p in products:
            for b in p.brand_aliases:
                by_brand[normalize(b)].add(p)
            for m in p.model_aliases:
                by_model[normalize(m)].add(p)
        self.siblings = {p.product_id: set.union(*(by_brand[normalize(b)] for b in p.brand_aliases)) - {p}
                         for p in products}
        self.ambiguous = {model for model, group in by_model.items() if len(group) > 1}

    def brand_roundup(self, product, candidate):
        title = normalize(candidate.title)
        lo, hi = self.config.durations[classify(candidate.title)]
        return (candidate.platform == "bilibili" and candidate.is_video
                and not self.noise.search(candidate.title)
                and (not candidate.duration_sec or lo <= candidate.duration_sec <= hi)
                and (candidate.is_compilation or _COMPILATION.search(candidate.title))
                and any(normalize(alias) in title for alias in product.brand_aliases))

    def evidence(self, product, text):
        text = _text(product, text)
        matches = [(hit.span(), normalize(model))
                   for model in _names(product) for hit in _pattern(model).finditer(text)]
        siblings = [hit.span() for other in self.siblings[product.product_id]
                    for model in _names(other) for hit in _pattern(model).finditer(text)]
        # “F75 Pro”包含“F75”，但“F75 与 F75 Pro”分别具有独立证据。
        def independent(span, others):
            a, b = span
            return not any(i <= a and b <= j for i, j in others)

        own = [name for span, name in matches if independent(span, siblings)]
        other = any(independent(span, [s for s, _ in matches]) for span in siblings)
        return own, other

    def match(self, product: Product, candidate: Candidate) -> Candidate | None:
        if not candidate.is_video or self.noise.search(candidate.title):
            return None
        kind = classify(candidate.title)
        lo, hi = self.config.durations[kind]
        if candidate.duration_sec and not lo <= candidate.duration_sec <= hi:
            return None
        compilation = candidate.is_compilation or bool(_COMPILATION.search(candidate.title))
        own, other = self.evidence(product, candidate.title)
        if other and not compilation:
            return None
        info = "\n".join([candidate.description, *candidate.tags,
                          *(c["title"] for c in candidate.chapters)])
        if not own:
            own, other = self.evidence(product, info)
            if other and not compilation:
                return None
        if not own:
            return None
        if all(m in self.ambiguous or len(m) <= 2 for m in own):
            text = normalize(candidate.title + " " + info)
            if not any(normalize(b) in text for b in product.brand_aliases):
                return None
        return replace(candidate, video_type=kind, is_compilation=compilation)

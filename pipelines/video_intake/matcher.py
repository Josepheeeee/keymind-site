"""先比较完整型号占用的文本区间，再判断同品牌兄弟型号与视频桶。"""
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
import re
import unicodedata

from .catalog import branded_aliases
from .config import IntakeConfig
from .schemas import Candidate, Product

_COMPILATION = re.compile(r"横评|合集|全系|对比|盘点|多款|(?<![a-z])(?:vs|pk)(?![a-z])|"
                          r"(?:[两二三四五六七八九十]|[2-9]|\d{2,})[款把种]", re.I)
_TYPING = re.compile(r"打字音|打字声|敲击音|听音|试打|试轴体验|原声|纯享|沉浸式码字|轴体声音(?:视频|对比)|"
                     r"sound[\s_-]*(?:test|check)(?![a-z])|typing|asmr", re.I)
_REVIEW = re.compile(r"评测|测评|详评|拆解|开箱|横评|解析|review|对比|推荐|教程|优缺点|优点.*缺点|"
                     r"附\s*打字音|[（(【]含[^）)】]{0,24}打字音", re.I)
_REVIEW_NOISE = re.compile(
    r"静电击穿|维修|拆修|翻新|故障|失灵|灯(?:光|效).*律动|音乐律动|律动.*展示|"
    r"(?:加装|改装?|更换)电池|换.*轴体?教程|改造教程|键盘使用教程|"
    r"驱动(?:设置|教程|操作说明)|固件升级教程|修改键盘映射|设置.{0,6}小屏幕", re.I)
_DEMO_ONLY = re.compile(r"灯(?:光|效)(?:展示|演示|设置|教程)|电池改装")
_SHORT_CODE = re.compile(r"[a-z]{1,2}\d{2,4}[a-z]?|(?=[a-z]*\d)(?!.*[a-z]{4})[a-z0-9]{1,5}")
_KEYBOARD_HOST = re.compile(r"[\s_-]*(?:[a-z]{0,5}\s*\d{1,4}|键盘|套件)", re.I)
_SWITCH_ITEM = re.compile(r"(?:^|\s|】|」)([\u4e00-\u9fff]{1,5}轴)(?=\s|$)")
_SWITCH_DESCRIPTORS = {"段落轴", "提前段落轴", "线性轴", "机械轴", "静音轴", "磁轴", "光轴", "换轴", "试轴"}


def normalize(text):
    return re.sub(r"[^\w+]|_", "", unicodedata.normalize("NFKC", text).casefold())


def _brand_pattern(aliases):
    # 保留英文词边界（Rainbow 不含品牌 B.O.W），同时兼容 AULAF108、黑铁牛F108 连写。
    forms = []
    for name in sorted(aliases, key=len, reverse=True):
        body = r"(?:[^\w+\r\n]|_)*".join(map(re.escape, name))
        if name[0].isascii():
            body = r"(?<![a-z0-9])" + body
        if name[-1].isascii():
            body += r"(?=$|[^a-z0-9]|[a-z]{0,5}\d)"
        forms.append(body)
    return re.compile("|".join(forms), re.I)


@lru_cache(maxsize=4096)
def _pattern(name, *, variant=False):
    # 中文标题经常把品牌、型号、评测词连写。只在英数段外缘强制边界。
    name = normalize(name)
    middle = r"(?:[^\w+\r\n]|_)*".join(map(re.escape, name))
    if variant:
        # 目录可能未收录衍生键盘。只认紧随型号的明确后缀，不跨标签或章节。
        middle += r"[ \t._-]*(?:pro|max|he|rt|v\d+)"
    left = r"(?<![a-z0-9])" if name[0].isascii() else ""
    right = r"(?![a-z0-9])" if variant or name[-1].isascii() else ""
    return re.compile(left + middle + right, re.I)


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
    extra = list(branded_aliases(product))
    if product.model == "Odin75" and "KBDFans" in product.brand_aliases:
        extra.append("Odin 奥丁75")
    # 磁玉升级款的目录名称省去“轴”，补齐与基础款相同的中英文词干。
    for name in names:
        if name in ("磁玉 Pro", "磁玉 Max", "磁玉 Gaming"):
            suffix = name.split()[-1]
            extra.extend((f"磁玉轴 {suffix}", f"Magnetic Jade {suffix}"))
        elif name == "磁玉静音轴":
            extra.extend(("静音磁玉轴", "Silent Jade", "Silent Magnetic Jade",
                          "Magnetic Jade Silent", "Magnetic Silent Jade"))
    if len(names) > 1:
        extra.append(product.model)
    return (*names, *extra)


def classify(title, tags=()):
    # 只比较同一键盘上各轴的声音属于试听，另有拆解、评测等文字时仍按评测处理。
    if _REVIEW.search(title.replace("轴体声音对比", "")) or ("体验" in title and "试轴体验" not in title):
        return "review"
    if _TYPING.search(title):
        return "typing"
    # 单独的“声音”或打字音标签不足以改变分桶，两者都出现再补判。
    if ("声音" in title and any(normalize(tag) == "打字音" for tag in tags)
            and not any(_REVIEW.search(tag) or "体验" in tag for tag in tags)):
        return "typing"
    return "review"


def _is_compilation(product, candidate):
    title = candidate.title
    if product.category == "键盘":
        title = title.replace("轴体声音对比", "")
    if candidate.is_compilation or _COMPILATION.search(title):
        return True
    if product.category != "轴体":
        return False
    # 只取独立列举的轴名，排除重复名称和轴体类别。
    items = re.split(r"[，,、/／|｜？?]", candidate.title)
    names = {hit[1] for item in items for hit in _SWITCH_ITEM.finditer(item)}
    return len(names - _SWITCH_DESCRIPTORS) >= 2


class Matcher:
    def __init__(self, products, config=None):
        products = list(products)
        self.config = config or IntakeConfig()
        self.noise = re.compile(self.config.title_noise, re.I)
        by_brand, by_model = defaultdict(set), defaultdict(set)
        for p in products:
            for b in p.brand_aliases:
                by_brand[p.category, normalize(b)].add(p)
            for m in p.model_aliases:
                by_model[normalize(m)].add(p)
        # 两个实际撞名的 F108 品牌不在目录中，仍不能让标签掩盖标题中的竞品。
        self.brands = _brand_pattern({b for _, b in by_brand} | {"ikbc", "黑铁牛"})
        self.keyboard_brands = {b for category, b in by_brand if category == "键盘"}
        # 同一品牌的键盘与搭配轴体可以同时出现，只有同品类才参与版本排异。
        self.siblings = {
            p.product_id: set.union(*(by_brand[p.category, normalize(b)] for b in p.brand_aliases)) - {p}
            for p in products
        }
        self.brand_aliases = {
            p.product_id: {normalize(b) for peer in self.siblings[p.product_id] | {p}
                           for b in peer.brand_aliases}
            for p in products
        }
        self.ambiguous = {model for model, group in by_model.items() if len(group) > 1}
        self.ambiguous.update(normalize(name) for p in products for name in branded_aliases(p))

    def _brands(self, text):
        return {normalize(hit[0]) for hit in self.brands.finditer(unicodedata.normalize("NFKC", text))}

    def _brand_ok(self, product, own, title, info, compilation):
        target = self.brand_aliases[product.product_id]
        title = unicodedata.normalize("NFKC", title)
        found = self._brands(title)
        if found & target:
            return True
        if found and not compilation:
            # 轴体试听标题可以标出安装的键盘，例如 ATK RS7 磁玉轴。
            if product.category != "轴体" or not all(
                    normalize(hit[0]) in self.keyboard_brands and _KEYBOARD_HOST.match(title, hit.end())
                    for hit in self.brands.finditer(title)):
                return False
        needs_brand = all(m in self.ambiguous or len(m) <= 2 or _SHORT_CODE.fullmatch(m)
                          for m in own)
        return not needs_brand or bool(target & self._brands(info))

    def _acceptable(self, candidate, kind):
        if not candidate.is_video or self.noise.search(candidate.title):
            return False
        if kind == "review":
            title = candidate.title
            if _REVIEW_NOISE.search(title):
                return False
            if _DEMO_ONLY.search(title) and not _REVIEW.search(title.replace("教程", "")):
                return False
        lo, hi = self.config.durations[kind]
        return not candidate.duration_sec or lo <= candidate.duration_sec <= hi

    def brand_roundup(self, product, candidate):
        kind = classify(candidate.title, candidate.tags)
        return (candidate.platform == "bilibili" and self._acceptable(candidate, kind)
                and _is_compilation(product, candidate)
                and bool(self._brands(candidate.title) & self.brand_aliases[product.product_id]))

    def evidence(self, product, text):
        text = _text(product, text)
        matches = [(hit.span(), normalize(model))
                   for model in _names(product) for hit in _pattern(model).finditer(text)]
        spans = {span for span, _ in matches}
        siblings = [hit.span() for other in self.siblings[product.product_id]
                    for model in _names(other) for hit in _pattern(model).finditer(text)]
        if product.category == "键盘":
            # 同一目录行可能明确合并 Q1、Q1 Pro、Q1 Max，保留这些完整别名。
            siblings.extend(hit.span() for model in _names(product)
                            for hit in _pattern(model, variant=True).finditer(text) if hit.span() not in spans)
        elif "磁玉轴" in product.model_aliases:
            siblings.extend(hit.span() for hit in _pattern("小磁玉轴").finditer(text))
        # “F75 Pro”包含“F75”，但“F75 与 F75 Pro”分别具有独立证据。
        def independent(span, others):
            a, b = span
            return not any(i <= a and b <= j for i, j in others)

        own = [name for span, name in matches if independent(span, siblings)]
        other = any(independent(span, spans) for span in siblings)
        return own, other

    def match(self, product: Product, candidate: Candidate) -> Candidate | None:
        kind = classify(candidate.title, candidate.tags)
        if not self._acceptable(candidate, kind):
            return None
        compilation = _is_compilation(product, candidate)
        own, other = self.evidence(product, candidate.title)
        if other and not compilation:
            return None
        # 标题已明确另一版本时，合集须从简介或章节补足目标证据，不能仅凭泛标签关联。
        tags = () if other and not own else candidate.tags
        info = "\n".join([candidate.description, *tags,
                          *(c["title"] for c in candidate.chapters)])
        if not own:
            own, other = self.evidence(product, info)
            if other and not compilation:
                return None
        if not own:
            return None
        if not self._brand_ok(product, own, candidate.title, info, compilation):
            return None
        return replace(candidate, video_type=kind, is_compilation=compilation)

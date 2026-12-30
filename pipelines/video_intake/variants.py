"""按公开文本出现顺序提取变体线索，不据此判定型号或拒绝采集。"""
from collections import Counter
from collections.abc import Iterable
from functools import lru_cache
import re
import unicodedata

from .catalog import load_catalog
from .schemas import Candidate, Product, RawMeta

_COLOR = re.compile(
    r"(?:秘银|阳极银|阳极黑|阳极红|阳极浅绿|阳极松绿|电泳白|电泳黑|电泳红|奶酪白|奶油黄|"
    r"浅光星辰|幽暗风暴|宇航员|复古白|冰川蓝|黑透|白透|暖银|限定紫|粉色|墨绿|星夜黑|"
    r"樱花粉|祖母绿|复古水蓝|粉雾轻语|黑莓粉|霜桃粉|雪天白|月光白|深空灰|曜石黑|"
    r"暖白葵金|粉白渐变|微尘灰|银色|灰色)(?!轴)"
)
_VERSION = r"(?:V\d+|Pro|Max|Plus)"
_VERSIONED_NAME = re.compile(rf"([\u4e00-\u9fff]{{2,8}})[ \t]*({_VERSION})(?![a-z0-9])", re.I)
_AXIS_END = re.compile(rf"轴(?:[ \t]*{_VERSION})?$", re.I)
_AXIS = re.compile(
    rf"((?:(?!轴)[\u4e00-\u9fffA-Za-z0-9]){{1,8}})轴(?:[ \t]*({_VERSION})(?![a-z0-9]))?", re.I
)
# “红”“V3”“45g”等是目录中斜杠拆出的片段，单独出现不构成轴体证据。
_FRAGMENT = re.compile(
    r".|\d+(?:\.\d+)?g?|V\d+|Gen \d+|Black|Brown|Yellow|Blue|Click|Linear|Clicky|"
    r"Tactile|Speed|三代|线性|茶段落|天平|烟灰|琥珀|TMR", re.I
)
_DESCRIPTOR = re.compile(
    r"(?:机械|光|线性|段落|静音|卫星|热插拔|换|试|润|矮|开|拆|拔|装|焊|键盘|透明|全透|"
    r"时间|什么|不同|性价比|为了|导致|新|好|更多|很多|所有|其他|其它|和|款|种|颗|在|出来|是|"
    r"IXPE|PORON|EVA|EPE|类HP|[款种]磁|透明磁|旗舰磁|段落磁|专用磁)$|"
    r"^(?:\d+|[一二三四五六七八九十]+|不过|对于|高端|无|网红|基础|平价|缝合|"
    r"(?:最强|全铝|客制化|快拆|说起|电竞|新|玩|全新|这|静音)?磁)$", re.I
)
# 口播、章节比标题更容易把前半句识别成轴名，尤其是“现在来听一下…轴”。
_CUE_PREFIX = re.compile(
    r"接下来|然后|另外|现在|再听|试听|试打|实测|来听(?:一下)?|听一下|来看|看一下|这一个|一颗|一个|叫做|"
    r"以及|还是|升级为|升级成|就是|分别|这次|下面|什么|成了|(?:第)?[一二三四五六七八九十\d]+[款种]|"
    r"[是和与或为叫跟呢而]"
)
_CUE_NOISE = re.compile(
    r"(?:备用|五角|三角|五脚|三脚|双弹簧|敲击|漏|主|这个|那个|单个|两[颗个]|通用|普通|"
    r"定制|原厂|选择|其他|磁力|缝合|这些|那些|万金油|^[a-z]*磁|^[xyz]|ipe|ixp\d*)轴$|"
    r"^(?:我|你|它|这|那|呃|然后|其实|因为|可以|还有|现在|个|了|有|会|都|还|再|将)", re.I
)


def _alternatives(names):
    return "|".join(map(re.escape, sorted(set(names), key=len, reverse=True))) or r"(?!)"


class VariantExtractor:
    def __init__(self, products: Iterable[Product]):
        switches = [p for p in products if p.category == "轴体"]
        brands = _alternatives(b for p in switches for b in p.brand_aliases)
        # 只在回退识别时切去连写的品牌、键盘型号和常见搭配动词。
        self._boundary = re.compile(
            rf"{brands}|[a-z0-9]{{2,}}(?=[\u4e00-\u9fff])|搭载|大键|使用|换|的|这个|这款|丨|"
            r"胶坨坨|铝坨坨|配|同款|外设|天花板|新品|麻将音|手润|厚润|厂润|打字音|对比", re.I
        )
        self._names = {}
        for product in switches:
            chinese = [n for n in product.model_aliases if re.fullmatch(r"[\u4e00-\u9fff]+轴", n)]
            for name in product.model_aliases:
                if _FRAGMENT.fullmatch(name):
                    continue
                base = re.sub(rf"\s*{_VERSION}$", "", name, flags=re.I)
                if base.endswith("轴"):
                    # 灰木轴 V3 / V4 / V5 也常写作“灰木v4”或“灰木V4轴”。
                    self._names[base.casefold()] = base
                    if base != name:
                        self._names[base[:-1].casefold()] = base
                else:
                    # 同一项只有一个中文轴名时，英文别名也用它计数。
                    self._names[name.casefold()] = chinese[0] if len(chinese) == 1 else name
        # 连写的中文轴名交给 _AXIS 识别，避免把“网红轴”末尾两字当作“红轴”。
        other = _alternatives(n for n in self._names if not re.fullmatch(r"\w+轴", n))
        self._catalog = re.compile(rf"(?<![a-z0-9])({other})(?:[ \t]*({_VERSION}))?(?![a-z0-9])", re.I)

    def extract(self, candidate: Candidate | RawMeta) -> tuple[list[str], list[str]]:
        # 自动附加的配乐标签可能与英文轴名重合，例如 Honey。
        tags = [tag for tag in candidate.tags if not tag.startswith("发现《")]
        fields = [candidate.title, candidate.description, *tags, candidate.pinned_comment]
        text = unicodedata.normalize("NFKC", "\n".join(fields))
        colors = list(dict.fromkeys(_COLOR.findall(text)))
        return self.switch_names(text), colors

    def switch_names(self, text, hints=None):
        """hints 非 None 表示单条时间证据，不能直接沿用视频级推测。"""
        text = _COLOR.sub(" ", text).replace("轴体", "轴 ")
        hits = {}
        explicit = {}
        if hints is not None:
            text = re.sub(r"(?<=[\u4e00-\u9fff])[ \t]+(?=轴)", "", text)
            for hint in hints:
                explicit[hint.casefold()] = hint
                # 显式的非目录别名（例如英文轴名）也必须在这条证据中独立出现。
                if hint and not _AXIS_END.search(hint) and not _FRAGMENT.fullmatch(hint):
                    for hit in re.finditer(rf"(?<![a-z0-9]){re.escape(hint)}(?![a-z0-9])", text, re.I):
                        hits[hit.span()] = hint
            for hit in _VERSIONED_NAME.finditer(text):
                base = hit[1] + "轴"
                if base in self._names or base in explicit:
                    hits[hit.span()] = base + " " + hit[2].capitalize()
        for match in _AXIS.finditer(text):
            if text.startswith(("下垫", "座", "心", "芯"), match.end()):
                continue
            stem, version = match.groups()
            if not version and (suffix := re.search(rf"{_VERSION}$", stem, re.I)):
                if re.fullmatch(r"[a-z]{1,2}\d{2,4}", stem[:suffix.start()], re.I):
                    continue
                stem, version = stem[:suffix.start()], suffix.group()
            stem = self._boundary.split(stem)[-1]
            suffix = " " + version.capitalize() if version else ""
            if (hints is not None and (stem + "轴").casefold() not in self._names
                    and (stem + "轴" + suffix).casefold() not in explicit):
                stem = _CUE_PREFIX.split(stem)[-1]
                if _CUE_NOISE.search(stem + "轴") or len(stem) > 6:
                    continue
            name = stem + "轴"
            if not stem or (name.casefold() not in self._names and _DESCRIPTOR.search(stem)):
                continue
            hits[match.span()] = explicit.get((name + suffix).casefold(), name + suffix)
        for match in self._catalog.finditer(text):
            token, version = match.groups()
            name = self._names[token.casefold()]
            if name == token + "轴" and not version:
                continue
            hits[match.span()] = name + (" " + version.capitalize() if version else "")
        # 同一位置优先完整名称，否则 BOX 白轴 V2 会被误计为两种轴。
        ordered = {}
        end = 0
        for span in sorted(hits, key=lambda s: (s[0], -s[1])):
            if span[0] >= end:
                name = hits[span]
                ordered.setdefault(name.casefold(), name)
                end = span[1]
        return list(ordered.values())


@lru_cache(maxsize=1)
def _extractor():
    return VariantExtractor(load_catalog())


def extract_switches_from_text(text: str, hints: Iterable[str] = ()) -> list[str]:
    """提取一个章节、画面或字幕中实际出现的轴名，不能只返回与提示相交的部分。"""
    return _extractor().switch_names(unicodedata.normalize("NFKC", text), hints)


def is_known_switch(name: str) -> bool:
    """判断提取出的名称是否有目录佐证，允许同一轴的显式版本号。"""
    key = name.casefold()
    catalog = _extractor()._names
    return key in catalog or re.sub(rf"\s*{_VERSION}$", "", key, flags=re.I) in catalog


@lru_cache(maxsize=512)
def normalize_switch_name(name: str) -> str:
    """合并品牌、空格和版本号写法，不丢掉规格字段的独立版本名。"""
    name = " ".join(unicodedata.normalize("NFKC", name or "").split())
    if not name or re.fullmatch(r"未知|未(?:标明|知|说明|明确|提及|注明)(?:轴体)?|无|暂无|"
                                r"unknown|none|null|n/a|轴体|[-—?]+", name, re.I):
        return ""
    if name.endswith("轴") and _DESCRIPTOR.fullmatch(name[:-1]) and not is_known_switch(name):
        return ""
    if "轴" in name and not _AXIS_END.search(name):
        return name
    if suffix := _VERSIONED_NAME.fullmatch(name):
        base = suffix[1] + "轴"
        if is_known_switch(base):
            return base + " " + suffix[2].capitalize()
    names = _extractor().switch_names(name)
    return names[0] if len(names) == 1 else name


@lru_cache(maxsize=4)
def _board_names(catalog):
    labels = {}
    boards = [p for p in catalog if p.category == "键盘"]
    counts = Counter(m for p in boards for m in p.model_aliases)
    for product in boards:
        for model in product.model_aliases:
            if re.fullmatch(r"\d+(?:\.\d+)?|V\d|Gen \d+", model, re.I):
                continue
            label = model if counts[model] == 1 else f"{product.brand_aliases[0]} {model}"
            # 短码、单个英文普通词或跨品牌重名型号要保留品牌证据。
            if len(model) >= 3 and re.search(r"[\d ]", model) and counts[model] == 1:
                labels[model] = model
            for brand in product.brand_aliases:
                labels[f"{brand} {model}"] = label
    # 目录之外仍有明确的套件名。不能把 Wooting 品牌单独推断成某款整机。
    labels.update({s: s for s in ("KK64", "F81", "狼蛛 F81", "Hi75", "Wooting 60 HE", "ATK RS7")})
    labels["AULA F81"] = "狼蛛 F81"
    # F87Pro 和 F87 Pro 归一，先匹配长型号以免把 Hi75C 归入 Hi75。
    names = {re.sub(r"\s+", "", key).casefold(): value for key, value in labels.items()}
    forms = [r"[ \t]*".join(map(re.escape, name)) for name in sorted(names, key=len, reverse=True)]
    pattern = re.compile(r"(?<![a-z0-9])(?:" + "|".join(forms) + r")(?![a-z0-9])", re.I)
    return pattern, names


def extract_host_board_hint(meta: Candidate | RawMeta, catalog: Iterable[Product]) -> str | None:
    """优先取标题中明确的整机，其次是简介和标签。同一档出现多款则不猜。"""
    pattern, names = _board_names(tuple(catalog))
    for text in (meta.title, meta.description, "\n".join(meta.tags)):
        matches = {names[re.sub(r"\s+", "", m.group()).casefold()]
                   for m in pattern.finditer(unicodedata.normalize("NFKC", text))}
        if matches:
            return next(iter(matches)) if len(matches) == 1 else None
    return None

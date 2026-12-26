"""按公开文本出现顺序提取变体线索，不据此判定型号或拒绝采集。"""
from collections.abc import Iterable
import re
import unicodedata

from .schemas import Candidate, Product, RawMeta

_COLOR = re.compile(
    r"(?:秘银|阳极银|阳极黑|阳极红|阳极浅绿|阳极松绿|电泳白|电泳黑|电泳红|奶酪白|奶油黄|"
    r"浅光星辰|幽暗风暴|宇航员|复古白|冰川蓝|黑透|白透|暖银|限定紫|粉色|墨绿|星夜黑|"
    r"樱花粉|祖母绿|复古水蓝|粉雾轻语|黑莓粉|霜桃粉|雪天白|月光白|深空灰|曜石黑|"
    r"暖白葵金|粉白渐变|微尘灰|银色|灰色)(?!轴)"
)
_VERSION = r"(?:V\d+|Pro|Max|Plus)"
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
        text = _COLOR.sub(" ", text).replace("轴体", "轴 ")
        hits = {}
        for match in _AXIS.finditer(text):
            if text.startswith(("下垫", "座", "心", "芯"), match.end()):
                continue
            stem, version = match.groups()
            if not version and (suffix := re.search(rf"{_VERSION}$", stem, re.I)):
                if re.fullmatch(r"[a-z]{1,2}\d{2,4}", stem[:suffix.start()], re.I):
                    continue
                stem, version = stem[:suffix.start()], suffix.group()
            stem = self._boundary.split(stem)[-1]
            name = stem + "轴"
            if not stem or (name.casefold() not in self._names and _DESCRIPTOR.search(stem)):
                continue
            hits[match.span()] = name + (" " + version.capitalize() if version else "")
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
        return list(ordered.values()), colors

"""本地相册与搜索结果共用的型号、品牌和配色匹配。"""

import re
import unicodedata
from collections import defaultdict
from functools import lru_cache

from .media_manifest import DEFAULT_COLOR, entry_key, normalize_color

CJK = re.compile(r"[\u3400-\u9fff]")
_PARTS = re.compile(r"[a-z]+|\d+|[\u3400-\u9fff]+")
_MODEL_ID = re.compile(r"(?<![a-z0-9])km[0-9]{4}(?![a-z0-9])")
_BASIC = re.compile(r"(?<![a-z])(?:white|black|pink|blue|green|gr[ae]y|purple|silver|red|orange|yellow)"
                    r"(?![a-z])|[白黑粉蓝绿灰紫银红橙黄]色?")
VARIANT = re.compile(r"[\W_]*(?:pro|max|plus|lite|he|ultra|v\d+)(?![a-z0-9])")


def normalized(text):
    return unicodedata.normalize("NFKC", text).casefold()


def brand_names(brand):
    english = " ".join(re.findall(r"[a-zA-Z0-9][a-zA-Z0-9.+&'-]*", brand))
    chinese = "".join(CJK.findall(brand))
    return english or chinese, chinese or english


@lru_cache(maxsize=2048)
def token_pattern(name):
    parts = _PARTS.findall(normalized(name))
    if not parts:
        return re.compile(r"(?!)")
    return re.compile(r"(?<![a-z0-9])" + r"[\W_]*".join(parts) + r"(?![a-z0-9])")


def color_in(text, colors):
    """完整配色名优先，多个不相容的颜色不推断为同色。"""
    labels = [(match.span(), key) for key in colors if key != DEFAULT_COLOR
              for match in token_pattern(key).finditer(text)]
    for match in _BASIC.finditer(text):
        if not any(start <= match.start() < end for (start, end), _ in labels):
            labels.append((match.span(), normalize_color(match[0])))
    names = {key for (a, b), key in labels
             if not any(c <= a and b <= d and d - c > b - a for (c, d), _ in labels)}
    return names.pop() if len(names) == 1 and names <= colors else DEFAULT_COLOR


class AlbumIndex:
    def __init__(self, entries):
        self.colors = defaultdict(set)
        self.patterns = []
        for entry in entries.values():
            model = entry["model_id"]
            self.colors[model].add(entry["color_key"])
            if entry["color_key"] == DEFAULT_COLOR:
                brands = set(brand_names(entry["brand"]))
                for name in entry["model_name"].split("/"):
                    if not name.strip():
                        continue
                    for prefix in {"", *brands}:
                        self.patterns.append((token_pattern(prefix + " " + name), model))

    def match(self, relative):
        text = normalized(relative.with_suffix("").as_posix())
        ids = {value.upper() for value in _MODEL_ID.findall(text)}
        if not ids:
            # 仅压掉同一位置的短前缀；两个独立型号即使长度不同也算歧义。
            matches = [(m.start(), m.end(), model) for pattern, model in self.patterns
                       for m in pattern.finditer(text) if not VARIANT.match(text, m.end())]
            spans = []
            for start, end, model in sorted(matches, key=lambda row: row[0] - row[1]):
                if any(a <= start and end <= b and (a, b) != (start, end) for a, b in spans):
                    continue
                spans.append((start, end))
                ids.add(model)
        if len(ids) != 1:
            return None
        model = ids.pop()
        if model not in self.colors:
            return None
        return entry_key(model, color_in(text, self.colors[model]))

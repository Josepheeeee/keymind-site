"""E19 显式规则与离线替身共用的词表扫描器。未读取评分用例，也不访问商品库。"""

import re
from dataclasses import dataclass, replace
from decimal import Decimal

from backend.domain.semantic_evidence import approximate, numeric_hint

from .schema import CategorySchema


@dataclass(frozen=True)
class _Hit:
    field: str
    value: object
    start: int
    end: int
    source: str = "explicit"


_NUMBER = r"(?:\d{1,9}(?:\.\d{1,2})?|[零一二两三四五六七八九十百千]{1,8})"
_LOWER = ("最低", "下限", "至少", "高于", "大于", "超过", "不低于", "不少于")
_BUDGET = re.compile(
    r"(?:(?P<bound>最低|下限|至少|高于|大于|超过|不低于|不少于|最高|上限|至多|"
    r"不超过|低于|小于|少于|不高于|预算(?:区间)?|改到|改为|改成)(?:改到|改为|改成|为|是)?\s*)?"
    rf"(?<![\d.])(?P<first>{_NUMBER})(?!\d)(?:\s*(?P<unit>元|块钱?))?"
    rf"(?:\s*[到至~～—–-]\s*(?P<last>{_NUMBER})(?!\d)(?:\s*(?:元|块钱?))?)?"
    r"(?:\s*(?P<tail>以内|以下|以上|起|左右|上下|前后))?"
)
_OPERATOR = re.compile(
    r"(?:(?P<clear>取消|去掉|移除|删除|不限制|不限|不用)|不要|不想要?|不需要|不选|不考虑|排除|不带|没有|别|不)"
    r"(?:一下)?\s*$"
)
_FILLER = re.compile(
    r"帮我|看一下|还有|就是|然后|需要|必须|一定|想要|一个|一把|我|有|要|是|的|用|和|呃|嗯|啊|うん|[\W_]"
)


def _number(raw):
    if raw[0].isdigit():
        return Decimal(raw)
    # 只解释命中的数字，保留原文的码点坐标。口语“四百五”按 450 处理。
    total = current = 0
    unit = 1
    for char in raw.replace("两", "二"):
        if char in "十百千":
            unit = 10 ** "零十百千".index(char)
            total += (current or 1) * unit
            current = 0
        else:
            current = current * 10 + "零一二三四五六七八九".index(char)
    if unit >= 100 and "零" not in raw and current < 10:
        current *= unit // 10
    return total + current


def _words(terms):
    return "|".join(re.escape(word) for word in sorted(terms, key=len, reverse=True))


def _budget_hits(text, fields):
    units = tuple(unit.casefold() for spec in fields.values() for unit in spec.units)
    for match in re.finditer(r"取消(?:一下)?预算|预算不限", text):
        for field in ("minFen", "maxFen"):
            yield _Hit(field, None, *match.span())
    for match in _BUDGET.finditer(text):
        bound, first, unit, last, tail = match.groups()
        if not (bound or unit or last or tail) and not (
            first[0].isdigit() and approximate(text, *match.span())
        ):
            continue
        # 未纳入快速词表的计量单位也不能误作预算，例如“至少 4000 mAh”。
        suffix = text[match.end() :].lstrip().casefold()
        if not (unit or tail) and (suffix.startswith(units) or re.match(r"[a-z%％]", suffix)):
            continue
        amount = int(_number(first) * 100)
        if last:
            yield _Hit("minFen", amount, *match.span())
            yield _Hit("maxFen", int(_number(last) * 100), *match.span())
        else:
            lower = bound in _LOWER or tail in ("以上", "起")
            yield _Hit("minFen" if lower else "maxFen", amount, *match.span())


def _field_hits(name, spec, text, simulate):
    for source, terms in (("explicit", spec.aliases), ("inferred", spec.hints)):
        if not terms or (source == "inferred" and not simulate):
            continue
        values = {word.casefold(): value for word, value in terms.items()}
        for match in re.finditer(_words(terms), text, re.IGNORECASE | re.ASCII):
            # 增量误识的大数字不能只取尾部几位作为有效规格。
            if match[0][0].isdigit() and match.start() and text[match.start() - 1].isdigit():
                continue
            yield _Hit(name, values[match[0].casefold()], *match.span(), source)
    if spec.units:
        prefix = rf"(?:{_words(spec.prefixes)})\s*(?:为|是)?\s*" if spec.prefixes else ""
        units = {unit.casefold(): factor for unit, factor in spec.units.items()}
        pattern = rf"{prefix}(?<![\d.])({_NUMBER})\s*({_words(spec.units)})"
        for match in re.finditer(pattern, text, re.IGNORECASE | re.ASCII):
            if re.search(r"(?:每|一|1)包\s*$", text[: match.start()]):
                continue
            value = _number(match[1]) * units[match[2].casefold()]
            if spec.kind == "int" and value != int(value):
                continue
            yield _Hit(name, int(value) if spec.kind == "int" else float(value), *match.span())


def _qualify(hit, spec, text, ambiguities):
    operator = _OPERATOR.search(text, max(0, hit.start - 16), hit.start)
    if not operator:
        if text.startswith("不限", hit.end) and hit.source == "explicit":
            return replace(hit, value=None, end=hit.end + 2)
        return hit
    if hit.source == "inferred":
        return None
    field, value = hit.field, hit.value
    if operator["clear"]:
        value = None
    elif spec.exclude:
        field = spec.exclude
    elif spec.kind == "bool":
        value = not value
    elif spec.negative is not None:
        value = spec.negative
    else:
        ambiguities.append(f"请明确{spec.label}的替代条件。")
        return None
    return _Hit(field, value, operator.start(), hit.end)


def _resolve(schema, text, hits):
    # 先填推断，再按原文顺序逐项应用显式意图。正反词表同值不能同时生效。
    opposite = {name: spec.exclude for name, spec in schema.fields.items() if spec.exclude}
    opposite.update({value: key for key, value in opposite.items()})
    active = {}
    for hit in sorted(hits, key=lambda h: (h.source == "explicit", h.start)):
        name, value = hit.field, hit.value
        many = schema.fields[name].kind == "list"
        entries = active.setdefault(name, [])
        replacing = text[: hit.start].endswith(("改成", "改为", "换成"))
        if (
            not many
            or value is None
            or replacing
            or hit.source == "inferred"
            or (entries and (entries[-1].source == "inferred" or entries[-1].value is None))
        ):
            entries.clear()
        other = active.get(opposite.get(name), [])
        items = value if many and isinstance(value, list) else [value]
        for item in items:
            other[:] = [h for h in other if h.value != item]
            entries[:] = [h for h in entries if h.value != item]
            entries.append(replace(hit, value=item))

    patch, highlights = {}, []
    for name, entries in active.items():
        if not entries:
            continue
        patch[name] = entries[-1].value
        if schema.fields[name].kind == "list" and patch[name] is not None:
            patch[name] = [h.value for h in entries]
        seen = set()
        for hit in entries:
            if (hit.start, hit.end) not in seen:
                seen.add((hit.start, hit.end))
                highlights.append(
                    {
                        "field": name,
                        "spanText": text[hit.start : hit.end],
                        "start": hit.start,
                        "end": hit.end,
                        "source": hit.source,
                    }
                )
    return patch, sorted(highlights, key=lambda h: h["start"])


def extract(schema: CategorySchema, text: str, *, simulate=False) -> tuple[dict, list, list, bool]:
    """返回条件补丁、高亮、歧义、需语义复核标记。只有离线替身启用推断词表。"""
    if not schema.rules and not simulate:
        return {}, [], [], True
    hits, ambiguities = [], []
    # “预算无限”可能被转为“预算无线”。先阻断歧义词，保留等长占位以免位置漂移。
    scan = re.sub(r"(?<!取消)预算\s*无线", lambda m: "\0" * len(m[0]), text)
    if scan != text:
        ambiguities.append("请说明是预算不限还是必须无线。")
    residue = list(scan)
    for name, spec in schema.fields.items():
        if not simulate and not spec.baseline:
            continue
        for raw in _field_hits(name, spec, scan, simulate):
            hit = _qualify(raw, spec, text, ambiguities)
            if hit:
                hits.append(hit)
                residue[hit.start : hit.end] = "\0" * (hit.end - hit.start)
    # 先扣除有单位的规格，避免把“至少 87 颗”再当成金额。
    if "minFen" in schema.fields or "maxFen" in schema.fields:
        for hit in _budget_hits("".join(residue), schema.fields):
            if hit.field in schema.fields:
                hits.append(hit)
                residue[hit.start : hit.end] = " " * (hit.end - hit.start)
    # 先判断约数，再折叠同字段的多次提及，避免把上一条明确条件覆盖掉。
    accepted, pending = [], {}
    for hit in sorted(hits, key=lambda h: h.start):
        spec = schema.fields[hit.field]
        if spec.kind in ("int", "number"):
            dimension = spec.dimension or spec.label
            if hit.value is not None and approximate(text, hit.start, hit.end):
                pending[dimension] = numeric_hint(dimension)
                continue
            if hit.source == "explicit":
                pending.pop(dimension, None)
        accepted.append(hit)
    ambiguities.extend(pending.values())
    patch, marks = _resolve(schema, text, accepted)
    rest = "".join(residue)
    for noun in schema.nouns:
        rest = rest.replace(noun, "")
    negative = re.search(r"不|取消|去掉|移除|删除|别|排除|没有", text)
    return patch, marks, ambiguities, bool(negative or ambiguities or _FILLER.sub("", rest))

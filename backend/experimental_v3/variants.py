"""v3.2 的变体块、配置和录音归属。"""

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field

from .normalize import Normalizer, compact, switch_name
from .schema import encode


# 只剥离明确的配置标识，如「三模版首发价」。有线延迟不是有线版。
_PREFIX = re.compile(
    r"^(?!(?:其他|目前|作者购买|作者手上|当前手里|三个|该|这)(?:版|款))"
    r"(?:[^、和与/版款]{1,16}(?:版本|版(?!本)|款)(?=[^、和与/])|低配|高配|顶配|Pro|Ultra)", re.I)
_VARIANT_FIELDS = ("config_name", "configuration", "config", "version_name", "variant_label",
                   "version", "variant_key", "connectivity", "battery_mah", "case_material")
_CONFIG_ATTRIBUTES = {"connectivity", "battery_mah", "case_material", "color_family"}
_CONFIG_NAMES = {"版本", "版本名称", "配置", "版本档位", "配置版本", "档位"}


def split_field(raw_key: str) -> tuple[str, str]:
    match = _PREFIX.match(raw_key)
    if not match:
        return "", raw_key
    prefix = match[0]
    return prefix, raw_key[len(prefix):] or raw_key


def _config(value: str) -> str:
    return re.sub(r"(版本|版|款)$", "", compact(value))


def prefix_attribute(raw_key: str) -> tuple[str, str] | None:
    """仅从显式单位或模式推导属性，不能把「199版本」当作 199mAh。"""
    prefix, _ = split_field(raw_key)
    value = re.sub(r"(版本|版|款)$", "", prefix)
    if value in ("有线", "无线", "三模", "双模"):
        return "connectivity", value
    if re.fullmatch(r"\d+(?:mAh|毫安时?)", value, re.I):
        return "battery_mah", value
    return None


def _parts(block: dict):
    """同一块可同时列出多个配置。未注明归属的证据不复制到各配置。"""
    groups = defaultdict(list)
    for spec in block.get("specs", []):
        prefix, _ = split_field(spec["field"])
        groups[_config(prefix)].append(spec)
    if not groups:
        groups[""] = []
    if block.get("switch_name") and "" in groups and len(groups) == 2:
        unnamed = groups.pop("")
        next(iter(groups.values())).extend(unnamed)
    return groups.items()


def _details(block: dict, specs: list, normalizer: Normalizer) -> tuple[str, ...]:
    # 块内同一属性有多份证据时一起参与标识，不按逐条视频拆卡。
    details = {str(block[k]).strip() for k in _VARIANT_FIELDS if block.get(k)}
    for s in specs:
        _, key = split_field(s["field"])
        if key in _CONFIG_NAMES:
            details.add(s["value"])
        elif normalizer.aliases.get(compact(key)) in _CONFIG_ATTRIBUTES:
            row = normalizer.attribute(key, s["value"], s.get("unit", ""))
            if row["value_norm_num"] is not None:
                details.add(f'{row["value_norm_num"]:g}{row["unit"]}')
            elif row["value_norm_str"]:
                details.add(row["value_norm_str"])
            elif key in ("连接方式", "连接", "电池容量", "外壳材质"):
                details.add(s["value"] + s.get("unit", ""))
    return tuple(sorted({_config(value) for value in details if value}))


@dataclass
class Variant:
    version_id: str
    label: str
    switch: str = ""
    color: str = ""
    raw_keys: list[dict] = field(default_factory=list)
    specs: list[dict] = field(default_factory=list)
    clips: list[dict] = field(default_factory=list)

    @property
    def sources(self):
        return {s["source_id"] for s in self.specs if s.get("source_id")}


_DISPLAY = {"tri_mode": "三模", "wired_only": "有线", "dual_mode": "双模",
            "wireless": "无线", "pro": "Pro", "ultra": "Ultra", "se": "SE",
            "fr4定位板": "FR4定位板", "abs键帽": "ABS键帽", "pbt键帽": "PBT键帽"}


def split_variants(data: dict, normalizer: Normalizer) -> list[Variant]:
    model = data["product_id"]
    blocks = data.get("variant_specs", [])
    colors = [normalizer.corrected("color_family", b.get("color_name", "")).strip() for b in blocks]
    known_colors = {compact(color): color for b, color in zip(blocks, colors)
                    if color and not b.get("switch_name")}
    parts = []
    prefixes = defaultdict(set)
    for index, block in enumerate(blocks):
        name = switch_name(block.get("switch_name", ""))
        for prefix, specs in _parts(block):
            raw = {k: v for k, v in block.items() if k != "specs"}
            raw.update(block_index=index, field_prefix=prefix)
            # 「黑色款质感」与明确的配色「黑色」只标识同一个维度。
            color = colors[index] or (known_colors.get(prefix, "") if not name else "")
            if prefix == compact(color):
                prefix = ""
            identity = (compact(name), compact(color), _details(block, specs, normalizer))
            if prefix:
                prefixes[identity].add(prefix)
            parts.append((identity, name, color, prefix, raw, specs))

    by_key = {}
    for identity, name, color, prefix, raw, specs in parts:
        # 仅有一个明确前缀时，允许同轴同色的无前缀异名块归入它。
        if name and not prefix and len(prefixes[identity]) == 1:
            prefix, = prefixes[identity]
        key = (*identity, prefix)
        if key not in by_key:
            features = [_DISPLAY.get(v, v.replace("mah", "mAh")) for v in (prefix, *identity[2])]
            label = " · ".join(dict.fromkeys(filter(None, (name, color, *features))))
            digest = hashlib.sha256(encode(key).encode()).hexdigest()[:12]
            stem = re.sub(r"[^\w]+", "_", identity[0] or identity[1] or "config").strip("_")
            by_key[key] = Variant(f"{model}__{stem}_{digest}", label or "配置未注明", name, color)
        by_key[key].raw_keys.append(raw)
        by_key[key].specs.extend(specs)
    if not by_key:
        return [Variant(f"{model}__base", "基础记录（待细分轴体）")]
    return list(by_key.values())


def match_variant(cards: list[Variant], name: str, source: str | None, color: str = "") -> Variant | None:
    target = compact(switch_name(name))
    candidates = [card for card in cards if target and compact(card.switch) == target]
    if color:
        candidates = [v for v in candidates if compact(v.color) == compact(color)]
    if len(candidates) > 1:
        candidates = [v for v in candidates if source in v.sources]
    return candidates[0] if len(candidates) == 1 else None


def bind_clips(cards: list[Variant], groups: list[dict]):
    for group in groups:
        if group.get("variant_type") != "switch" or group.get("attribution_status") != "attributed":
            continue
        name = group["variant_label"]
        for clip in group["clips"]:
            if clip.get("needs_attribution") or clip.get("attribution_status") in (
                "unattributed", "multi_switch_ambiguous"
            ):
                continue
            if compact(switch_name(clip.get("attributed_switch") or name)) != compact(switch_name(name)):
                continue
            card = match_variant(cards, name, clip.get("source_id"), group.get("color_name", ""))
            if card:
                card.clips.append(clip)

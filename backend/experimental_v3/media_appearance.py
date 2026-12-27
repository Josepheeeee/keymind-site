"""从台账与本机照片生成键盘外观。颜色仅用于渲染，不回写商品事实。"""

import re

import numpy as np
from PIL import Image

from .media_manifest import DEFAULT_COLOR, media_dir, touch, validate_media_name
from .schema import KEYBOARD_SCHEMA


# 每套依次为外壳、主键区、功能区、强调键。先查配色名，再查型号。
_PALETTES = (
    (r"复古|retro|vintage", ("#b6ab94", "#eae2ce", "#ada48f", "#ae5632")),
    (r"粉|樱|pink|rose", ("#de9da9", "#ffe2e7", "#f1afbb", "#c85875")),
    (r"紫|芋|purple|violet|lilac", ("#9686b6", "#eee7ff", "#beb1df", "#7453ad")),
    (r"蓝|冰川|blue|navy", ("#426789", "#dcecf7", "#89b2d2", "#3267a6")),
    (r"绿|青|薄荷|green|mint", ("#547767", "#e1eee4", "#96bba6", "#29775b")),
    (r"橙|黄|orange|yellow", ("#cb9159", "#fff0cc", "#f2c675", "#d66227")),
    (r"红|red", ("#994046", "#fae6db", "#dc9d96", "#bb2939")),
    (r"黑|极夜|black|onyx", ("#1d2024", "#32363c", "#50555c", "#e8ac64")),
    (r"灰|银|gr[ae]y|silver", ("#797e85", "#cfd1d4", "#9ea3ab", "#46526d")),
    (r"白|white|ivory", ("#deddd6", "#faf9f5", "#e3e5e7", "#79918d")),
)
_NEUTRAL = ("#938f80", "#f5f0e5", "#c9c6b9", "#557762")
_ROLES = ("case_color", "alpha_color", "mod_color", "accent_color")


def _fallback(color_key, model_name):
    for text in (color_key, model_name):
        if not text or text == DEFAULT_COLOR:
            continue
        for pattern, colors in _PALETTES:
            if re.search(pattern, text, re.I):
                return colors
    return _NEUTRAL


def _legend(alpha):
    """用相对亮度比较纯黑、纯白字的 WCAG 对比度，取较大的一项。"""
    rgb = np.array(list(bytes.fromhex(alpha[1:]))) / 255
    linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    luminance = linear @ [.2126, .7152, .0722]
    return "#000000" if (luminance + .05) / .05 >= 1.05 / (luminance + .05) else "#ffffff"


def _keyboard_samples(photo):
    """用边框估计棚拍底色，保留被外壳包围的白色键帽。"""
    small = photo.convert("RGB")
    small.thumbnail((240, 160), Image.Resampling.BOX)
    rgb = np.asarray(small, dtype=np.float32)
    border = np.concatenate((rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]))
    bg = np.median(border, axis=0)
    keep = rgb.min(axis=2) < 246
    if (np.abs(border - bg).max(axis=1) < 15).mean() > .65:
        keep &= np.abs(rgb - bg).max(axis=2) > 18
    # 横纵两个方向均有前景包围时视为键盘内部，避免白键被误当作棚底。
    def enclosed(mask):
        left = np.logical_or.accumulate(mask, axis=1)
        right = np.logical_or.accumulate(mask[:, ::-1], axis=1)[:, ::-1]
        return left & right

    keep = enclosed(keep) & enclosed(keep.T).T
    if keep.mean() < .05:
        keep[:] = True
    y, x = np.nonzero(keep)
    # 轻微裁掉外围散点，降低角落水印对分区位置的影响。
    def relative(values):
        low, high = np.percentile(values, [1, 99])
        return (values - low) / max(1, high - low)

    return rgb[keep], relative(x), relative(y)


def _clusters(pixels):
    """每通道量化为 16 档，以高频且互异的色块为初值做加权聚类。"""
    bins = (pixels.astype(np.int32) // 16) @ [256, 16, 1]
    _, index, counts = np.unique(bins, return_inverse=True, return_counts=True)
    colors = np.column_stack([np.bincount(index, channel) for channel in pixels.T]) / counts[:, None]
    seeds = []
    for i in np.argsort(-counts, kind="stable"):
        if counts[i] < len(pixels) * .002 and seeds:
            break
        if all(np.linalg.norm(colors[i] - c) > 38 for c in seeds):
            seeds.append(colors[i])
            if len(seeds) == 7:
                break
    centers = np.array(seeds)
    for _ in range(6):
        labels = ((colors[:, None] - centers) ** 2).sum(axis=2).argmin(axis=1)
        previous = centers.copy()
        for i in range(len(centers)):
            part = labels == i
            if part.any():
                centers[i] = np.average(colors[part], axis=0, weights=counts[part])
        if np.allclose(previous, centers):
            break
    return centers, labels[index]


def _photo_colors(photo):
    pixels, x, y = _keyboard_samples(photo)
    centers, labels = _clusters(pixels)

    def dominant(region, exclude=()):
        counts = np.bincount(labels[region], minlength=len(centers))
        choices = counts.copy()
        choices[list(exclude)] = 0
        if choices.max() < max(1, counts.sum() * .08):
            return int(counts.argmax())
        return int(choices.argmax())

    edge = np.minimum.reduce([x, 1 - x, y, 1 - y])
    alpha = dominant((x > .22) & (x < .72) & (y > .25) & (y < .73))
    case = dominant(edge < .055)
    mod = dominant((edge > .07) & ((x < .20) | (x > .8) | (y > .74)), (case, alpha))
    # 强调键通常较小，排除稀疏压缩噪声并优先选择有辨识度的饱和色。
    frequency = np.bincount(labels, minlength=len(centers)) / len(labels)
    saturation = np.ptp(centers, axis=1)
    score = (saturation + 10) * np.minimum(1, frequency / .015)
    others = [i for i in range(len(centers)) if i not in (case, alpha, mod) and frequency[i] >= .004]
    accent = max(others, key=score.__getitem__) if others else int(score.argmax())
    return tuple("#" + bytes(centers[i].round().astype(np.uint8)).hex() for i in (case, alpha, mod, accent))


def make_appearance(hardware: dict, color_key: str, model_name: str, photo=None) -> dict:
    """缺失的硬件参数使用渲染默认值，防止混入其他台账字段。"""
    if photo is None:
        colors = _fallback(color_key, model_name)
    elif isinstance(photo, Image.Image):
        colors = _photo_colors(photo)
    else:
        with Image.open(photo) as image:
            colors = _photo_colors(image)
    result = dict(zip(_ROLES, colors))
    result.update(
        layout_pct=max(60, min(100, round(hardware.get("layout_pct") or 75))),
        has_knob=hardware.get("has_knob") in (True, "true"),
        has_screen=hardware.get("has_screen") in (True, "true"),
        legend_color=_legend(result["alpha_color"]), studio_bg="#faf9f5", manual_override=False,
    )
    for key, default in (("case_material", "plastic"), ("keycap_profile", "cherry")):
        value = hardware.get(key)
        result[key] = value if value in KEYBOARD_SCHEMA[key].enum_values else default
    return result


def refresh_appearance(entry: dict, directory, *, force=False, hardware=None):
    previous = entry["appearance_3d"]
    if previous["manual_override"] and not force:
        return
    photo = None
    if sha := entry["selected_photo_sha"]:
        name = f"{sha}.webp"
        if not validate_media_name(name):
            raise ValueError("主图文件名无效")
        photo = media_dir(directory) / "photos" / name
    try:
        geometry = previous if hardware is None else hardware
        updated = make_appearance(geometry, entry["color_key"], entry["model_name"], photo)
    except OSError:
        # 本机文件被移走或损坏时保留选图记录，继续处理其他型号。
        entry["status"] = "needs_review"
        touch(entry)
        return
    if updated != previous:
        entry.update(appearance_3d=updated, studio_render_sha=None)
        touch(entry)

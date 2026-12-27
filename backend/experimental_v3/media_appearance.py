"""从台账与本机照片生成键盘外观。颜色仅用于渲染，不回写商品事实。"""

import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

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
_LAYOUTS = Path(__file__).resolve().parents[2] / "frontend/public/models/keyboard3d/layouts"
_MODEL_LAYOUTS = {
    "60": 60, "61": 60, "65": 65, "68": 65, "75": 75, "82": 75, "84": 75, "820": 75,
    "80": 80, "87": 80, "870": 80, "98": 98, "99": 98, "1800": 98, "980": 98,
    "100": 100, "104": 100, "108": 100,
}


def _infer_layout(model_name):
    if "tkl" in model_name.lower():
        return 80
    for number in re.findall(r"\d+", model_name):
        # 一部分系列以 30xx、50xx 或 31xx 标注键数，其他型号不做数字子串猜测。
        if len(number) == 4 and number.startswith(("30", "31", "50", "51")):
            number = number[1:].lstrip("0")
        if number in _MODEL_LAYOUTS:
            return _MODEL_LAYOUTS[number]
    return 75


@lru_cache(maxsize=6)
def _layout(name):
    try:
        data = json.loads((_LAYOUTS / f"ansi-{name}.json").read_text(encoding="utf-8"))
        return [r["keys"] for r in data["rows"]]
    except (OSError, ValueError, KeyError):
        # 仅部署后端、缺少模型资源时仍可提供分区配色。
        return []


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
    small.thumbnail((1600, 1600), Image.Resampling.BOX)
    rgb = np.asarray(small, dtype=np.float32)
    border = np.concatenate((rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]))
    bg = np.median(border, axis=0)
    clean = (np.abs(border - bg).max(axis=1) < 15).mean() > .65
    keep = np.abs(rgb - bg).max(axis=2) > 18 if clean else rgb.min(axis=2) < 246
    # 排除边缘水印和孤立亮点，保留与主体相连的细边框。
    y = np.flatnonzero(keep.mean(axis=1) > .06)
    x = np.flatnonzero(keep.mean(axis=0) > .06)
    if x.size and y.size:
        bounds = np.s_[y[0]:y[-1]+1, x[0]:x[-1]+1]
        rgb, keep = rgb[bounds], keep[bounds]
    height, width = keep.shape
    frontal = clean and width >= 150 and 1.7 <= width / height <= 4.3 and keep.mean() >= .55
    # 横纵两个方向均有前景包围时视为键盘内部，避免白键被误当作棚底。
    def enclosed(mask):
        left = np.logical_or.accumulate(mask, axis=1)
        right = np.logical_or.accumulate(mask[:, ::-1], axis=1)[:, ::-1]
        return left & right

    keep = enclosed(keep) & enclosed(keep.T).T
    if keep.mean() < .05:
        keep[:] = True
    return rgb, keep, frontal


def _clusters(pixels, separation=38):
    """每通道量化为 16 档，以高频且互异的色块为初值做加权聚类。"""
    bins = (pixels.astype(np.int32) // 16) @ [256, 16, 1]
    _, index, counts = np.unique(bins, return_inverse=True, return_counts=True)
    colors = np.column_stack([np.bincount(index, channel) for channel in pixels.T]) / counts[:, None]
    seeds = []
    for i in np.argsort(-counts, kind="stable"):
        if counts[i] < len(pixels) * .002 and seeds:
            break
        if all(np.linalg.norm(colors[i] - c) > separation for c in seeds):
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


def _hex(rgb):
    return "#" + bytes(rgb.round().astype(np.uint8)).hex()


def _matrix_bounds(light, margin, low, high):
    """以默认内缩为起点，检测长边的明暗突变，适应窄边框并去掉桌面投影。"""
    d = np.abs(np.diff(light, axis=0)).mean(axis=1)
    a, b = round(len(light) * low), round(len(light) * high)

    def peak(edge):
        i = a + int(np.argmax(edge[a:b]))
        return i + 1 if edge[i] > 10 else round(len(light) * margin)

    return peak(d), len(light) - peak(d[::-1])


def _has_gradient(samples):
    """判断相邻字母是否连续变色，避免把大块双色分区误作渐变。"""
    for row in ("QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"):
        colors = np.array([samples["KC_" + key] for key in row])
        span = np.linalg.norm(colors[-1] - colors[0])
        steps = np.linalg.norm(np.diff(colors, axis=0), axis=1)
        if span > 48 and np.median(steps) >= 4 and steps.max() < .35 * span:
            return True
    return False


def _key_samples(rgb, rows, has_knob):
    """用模具的键位、键宽确定采样区。官图上的导航间隔和 F 分组间隔允许小幅变化。"""
    light = rgb.mean(axis=2)
    left, right = _matrix_bounds(light.T, .045, .012, .055)
    top, bottom = _matrix_bounds(light, .055, .028, .115)
    width = max(k["x"] + k["w"] for row in rows for k in row)
    depth = max(k["y"] + k["h"] for row in rows for k in row)
    px, py = (right - left) / width, (bottom - top) / depth

    def scores(keys, origins, pitches):
        # 同行键缝处应有突变，键面中间应较平整。只用行中段以避开上下倒角。
        cy = top + (keys[0]["y"] + .5) * py
        band = light[round(cy - .32 * py):round(cy + .2 * py)]
        delta = np.abs(np.diff(band, axis=1)).mean(axis=0)
        strength = np.convolve(np.minimum(delta, 60), np.ones(max(1, round(px * .085))), "same")

        def edges(xs):
            return strength[np.rint(xs).astype(int).clip(0, len(strength) - 1)].mean(axis=-1)

        x = origins[..., None] + pitches[..., None] * np.array([k["x"] for k in keys])
        return edges(x) - edges(x + pitches[..., None] / 2)

    starts, scales = np.meshgrid(np.arange(left - .1 * px, left + .1 * px),
                                np.linspace(.945 * px, 1.025 * px, 48))
    score = sum(scores(row[:-1], starts, scales) for row in rows[-5:-1])
    i = score.argmax()
    start, pitch = starts.flat[i], scales.flat[i]
    shifts = {}
    if len(rows) == 6:
        offsets = np.arange(-.95 * px, .35 * px)
        for first in (1, 5, 9):
            group = rows[0][first:first + 4]
            best = (scores(group, start + offsets, pitch) - np.abs(offsets) / px * 8).argmax()
            shifts.update((k["keyId"], offsets[best]) for k in group)

    samples = {}
    for row in rows:
        for key in row:
            name = key["keyId"]
            u = key["x"] + key["w"] / 2
            cx = start + pitch * u + shifts.get(name, 0)
            if name == "KC_DEL" and has_knob and width == 16:
                cx -= pitch
            elif key["x"] >= width - 1 or (width == 16 and name in {"KC_UP", "KC_DOWN", "KC_LEFT"}):
                cx = right - (width - u) * pitch
            elif name == "KC_FN" and width == 16:
                # 紧凑配列的右 Alt / Fn 经常缩窄到 1u。
                cx -= .25 * pitch
            cy = top + py * (key["y"] + key["h"] / 2)
            # 只读键帽中心偏右的内区，避开左上角字符。深色键取低分位削弱反光。
            area = rgb[round(cy - .23 * py):round(cy + .15 * py),
                       round(cx - .21 * px):round(cx + .25 * px)]
            color = np.median(area, axis=(0, 1))
            if color.mean() < 100:
                color = np.percentile(area, 15, axis=(0, 1))
            samples[name] = color
    colors = np.array(list(samples.values()))
    centers, labels = _clusters(colors, separation=75)
    # 渐变套件保留逐键中值，不强行切成几条色带。
    if len(centers) < 6 and not _has_gradient(samples):
        for i in range(len(centers)):
            group = labels == i
            # 成片浅色容易过曝，少量强调键则取中位色，避免侧墙阴影改变色相。
            if group.any():
                colors[group] = np.percentile(colors[group], 20 if group.sum() >= 6 else 50, axis=0)
    return {key: _hex(value) for key, value in zip(samples, colors)}


def _photo_colors(photo, layout_pct, has_knob):
    rgb, keep, frontal = _keyboard_samples(photo)
    h, w = keep.shape
    # 聚类只需要稀疏样本，逐键内区仍保留原图分辨率。
    step = max(1, w // 300)
    iy, ix = np.nonzero(keep[::step, ::step])
    if not len(ix):
        iy, ix = np.nonzero(keep)
        step = 1
    pixels = rgb[iy * step, ix * step]
    x, y = ix * step / w, iy * step / h
    edge = np.minimum.reduce([x, 1 - x, y, 1 - y])
    rim = pixels[(edge >= .015) & (edge <= .045)]
    key_colors = {}
    if frontal:
        name = next(n for cutoff, n in ((62, "60"), (70, "65"), (78, "75"), (90, "tkl"),
                                       (99, "1800"), (100, "104")) if layout_pct <= cutoff)
        rows = _layout(name)
        if rows and len(rim):
            key_colors = _key_samples(rgb, rows, has_knob)
            _, labels = _clusters(rim)
            case = _hex(np.percentile(rim[labels == np.bincount(labels).argmax()], 30, axis=0))

            def group(keys):
                return Counter(key_colors[k] for k in keys if k in key_colors).most_common(1)[0][0]

            alpha = group("KC_" + c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
            mod = group(("KC_TAB", "KC_CAPS", "KC_LSFT", "KC_LCTL", "KC_BSPC", "KC_RSFT"))
            accent = group(("KC_ESC", "KC_ENT", "KC_SPC"))
            return (case, alpha, mod, accent), key_colors

    centers, labels = _clusters(pixels)

    def dominant(region, exclude=()):
        counts = np.bincount(labels[region], minlength=len(centers))
        choices = counts.copy()
        choices[list(exclude)] = 0
        if choices.max() < max(1, counts.sum() * .08):
            return int(counts.argmax())
        return int(choices.argmax())

    alpha = dominant((x > .22) & (x < .72) & (y > .25) & (y < .73))
    case = dominant(edge < .055)
    mod = dominant((edge > .07) & ((x < .20) | (x > .8) | (y > .74)), (case, alpha))
    # 强调键通常较小，排除稀疏压缩噪声并优先选择有辨识度的饱和色。
    frequency = np.bincount(labels, minlength=len(centers)) / len(labels)
    saturation = np.ptp(centers, axis=1)
    score = (saturation + 10) * np.minimum(1, frequency / .015)
    others = [i for i in range(len(centers)) if i not in (case, alpha, mod) and frequency[i] >= .004]
    accent = max(others, key=score.__getitem__) if others else int(score.argmax())
    return tuple(_hex(centers[i]) for i in (case, alpha, mod, accent)), key_colors


def make_appearance(hardware: dict, color_key: str, model_name: str, photo=None) -> dict:
    """缺失的硬件参数使用渲染默认值，防止混入其他台账字段。"""
    layout_pct = max(60, min(100, round(hardware.get("layout_pct") or _infer_layout(model_name))))
    has_knob = hardware.get("has_knob") in (True, "true")
    key_colors = {}
    if photo is None:
        colors = _fallback(color_key, model_name)
    elif isinstance(photo, Image.Image):
        colors, key_colors = _photo_colors(photo, layout_pct, has_knob)
    else:
        with Image.open(photo) as image:
            colors, key_colors = _photo_colors(image, layout_pct, has_knob)
    result = dict(zip(_ROLES, colors))
    result.update(
        layout_pct=layout_pct, has_knob=has_knob, key_colors=key_colors,
        has_screen=hardware.get("has_screen") in (True, "true"),
        legend_color=_legend(result["alpha_color"]), studio_bg="#ffffff", manual_override=False,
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

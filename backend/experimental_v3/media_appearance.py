"""从台账与本机照片生成键盘外观。颜色仅用于渲染，不回写商品事实。"""

import io
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import numpy as np
from PIL import Image

from .media_manifest import DEFAULT_COLOR, clear_studio, media_dir, touch, validate_media_name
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


def _enclosed(mask):
    """横纵两个方向均有前景包围时视为键盘内部，避免白键被误当作棚底。"""
    def between(rows):
        left = np.logical_or.accumulate(rows, axis=1)
        right = np.logical_or.accumulate(rows[:, ::-1], axis=1)[:, ::-1]
        return left & right

    return between(mask) & between(mask.T).T


def _component_labels(mask):
    """原图上按行给连续段编号，再合并相邻行中重叠的段（四连通）。"""
    starts = mask.copy()
    starts[:, 1:] &= ~mask[:, :-1]
    runs = np.cumsum(starts, dtype=np.int32).reshape(mask.shape)
    parent = np.arange(runs[-1, -1] + 1, dtype=np.int32)
    runs[~mask] = 0
    # 两段首次重叠的位置必是其中一段的起点。
    link = mask[:-1] & mask[1:] & (starts[:-1] | starts[1:])
    a, b = runs[:-1][link], runs[1:][link]
    while np.any(a != b):
        np.minimum.at(parent, np.maximum(a, b), np.minimum(a, b))
        while not np.array_equal(parent, roots := parent[parent]):
            parent = roots
        a, b = parent[a], parent[b]
    return parent[runs]


def _fill_holes(mask):
    """只把连到图像边缘的底色当作背景，避免跨过白边连接分离的轴体。"""
    labels = _component_labels(~mask)
    outside = np.zeros(labels.max() + 1, dtype=bool)
    outside[labels[[0, -1], :]] = True
    outside[labels[:, [0, -1]]] = True
    outside[0] = False
    return ~outside[labels]


def _main_component(mask, *, strict):
    labels = _component_labels(_fill_holes(mask))
    sizes = np.bincount(labels.ravel())
    if len(sizes) == 1:
        return None
    sizes[0] = 0
    index = sizes.argmax()
    area = sizes[index]
    main = labels == index
    ys = np.flatnonzero(main.any(axis=1))
    xs = np.flatnonzero(main.any(axis=0))
    bounds = np.s_[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
    sizes[index] = 0
    if strict:
        # 分离的小图标可裁掉，框内角标、第二块键盘及多字横幅仍拒收。
        other = sizes >= .0005 * area
        if (other.sum() > 6 or sizes.max() >= .12 * area or sizes[other].sum() >= .15 * area
                or other[labels[bounds]].any()):
            return None
        if other.any():
            cols = np.flatnonzero(other[labels].any(axis=0))
            if cols[-1] - cols[0] + 1 > .55 * (xs[-1] - xs[0] + 1):
                return None
    return bounds, main


def _main_bounds(mask):
    """按连续行列内的前景总量找主体，忽略零星压缩噪点和分离的小色块。"""
    def band(rows):
        counts = rows.sum(axis=1)
        active = counts > max(2, .03 * counts.max())
        bands = np.flatnonzero(np.diff(np.r_[False, active, False])).reshape(-1, 2)
        return slice(*max(bands, key=lambda b: counts[b[0]:b[1]].sum(), default=(0, 0)))

    y = band(mask)
    return y, band(mask[y].T)


def _straight_edges(mask, tolerance):
    # 只看边缘中间六成，用五点中值忽略一两像素的毛刺。
    span = mask.shape[1]
    middle = mask[:, span // 5:span * 4 // 5]
    for side in (middle, middle[::-1]):
        edge = side.argmax(axis=0)
        smooth = np.median(np.lib.stride_tricks.sliding_window_view(edge, 5), axis=1)
        if np.ptp(smooth) > tolerance:
            return False
    return True


class Topdown(NamedTuple):
    image: Image.Image
    left: int
    top: int
    body: np.ndarray

    @property
    def aspect_ratio(self):
        h, w = self.body.shape
        return w / h


def _trim_shadow(rgb, left, top, body, background):
    """通过几何门禁后，剔除从白底缓慢变暗、到浅色外壳突然变亮的棚拍投影。"""
    h, w = body.shape

    def edges(strip, start, span):
        line = strip.mean(axis=(1, 2))

        def shadow(profile, offset):
            band = profile[max(0, offset - round(.06 * h)):offset + round(.17 * h)]
            steps = np.diff(band)
            strong = np.flatnonzero(np.abs(steps) > 12)
            if not strong.size:
                return 0
            i = strong[0]
            inset = max(0, offset - round(.06 * h)) + i + 1 - offset
            if (steps[i] > 0 and inset > .025 * h and band[i] < 200
                    and band[0] - band[i] > 45 and np.max(steps[:i], initial=0) < 10):
                return inset
            return 0

        def light_rim(profile, offset):
            # 反侧的白色边框可能接近棚底，按连续亮度变化找回其外沿。
            lo = max(0, offset - round(.06 * h))
            rim = np.flatnonzero(profile[lo:offset] < background - 6)
            return lo + rim[0] - offset if rim.size else 0

        end = len(line) - start - span
        a, b = shadow(line, start), shadow(line[::-1], end)
        if a or b:
            a = a or light_rim(line, start)
            b = b or light_rim(line[::-1], end)
        return start + a, start + span - b

    y0, y1 = edges(rgb[:, left + w // 5:left + 4 * w // 5], top, h)
    x0, x1 = edges(rgb[top + h // 5:top + 4 * h // 5].transpose(1, 0, 2), left, w)
    if (x0, y0, x1, y1) == (left, top, left + w, top + h):
        return left, top, body
    return x0, y0, np.ones((y1 - y0, x1 - x0), dtype=bool)


def analyze_topdown(photo: Image.Image | Path) -> Topdown | None:
    """采集、合成和 AI 质检共用原图上的白底、主体和四边判断。"""
    try:
        if isinstance(photo, Image.Image):
            image = photo if photo.mode == "RGB" else photo.convert("RGB")
        else:
            with Image.open(photo) as source:
                image = source.convert("RGB")
    except (OSError, SyntaxError, EOFError, Image.DecompressionBombError):
        return None

    if image.width < 280 or not image.height:
        return None
    rgb = np.asarray(image)
    border = np.concatenate((rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]))
    bg = np.median(border, axis=0).astype(np.float32)
    if bg.min() < 236 or (np.abs(border - bg).max(axis=1) <= 18).mean() < .78:
        return None

    diff = np.abs(rgb - bg).max(axis=2)
    foreground = diff > 16
    component = _main_component(foreground, strict=True)
    if component is None:
        return None
    (y, x), main = component

    # 再收紧一圈近白棚底，保留外壳包围的浅色键面。侧边也要检查，以排除正面梯形透视。
    mask = _enclosed((diff[y, x] >= 26) & main[y, x])
    rows, cols = _main_bounds(mask)
    body = mask[rows, cols]
    h, w = body.shape
    if w < 280 or not 1.85 <= w / h <= 4.1 or body.mean() < .78:
        return None
    if not _straight_edges(body, .045 * h) or not _straight_edges(body.T, .045 * h):
        return None

    # 找回浅色外沿时，附近的独立色块不能参与投影测量或进入成图。
    detached = foreground & ~main
    if detached.any():
        rgb = rgb.copy()
        rgb[detached] = bg
    left, top, body = _trim_shadow(rgb, x.start + cols.start, y.start + rows.start, body, bg.mean())
    h, w = body.shape
    if w < 280 or not 1.85 <= w / h <= 4.1:
        return None
    body &= ~detached[top:top + h, left:left + w]
    return Topdown(image, left, top, body)


def is_clean_white_topdown(photo: Image.Image | Path) -> bool:
    return analyze_topdown(photo) is not None


def compose_real_topdown_studio(photo: Image.Image | Path | Topdown, width=960, height=600) -> bytes | None:
    """仅把干净的白底正俯拍合成为影棚 PNG。"""
    analysis = photo if isinstance(photo, Topdown) else analyze_topdown(photo)
    if analysis is None:
        return None
    image, left, top, body = analysis
    h, w = body.shape
    # 留两像素纯白余量参与抗锯齿缩放，比例按键盘自身计算。
    cutout = Image.new("RGB", (w + 4, h + 4), "white")
    crop = image.crop((left, top, left + w, top + h))
    cutout.paste(crop, (2, 2), Image.fromarray(body))
    scale = min(.84 * width / w, .78 * height / h)
    size = tuple(max(1, round(side * scale)) for side in cutout.size)
    canvas = Image.new("RGB", (width, height), "white")
    offset = ((width - size[0]) // 2, (height - size[1]) // 2)
    canvas.paste(cutout.resize(size, Image.Resampling.LANCZOS), offset)
    output = io.BytesIO()
    canvas.save(output, "PNG")
    return output.getvalue()


def layout_aspect_range(layout_pct: int) -> tuple[float, float]:
    for cutoff, bounds in ((62, (2.45, 3.35)), (70, (2.45, 3.45)), (78, (2.05, 2.85)),
                           (90, (2.20, 3.05)), (99, (2.45, 3.40))):
        if layout_pct <= cutoff:
            return bounds
    return 2.65, 3.60


def foreground_palette_distance(source_photo: Image.Image, generated_photo: Image.Image) -> float:
    """按占比匹配最接近的前景主色，返回加权 RGB 欧氏距离。"""
    def palette(photo):
        small = photo.convert("RGB")
        small.thumbnail((360, 360), Image.Resampling.BOX)
        rgb, keep, frontal = _keyboard_samples(small)
        # 深色棚底常与键缝同色，已定位的正面矩形内部不能再按棚底颜色剔除。
        if frontal:
            keep[:] = True
        pixels = rgb[keep & (rgb.min(axis=2) < 246)]
        if not len(pixels):
            return None
        colors, labels = _clusters(pixels)
        return colors, np.bincount(labels, minlength=len(colors)) / len(labels)

    source, generated = palette(source_photo), palette(generated_photo)
    if source is None or generated is None:
        return float("inf")
    a, weights_a = source
    b, weights_b = generated
    costs = np.linalg.norm(a[:, None] - b, axis=2)
    distance = 0.
    for index in costs.argsort(axis=None):
        i, j = divmod(index, len(b))
        weight = min(weights_a[i], weights_b[j])
        distance += weight * costs[i, j]
        weights_a[i] -= weight
        weights_b[j] -= weight
    return float(distance)


def _keyboard_samples(photo):
    """用边框估计棚拍底色，保留被外壳包围的白色键帽。"""
    small = photo.convert("RGB")
    small.thumbnail((1600, 1600), Image.Resampling.BOX)
    rgb = np.asarray(small, dtype=np.float32)
    border = np.concatenate((rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]))
    bg = np.median(border, axis=0)
    clean = (np.abs(border - bg).max(axis=1) < 15).mean() > .65
    keep = np.abs(rgb - bg).max(axis=2) > 18 if clean else rgb.min(axis=2) < 246
    component = _main_component(keep, strict=False)
    if component is None:
        return rgb, np.ones_like(keep), False
    bounds, main = component
    if clean or main.sum() > keep.sum() / 2:
        rgb, keep = rgb[bounds], main[bounds]
    height, width = keep.shape
    # 分离背板后斜拍的宽高比也可能接近正面，逐键定位前检查长边。
    frontal = (clean and width >= 150 and 1.7 <= width / height <= 4.3
               and keep.mean() >= .55 and _straight_edges(keep, .06 * height))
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


def _pigment(area):
    """按整像素亮度裁掉两端各 15%，避免把刻字、高光混成键帽色。"""
    pixels = area.reshape(-1, 3)
    trim = int(len(pixels) * .15)
    if trim:
        order = np.argsort(pixels.mean(axis=1), kind="stable")
        pixels = pixels[order[trim:-trim]]
    color = np.median(pixels, axis=0)
    return np.percentile(pixels, 25, axis=0) if color.mean() < 95 else color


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
    # 紧凑 75% 的方向区可能比空格行低半个键位，单独检测它的下沿。
    arrow_shift = 0
    if width == 16 and len(rows) == 6:
        _, lower = _matrix_bounds(light[:, round(right - 3 * pitch):right], .055, .028, .115)
        if 0 < lower - bottom <= .5 * py:
            arrow_shift = lower - bottom
    shifts = {}
    if len(rows) == 6:
        offsets = np.arange(-.95 * px, .35 * px)
        for first in (1, 5, 9):
            group = rows[0][first:first + 4]
            candidates = offsets
            if width == 16 and has_knob and first == 9:
                # 旋钮左侧给 Delete 留出一个键，防止 F12 采到 Delete 边缘。
                candidates = offsets[offsets <= -.35 * pitch]
            best = (scores(group, start + candidates, pitch) - np.abs(candidates) / px * 8).argmax()
            shifts.update((k["keyId"], candidates[best]) for k in group)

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
            if name in {"KC_LEFT", "KC_DOWN", "KC_RGHT", "KC_UP"}:
                cy += arrow_shift
            # 只读键帽中心偏右的内区，避开左上角字符。深色键取低分位削弱反光。
            area = rgb[round(cy - .23 * py):round(cy + .15 * py),
                       round(cx - .21 * px):round(cx + .25 * px)]
            samples[name] = _pigment(area)
    colors = np.array(list(samples.values()))
    centers, labels = _clusters(colors, separation=75)
    # 渐变套件保留逐键中值，不强行切成几条色带。
    if len(centers) < 6 and not _has_gradient(samples):
        for i in range(len(centers)):
            group = labels == i
            # 大片浅色取低分位抑制过曝。高饱和键即使成片也保留中位色。
            if group.any():
                level = 20 if group.sum() >= 6 and np.ptp(centers[i]) < 45 else 50
                colors[group] = np.percentile(colors[group], level, axis=0)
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
            body = rim[labels == np.bincount(labels).argmax()]
            case = _hex(np.percentile(body, 20 if body.mean() < 90 else 30, axis=0))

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
    grid = np.full(keep[::step, ::step].shape, -1, dtype=np.int8)
    grid[iy, ix] = labels

    def solid(i):
        # 键帽颜色经 3×3 腐蚀仍有实心区域，细长的 RGB 键缝则几乎全部消失。
        if saturation[i] < 45:
            return True
        patch = grid == i
        if min(patch.shape) < 3:
            return False
        core = np.lib.stride_tricks.sliding_window_view(patch, (3, 3)).all(axis=(-2, -1))
        return core.sum() >= .10 * patch.sum()

    if not solid(mod):
        mod = alpha
    others = [i for i in range(len(centers)) if i not in (case, alpha, mod)
              and frequency[i] >= .004 and solid(i)]
    accent = max(others, key=score.__getitem__, default=mod)
    # 无法定位单键时，仍从边缘读取深色外壳，避免键缝和桌面污染。
    body = pixels[(edge < .055) & (labels == case)]
    if len(body) and body.mean() < 90:
        centers[case] = np.percentile(body, 20, axis=0)
    for i in {alpha, mod, accent} - {case}:
        if saturation[i] >= 45:
            centers[i] = np.median(pixels[labels == i], axis=0)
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
        entry["appearance_3d"] = updated
        clear_studio(entry)
        touch(entry)

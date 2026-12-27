"""离线批处理用的图像编辑适配器。只有显式注入生成器才会执行图像编辑。"""

import base64
import hashlib
import io
import json
import logging
import os
from pathlib import Path
from urllib.parse import quote

import httpx
from PIL import Image

from .media_appearance import (
    analyze_topdown, compose_real_topdown_studio, foreground_palette_distance, layout_aspect_range,
)
from .media_pipeline import MAX_IMAGE_BYTES


_LOG = logging.getLogger(__name__)
_DEFAULTS = {
    "openai": ("gpt-image-1", "https://api.openai.com/v1"),
    "gemini": ("gemini-2.5-flash-image", "https://generativelanguage.googleapis.com/v1beta"),
}


def build_topdown_prompt(entry) -> str:
    """只使用台账明确提供的硬件事实，不能把渲染器补齐的默认值当作证据。"""
    facts = [str(entry[k]) for k in ("brand", "model_name") if entry.get(k)]
    hardware = entry.get("verified_hardware", entry.get("appearance_3d", entry))
    layout = hardware.get("layout_pct")
    if type(layout) is int and 60 <= layout <= 100:
        facts.append(f"{layout}% 配列")
    for key, label in (("has_knob", "旋钮"), ("has_screen", "小屏")):
        if type(hardware.get(key)) is bool:
            facts.append(("有" if hardware[key] else "无") + label)
    return (
        ("已核实信息为" + "、".join(facts) + "。" if facts else "")
        + "仅编辑参考照片中的这一把键盘，未知细节以原图为准，禁止凭空增减键位或硬件。"
        "逐键保留原配色、个性键帽图案（包括云朵和插画）、字符与字体风格、外壳形状和比例、"
        "边框倒角、品牌铭牌、指示灯、旋钮和小屏的真实细节。"
        "输出单张完整、居中、四周留白的 90° 正交正俯拍产品照（orthographic top-down）。"
        "四边严格水平或垂直，消除斜拍和透视畸变，背景为无缝纯白 #ffffff。"
        "移除桌面、杂物、手、水印、叠加文字、促销徽章和长投影，保留键盘本身的印刷内容。"
    )


def _image_bytes(response, provider):
    response.raise_for_status()
    content = bytearray()
    for chunk in response.iter_bytes(65536):
        content.extend(chunk)
        if len(content) > MAX_IMAGE_BYTES * 2:
            raise ValueError("图像编辑响应过大")
    if response.headers.get("content-type", "").startswith("image/") or content.startswith((b"\x89PNG", b"RIFF")):
        return bytes(content)
    data = json.loads(content)
    if provider == "openai":
        return base64.b64decode(data["data"][0]["b64_json"], validate=True)
    for candidate in data["candidates"]:
        for part in candidate.get("content", {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                return base64.b64decode(inline["data"], validate=True)
    raise ValueError("图像编辑未返回图片")


def make_generator(*, provider=None, model=None, transport=None, enabled=False):
    """由 CLI 显式启用。仅读取选定服务的密钥，不输出请求或响应内容。"""
    if not enabled:
        return None
    provider = provider or os.getenv("KEYMIND_TOPDOWN_PROVIDER")
    if not provider:
        provider = "gemini" if os.getenv("GEMINI_API_KEY") and not os.getenv("OPENAI_API_KEY") else "openai"
    if provider not in _DEFAULTS:
        raise ValueError("图像编辑服务仅支持 openai 或 gemini")
    key = os.getenv("KEYMIND_TOPDOWN_API_KEY") or os.getenv(provider.upper() + "_API_KEY")
    if not key:
        raise ValueError("缺少图像编辑服务密钥")
    default_model, default_url = _DEFAULTS[provider]
    model = model or os.getenv("KEYMIND_TOPDOWN_MODEL") or default_model
    base = (os.getenv("KEYMIND_TOPDOWN_BASE_URL") or default_url).rstrip("/")
    if not httpx.URL(base).path.strip("/"):
        base += "/v1" if provider == "openai" else "/v1beta"

    def generate(photo_bytes, prompt):
        with Image.open(io.BytesIO(photo_bytes)) as source:
            mime = Image.MIME[source.format]
        if provider == "openai":
            url = base + "/images/edits"
            kwargs = dict(headers={"Authorization": f"Bearer {key}"}, data={"model": model, "prompt": prompt},
                          files={"image": ("reference." + mime.split("/")[-1], photo_bytes, mime)})
        else:
            url = f"{base}/models/{quote(model, safe='')}:generateContent"
            inline = {"mimeType": mime, "data": base64.b64encode(photo_bytes).decode("ascii")}
            kwargs = dict(headers={"x-goog-api-key": key}, json={
                "contents": [{"parts": [{"text": prompt}, {"inlineData": inline}]}],
                "generationConfig": {"responseModalities": ["IMAGE"]},
            })
        with httpx.Client(transport=transport, timeout=120, trust_env=False) as client:
            with client.stream("POST", url, **kwargs) as response:
                return _image_bytes(response, provider)

    generate.model = f"{provider}/{model}"
    return generate


def _decode(data):
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("图像为空或过大")
    with Image.open(io.BytesIO(data), formats=("PNG", "WEBP", "JPEG")) as image:
        if image.width * image.height > 12_000_000 or getattr(image, "is_animated", False):
            raise ValueError("不支持超大图片或动图")
        image.verify()
    with Image.open(io.BytesIO(data)) as image:
        if image.has_transparency_data and image.convert("RGBA").getchannel("A").getextrema() != (255, 255):
            raise ValueError("图像有透明区域")
        image.thumbnail((2400, 2400))
        return image.convert("RGB")


def generate_ai_topdown(source_photo_path, entry, *, generator_fn=None, width=960, height=600,
                        max_attempts=2) -> tuple[bytes, dict] | None:
    """最多重试一次。拒绝的原始生成图只在内存中处理。"""
    if generator_fn is None:
        return None
    try:
        with Path(source_photo_path).open("rb") as stream:
            original = stream.read(MAX_IMAGE_BYTES + 1)
        if entry.get("selected_photo_sha") and hashlib.sha256(original).hexdigest() != entry["selected_photo_sha"]:
            return None
        source = _decode(original)
    except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError):
        return None
    prompt = build_topdown_prompt(entry)
    layout = entry.get("appearance_3d", entry).get("layout_pct")
    if type(layout) is not int or not 60 <= layout <= 100:
        return None
    low, high = layout_aspect_range(layout)
    for attempt in range(1, min(2, max_attempts) + 1):
        try:
            generated = _decode(generator_fn(original, prompt))
            analysis = analyze_topdown(generated)
            png = compose_real_topdown_studio(analysis, width, height) if analysis else None
            if not png:
                reason = "geometry_or_bg_failed"
            elif not low <= analysis.aspect_ratio <= high:
                reason = "aspect_ratio_mismatch"
            elif (distance := foreground_palette_distance(source, generated)) > 62.0:
                reason = "color_drift"
            else:
                with Image.open(io.BytesIO(png), formats=("PNG",)) as normalized:
                    normalized.verify()
                model = getattr(generator_fn, "model", None)
                return png, dict(model=model if isinstance(model, str) else "custom", attempts=attempt,
                                 aspect_ratio=analysis.aspect_ratio, color_distance=distance)
        except Exception as exc:
            # 外部适配器的异常可能包含用户密钥或完整请求，只记录异常类型。
            reason = type(exc).__name__
        _LOG.warning("AI 正俯拍第 %d 次未通过，%s", attempt, reason)
    return None

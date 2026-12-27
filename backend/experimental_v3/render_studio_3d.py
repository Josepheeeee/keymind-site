"""批量生成键盘影棚 WebP，依次尝试白底实拍、可选 AI 转正和本机 Three.js。"""

import argparse
import base64
import hashlib
import io
import json
import sys
import threading
from contextlib import ExitStack, contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from itertools import batched
from pathlib import Path

from PIL import Image, ImageStat

from .media_appearance import compose_real_topdown_studio
from .media_manifest import (
    atomic_write, edit_manifest, entry_key, load_manifest, media_dir, touch, validate_media_name,
)

DIST = Path(__file__).resolve().parents[2] / "frontend/dist"


def _webp(png: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(png), formats=("PNG",)) as source:
            source.verify()
        with Image.open(io.BytesIO(png), formats=("PNG",)) as source:
            image = source.convert("RGB")
            if source.has_transparency_data and source.convert("RGBA").getchannel("A").getextrema() != (255, 255):
                raise ValueError("影棚画面存在透明区域")
    except (OSError, SyntaxError, EOFError, Image.DecompressionBombError) as exc:
        raise ValueError("影棚返回的 PNG 为空或损坏") from exc
    # 分通道检验，避免把颜色分量不同的纯色背景误判为有效画面。
    if max(ImageStat.Stat(image).stddev) < 3:
        raise ValueError("影棚画面为空白或接近纯色，请检查 WebGL")
    output = io.BytesIO()
    image.save(output, "WEBP", quality=90)
    return output.getvalue()


def _regular(path):
    return path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1


def _photo_path(root, entry):
    name = f"{entry.get('selected_photo_sha')}.webp"
    if not validate_media_name(name):
        return None
    path = root / "photos" / name
    try:
        if not _regular(path) or path.resolve() != path:
            return None
    except (OSError, RuntimeError):
        return None
    return path


def _cover(root, entry, renderer_fn, ai_topdown_fn, prefer_real_topdown, width, height):
    prefer = entry.get("studio_prefer", "auto")
    appearance = entry["appearance_3d"]
    if prefer_real_topdown and prefer != "render_3d" and not appearance.get("manual_override"):
        path = _photo_path(root, entry)
        if path and prefer in ("auto", "real_topdown"):
            png = compose_real_topdown_studio(path, width=width, height=height)
            if png is not None:
                return _webp(png), "real_topdown", None
        if path and ai_topdown_fn is not None and prefer in ("auto", "ai_topdown"):
            try:
                result = ai_topdown_fn(path, entry, width=width, height=height)
                if result is not None:
                    png, meta = result
                    return _webp(png), "ai_topdown", meta["model"]
            except Exception as exc:
                print(f"AI 转正失败，改用 3D（{type(exc).__name__}）", file=sys.stderr)
    return _webp(renderer_fn(appearance.copy())), "render_3d", None


def render_entries(media_root, renderer_fn, *, model_id=None, limit=None, force=False, dry_run=False,
                   prefer_real_topdown=True, ai_topdown_fn=None, width=960, height=600):
    """renderer_fn(appearance_3d) 返回 PNG 字节。仅在写回时重读并锁住最新清单。"""
    root = media_dir(media_root)
    folder = root / "studio"
    if folder.resolve() != folder:
        raise ValueError("影棚目录不能指向其他目录")
    if limit is not None and limit < 0:
        raise ValueError("条目数不能为负数")
    if min(width, height) <= 0:
        raise ValueError("图片宽高必须为正整数")
    if dry_run:
        # 清单由原子替换发布，预览只读快照，避免 load_manifest 新建锁文件。
        path = root / "manifest.json"
        entries = json.loads(path.read_text(encoding="utf-8"))["entries"] if path.is_file() else {}
    else:
        entries = load_manifest(root)["entries"]
    selected = []
    for key, entry in entries.items():
        if model_id is not None and entry["model_id"] != model_id:
            continue
        name = f"{entry.get('studio_render_sha')}.webp"
        if not force and validate_media_name(name) and _regular(folder / name):
            continue
        selected.append(key)
    selected = selected[:limit]
    report = dict(selected=len(selected), rendered=0, stale=0)
    if dry_run:
        return report

    for batch in batched(selected, 16):
        # 把浏览器与编码耗时留在锁外。坏帧中止本批，不替换已有图片或引用。
        results = {}
        for key in batch:
            entry = entries[key]
            try:
                data, source, model = _cover(root, entry, renderer_fn, ai_topdown_fn,
                                             prefer_real_topdown, width, height)
            except ValueError as exc:
                raise ValueError(f"{key} 渲染失败，{exc}") from exc
            results[key] = (hashlib.sha256(data).hexdigest(), data, source, model)
        with edit_manifest(root) as current:
            for key, (sha, data, source, model) in results.items():
                latest = current["entries"].get(key)
                if latest is None or any(
                    latest.get(field) != entries[key].get(field)
                    for field in ("appearance_3d", "selected_photo_sha", "studio_render_sha", "studio_source",
                                  "studio_prefer", "ai_topdown_source_sha", "ai_topdown_model", "brand", "model_name")
                ):
                    report["stale"] += 1
                    continue
                path = folder / f"{sha}.webp"
                if not _regular(path) or path.stat().st_size != len(data) or path.read_bytes() != data:
                    atomic_write(path, data)
                latest.update(studio_render_sha=sha, studio_source=source, ai_topdown_model=model,
                              ai_topdown_source_sha=latest["selected_photo_sha"] if source == "ai_topdown" else None)
                touch(latest)
                report["rendered"] += 1
    return report


class _StaticHandler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript",
                      ".glb": "model/gltf-binary", ".webp": "image/webp"}

    def log_message(self, *args):
        pass


@contextmanager
def _studio_page(dist):
    if not (dist / "index.html").is_file():
        raise ValueError(f"缺少 {dist / 'index.html'}，请先运行 corepack pnpm --dir frontend build")
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise RuntimeError("当前 Python 环境缺少 Playwright") from exc
    handler = partial(_StaticHandler, directory=dist)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as api, api.chromium.launch(headless=True, args=[
                "--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist",
            ]) as browser:
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/?studio-render=1")
                page.wait_for_function("window.__KM_STUDIO_READY__ === true")
                yield page
        except Error as exc:
            raise RuntimeError(f"Chromium 影棚渲染失败，请检查本机浏览器和 WebGL。{exc}") from exc
        finally:
            server.shutdown()
            thread.join()


def _capture(page, appearance, size):
    # Playwright 等待 Promise 完成，确保模型和木纹到齐后才读取降采样后的 PNG。
    frame = page.evaluate("async (arg) => await window.__KM_RENDER_STUDIO__(arg.appearance, arg.size)",
                          dict(appearance=appearance, size=size))
    prefix = "data:image/png;base64,"
    if not frame or not frame.get("dataUrl", "").startswith(prefix) or not frame.get("keyCount"):
        raise ValueError("浏览器未返回有效的键盘 PNG")
    if frame.get("fallback"):
        print("警告：部分 GLB 或纹理未加载，使用备用外观。请检查构建目录的 models/keyboard3d。", file=sys.stderr)
    png = base64.b64decode(frame["dataUrl"][len(prefix):], validate=True)
    expected = (size["width"], size["height"])
    with Image.open(io.BytesIO(png), formats=("PNG",)) as image:
        if image.size != expected or (frame.get("width"), frame.get("height")) != expected:
            raise ValueError("影棚输出尺寸与请求不一致")
    return png


def _ai_converter(args):
    from .media_pipeline import _catalog
    from .topdown_ai import generate_ai_topdown, make_generator

    generator = make_generator(provider=args.ai_provider, model=args.ai_model, enabled=args.enable_ai_topdown)
    # 外观中有从型号推断的配列和缺省的硬件开关。提示词只能引用台账证据。
    db = media_dir(args.media_dir).parent / "catalog_v3.db"
    facts = {entry_key(mid, color): values for mid, _, _, color, values in _catalog(db)} if db.is_file() else {}

    def convert(path, entry, **size):
        verified = facts.get(entry["entry_key"], {})
        return generate_ai_topdown(path, entry | {"verified_hardware": verified}, generator_fn=generator, **size)

    return convert


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--media-dir", type=Path, help="本机媒体清单目录")
    parser.add_argument("--dist-dir", type=Path, default=DIST, help="前端构建产物目录")
    parser.add_argument("--width", type=int, default=960)
    parser.add_argument("--height", type=int, default=600)
    parser.add_argument("--limit", type=int, help="最多处理的待渲染条目数")
    parser.add_argument("--model-id", help="只处理指定型号的条目")
    parser.add_argument("--force", action="store_true", help="重新渲染已有缩略图的条目")
    parser.add_argument("--force-3d", action="store_true", help="跳过实拍，使用 3D 生成缩略图，已有图需另加 --force")
    parser.add_argument("--enable-ai-topdown", action="store_true", help="允许将参考图发送到图像编辑服务，可能计费")
    parser.add_argument("--ai-provider", choices=("openai", "gemini"), help="本次图像编辑服务")
    parser.add_argument("--ai-model", help="本次图像编辑模型")
    parser.add_argument("--dry-run", action="store_true", help="只统计待处理数量，不启动浏览器")
    args = parser.parse_args(argv)
    try:
        with ExitStack() as stack:
            page = None

            def render(appearance):
                nonlocal page
                if page is None:
                    page = stack.enter_context(_studio_page(args.dist_dir))
                return _capture(page, appearance, dict(width=args.width, height=args.height))

            ai = None
            if args.enable_ai_topdown and not args.force_3d and not args.dry_run:
                try:
                    ai = _ai_converter(args)
                except ValueError:
                    print("图像编辑服务配置无效或缺少密钥，本次仅使用实拍和 3D。", file=sys.stderr)
            report = render_entries(args.media_dir, render, model_id=args.model_id, limit=args.limit,
                                    force=args.force, dry_run=args.dry_run, prefer_real_topdown=not args.force_3d,
                                    ai_topdown_fn=ai, width=args.width, height=args.height)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report))


if __name__ == "__main__":
    main()

"""使用本机 Three.js 影棚批量生成键盘 WebP 缩略图。"""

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

from .media_manifest import (
    atomic_write, edit_manifest, load_manifest, media_dir, touch, validate_media_name,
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
    image.save(output, "WEBP", quality=86)
    return output.getvalue()


def _regular(path):
    return path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1


def render_entries(media_root, renderer_fn, *, model_id=None, limit=None, force=False, dry_run=False):
    """renderer_fn(appearance_3d) 返回 PNG 字节。仅在写回时重读并锁住最新清单。"""
    root = media_dir(media_root)
    folder = root / "studio"
    if folder.resolve() != folder:
        raise ValueError("影棚目录不能指向其他目录")
    if limit is not None and limit < 0:
        raise ValueError("条目数不能为负数")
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
            try:
                data = _webp(renderer_fn(entries[key]["appearance_3d"].copy()))
            except ValueError as exc:
                raise ValueError(f"{key} 渲染失败，{exc}") from exc
            results[key] = (hashlib.sha256(data).hexdigest(), data)
        with edit_manifest(root) as current:
            for key, (sha, data) in results.items():
                latest = current["entries"].get(key)
                if latest is None or any(latest.get(field) != entries[key].get(field)
                                         for field in ("appearance_3d", "studio_render_sha")):
                    report["stale"] += 1
                    continue
                path = folder / f"{sha}.webp"
                if not _regular(path) or path.stat().st_size != len(data) or path.read_bytes() != data:
                    atomic_write(path, data)
                latest["studio_render_sha"] = sha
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media-dir", type=Path, help="本机媒体清单目录")
    parser.add_argument("--dist-dir", type=Path, default=DIST, help="前端构建产物目录")
    parser.add_argument("--width", type=int, default=960)
    parser.add_argument("--height", type=int, default=600)
    parser.add_argument("--limit", type=int, help="最多处理的待渲染条目数")
    parser.add_argument("--model-id", help="只处理指定型号的条目")
    parser.add_argument("--force", action="store_true", help="重新渲染已有缩略图的条目")
    parser.add_argument("--dry-run", action="store_true", help="只统计待处理数量，不启动浏览器")
    args = parser.parse_args(argv)
    if min(args.width, args.height) <= 0:
        parser.error("图片宽高必须为正整数")
    try:
        with ExitStack() as stack:
            page = None

            def render(appearance):
                nonlocal page
                if page is None:
                    page = stack.enter_context(_studio_page(args.dist_dir))
                return _capture(page, appearance, dict(width=args.width, height=args.height))

            report = render_entries(args.media_dir, render, model_id=args.model_id, limit=args.limit,
                                    force=args.force, dry_run=args.dry_run)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report))


if __name__ == "__main__":
    main()

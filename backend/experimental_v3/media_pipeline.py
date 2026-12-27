"""从只读台账初始化相册，按型号采集商品图，离线生成键盘外观。"""

import argparse
import csv
import hashlib
import io
import ipaddress
import json
import re
import socket
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from threading import Lock
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

import httpx
import numpy as np
from PIL import Image, ImageOps

from .media_appearance import make_appearance, refresh_appearance
from .media_manifest import (
    DEFAULT_COLOR, atomic_write, edit_manifest, entry_key, load_manifest,
    media_dir as resolve_media_dir, new_entry, normalize_color, set_selected_photo, summary, touch,
)

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / ".local/experimental_v3/catalog_v3.db"
SOURCES = ROOT / "docs/research/2026-12-24/sources.csv"
MAX_IMAGE_BYTES = 12 * 1024 * 1024
PRIORITY = {name: rank for rank, name in enumerate((
    "品牌官网", "品牌商品页", "品牌或零售商店", "RTINGS 评测摘要", "中关村在线", "太平洋产品库",
), 1)}


def _http_url(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme in ("http", "https") and parts.hostname
                and parts.username is None and parts.port in (None, 80, 443))
    except ValueError:
        return False


def load_sources(path=SOURCES):
    """同一链接只保留最高优先级，优先级相同则沿用原表顺序。"""
    sources = defaultdict(dict)
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            model = row["原表ID"].strip()
            kind = row["来源类型"].strip()
            url = row["公开来源链接（已去参数）"].strip()
            if not model or kind == "固件布局定义" or not _http_url(url):
                continue
            if ("." + urlsplit(url).hostname).endswith((".github.com", ".githubusercontent.com")):
                continue
            if url not in sources[model] or PRIORITY.get(kind, 7) < PRIORITY.get(sources[model][url], 7):
                sources[model][url] = kind
    return {model: sorted(((kind, url) for url, kind in pages.items()),
                          key=lambda pair: PRIORITY.get(pair[0], 7))
            for model, pages in sources.items()}


_DECORATION = re.compile(
    r"(?:^|[^a-z])(?:logos?|icons?|favicon|sprites?|avatars?|qr[-_ ]?codes?|qr|tracking|"
    r"thumb(?:nail)?s?|placeholder|spacer|pixel|loading)(?:[^a-z]|$)|二维码|头像|徽标", re.I,
)
_DIMENSIONS = re.compile(r"(?:^|[^\d])(\d{1,4})x(\d{1,4})(?:[^\d]|$)", re.I)
_WIDTH = re.compile(r"[?&](?:width|w)=(\d{1,5})(?:[&#]|$)|_(\d{2,5})x\.", re.I)


def _product_images(node):
    if isinstance(node, list):
        for child in node:
            yield from _product_images(child)
    elif isinstance(node, dict):
        types = node.get("@type", [])
        if isinstance(types, str):
            types = [types]
        if isinstance(types, list) and any(str(t).rsplit("/", 1)[-1].lower() == "product" for t in types):
            images = node.get("image", [])
            for image in images if isinstance(images, list) else [images]:
                if isinstance(image, dict):
                    image = image.get("contentUrl") or image.get("url")
                if isinstance(image, str):
                    yield image
        for child in node.values():
            yield from _product_images(child)


class _PhotoParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.featured = []
        self.images = []
        self.in_product_script = False

    def handle_starttag(self, tag, attrs):
        values = {key: text or "" for key, text in attrs}
        if tag == "meta":
            key = (values.get("property") or values.get("name", "")).lower()
            if key in {"og:image", "og:image:url", "og:image:secure_url", "twitter:image", "twitter:image:src"}:
                self.featured.append(values.get("content", ""))
        elif tag == "script":
            self.in_product_script = values.get("type", "").lower().split(";")[0].strip() == "application/ld+json"
        elif tag == "img":
            if any(_DECORATION.search(values.get(key, "")) for key in ("class", "id", "alt")):
                return
            for key, minimum in (("width", 320), ("height", 180)):
                size = re.fullmatch(r"(\d{1,5})(?:px)?", values.get(key, "").strip())
                if size and int(size[1]) < minimum:
                    return
            srcset = values.get("srcset", "")
            # 内嵌图片中的逗号属于编码本身，不能把后半段误当相对地址。
            options = re.split(r",\s+", srcset) if "data:" in srcset.lower() else srcset.split(",")
            for option in reversed(options):
                parts = option.split()
                if not parts or (len(parts) == 2 and re.fullmatch(r"\d{1,5}w", parts[1])
                                 and int(parts[1][:-1]) < 320):
                    continue
                self.images.append(parts[0])
            self.images.extend([values.get("data-src", ""), values.get("src", "")])

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_product_script = False

    def handle_data(self, data):
        if self.in_product_script:
            try:
                self.featured.extend(_product_images(json.loads(data)))
            except (ValueError, RecursionError):
                pass


def extract_image_urls(html, page_url):
    parser = _PhotoParser()
    parser.feed(html)
    parser.close()
    urls = {}
    for value in parser.featured + parser.images:
        if not value.strip() or value.startswith("#"):
            continue
        try:
            url = urldefrag(urljoin(page_url, value.strip())).url
        except ValueError:
            continue
        if not _http_url(url):
            continue
        path = unquote(urlsplit(url).path)
        if _DECORATION.search(path) or path.lower().endswith((".svg", ".svgz", ".ico")):
            continue
        size = _DIMENSIONS.search(path)
        if size and (int(size[1]) < 320 or int(size[2]) < 180):
            continue
        width = _WIDTH.search(url)
        if width and int(width[1] or width[2]) < 320:
            continue
        urls[url] = None
    return list(urls)


def _decode(data):
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("图片为空或超过 12 MB")
    try:
        formats = ("PNG", "JPEG", "WEBP", "GIF")
        with Image.open(io.BytesIO(data), formats=formats) as source:
            if source.width * source.height > 24_000_000:
                raise ValueError("图片超过 2400 万像素")
            source.verify()
        with Image.open(io.BytesIO(data), formats=formats) as source:
            photo = ImageOps.exif_transpose(source)
            width, height = photo.size
            if width < 320 or height < 180 or not 0.5 <= width / height <= 3.5:
                raise ValueError("图片过小或长宽比不适合展示键盘")
            if photo.has_transparency_data:
                layer = photo.convert("RGBA")
                photo = Image.new("RGB", photo.size, "white")
                photo.paste(layer, mask=layer.getchannel("A"))
            else:
                photo = photo.convert("RGB")
            if width > 1600:
                photo = photo.resize((1600, round(height * 1600 / width)), Image.Resampling.LANCZOS)
            photo.info.clear()
            return photo
    except (Image.DecompressionBombError, OSError, SyntaxError, EOFError, OverflowError) as exc:
        raise ValueError("图片不完整或格式不受支持") from exc


def _quality(photo, source_type):
    pixels = np.asarray(photo.resize((240, 135)), dtype=np.float32)
    low, high = np.percentile(pixels, [0.5, 99.5], axis=(0, 1))
    if pixels.std(axis=(0, 1)).max() < 5 or (high - low).max() < 12:
        raise ValueError("图片几乎为空白或纯色")
    border = np.concatenate([pixels[:5].reshape(-1, 3), pixels[-5:].reshape(-1, 3),
                             pixels[:, :5].reshape(-1, 3), pixels[:, -5:].reshape(-1, 3)])
    studio = border.mean() / 255 / (1 + border.std(axis=0).mean() / 30)
    detail = sum(np.abs(np.diff(pixels, axis=i)).mean() for i in (0, 1))
    ratio = photo.width / photo.height
    shape = max(0, 1 - max(1.4 - ratio, ratio - 2.4, 0))
    resolution = min(1, (photo.width * photo.height / 1_440_000) ** 0.5)
    score = (25 * resolution + 20 * shape + 20 * studio + 17 * min(1, detail / 30)
             + 3 * (7 - PRIORITY.get(source_type, 7)))
    return round(float(score), 2)


def store_photo(data, media_dir, *, source_url="", source_type="本地上传", origin="uploaded"):
    """下载和人工上传共用同一质检流程。哈希指向实际提供给浏览器的字节。"""
    photo = _decode(data)
    quality = _quality(photo, source_type)
    output = io.BytesIO()
    photo.save(output, format="WEBP", quality=90)
    content = output.getvalue()
    sha = hashlib.sha256(content).hexdigest()
    filename = f"{sha}.webp"
    path = resolve_media_dir(media_dir) / "photos" / filename
    # 同一张图可用于修复本地损坏的副本。只对比等长常规文件，避免跟随链接。
    intact = (path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1
              and path.stat().st_size == len(content) and path.read_bytes() == content)
    if not intact:
        atomic_write(path, content)
    return dict(sha256=sha, filename=filename, source_url=source_url, source_type=source_type,
                width=photo.width, height=photo.height, aspect_ratio=round(photo.width / photo.height, 4),
                quality_score=quality, rejected=False, origin=origin)


def _catalog(db_path):
    """按版本先取直接证据，再用共享参数补空；同色版本间按字段多数值聚合。"""
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        models = db.execute("""
            SELECT model_id,brand,model_name FROM product_models
            WHERE category='keyboard' ORDER BY model_id
        """).fetchall()
        for model, brand, name in models:
            versions = defaultdict(dict)
            colors = defaultdict(set)
            for version, key, number, text in db.execute("""
                SELECT v.version_id,a.canonical_key,a.value_norm_num,a.value_norm_str
                FROM product_versions v JOIN version_attributes a USING(version_id)
                WHERE v.model_id=? AND a.canonical_key IN
                      ('layout_pct','has_knob','has_screen','case_material','keycap_profile','color_family')
                ORDER BY v.version_id,a.inherited_from_model,a.attr_id
            """, (model,)):
                if key == "color_family":
                    colors[normalize_color(text)].add(version)
                    continue
                if key == "layout_pct":
                    if number is None or number < 60:
                        continue
                    # 台账中有全尺寸键数 101、104、108，模具最大为 100%。
                    value = min(round(number), 100)
                elif key in ("has_knob", "has_screen"):
                    if text not in ("true", "false") and number is None:
                        continue
                    value = text == "true" if text else bool(number)
                else:
                    if not text:
                        continue
                    value = text
                versions[version].setdefault(key, value)

            def consensus(ids):
                counts = defaultdict(Counter)
                for version in sorted(ids):
                    for key, value in versions[version].items():
                        counts[key][value] += 1
                return {key: values.most_common(1)[0][0] for key, values in counts.items()}

            hardware = consensus(versions)
            yield model, brand, name, DEFAULT_COLOR, hardware
            for color in sorted(colors.keys() - {DEFAULT_COLOR}):
                yield model, brand, name, color, hardware | consensus(colors[color])


def init_manifest(db_path=CATALOG, media_dir=None, *, force=False):
    root = resolve_media_dir(media_dir)
    rows = list(_catalog(db_path))
    with edit_manifest(root) as manifest:
        entries = manifest["entries"]
        for model, brand, name, color, hardware in rows:
            key = entry_key(model, color)
            entry = entries.get(key)
            if entry and entry["appearance_3d"]["manual_override"] and not force:
                continue
            if not entry:
                appearance = make_appearance(hardware, color, name)
                entries[key] = new_entry(model, brand, name, color, appearance)
                continue
            if (entry["brand"], entry["model_name"]) != (brand, name):
                entry.update(brand=brand, model_name=name)
                touch(entry)
            refresh_appearance(entry, root, hardware=hardware, force=force)
    return manifest


def extract_colors(media_dir=None, *, force=False, db_path=None):
    root = resolve_media_dir(media_dir)
    # 旧版清单已将未知配列填成 75。回查原台账才能区分默认值和真实 75%。
    catalog = Path(db_path) if db_path else root.parent / "catalog_v3.db"
    evidence = {}
    if db_path or catalog.is_file():
        evidence = {entry_key(model, color): hardware for model, _, _, color, hardware in _catalog(catalog)}
    with edit_manifest(root) as manifest:
        for key, entry in manifest["entries"].items():
            hardware = entry["appearance_3d"]
            if key in evidence:
                hardware = hardware | {"layout_pct": evidence[key].get("layout_pct")}
            refresh_appearance(entry, root, force=force, hardware=hardware)
    return manifest


class _Downloader:
    """共享连接池，逐跳检查页面、图片和重定向目标，限制响应大小与同站频率。"""

    def __init__(self, client, offline):
        self.client = client
        self.offline = offline
        self.lock = Lock()
        self.next_request = {}

    def _check_host(self, url):
        if not _http_url(url):
            raise ValueError("仅采集公开网页")
        host = httpx.URL(url).host
        if host.rstrip(".").lower().endswith(("localhost", ".local")):
            raise ValueError("跳过本机地址")
        try:
            ips = [ipaddress.ip_address(host)]
        except ValueError:
            if self.offline:
                return
            ips = [ipaddress.ip_address(item[4][0]) for item in
                   socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]
        if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
            raise ValueError("跳过非公网地址")
        if self.offline:
            return
        with self.lock:
            start = max(time.monotonic(), self.next_request.get(host, 0))
            self.next_request[host] = start + 0.4
        time.sleep(max(0, start - time.monotonic()))

    def read(self, url, limit):
        for attempt in range(2):
            try:
                for _ in range(5):
                    self._check_host(url)
                    with self.client.stream("GET", url) as response:
                        if response.has_redirect_location:
                            url = urljoin(url, response.headers["location"])
                            continue
                        if response.status_code >= 500:
                            break
                        if not response.is_success:
                            return None
                        data = bytearray()
                        for chunk in response.iter_bytes(64 * 1024):
                            data.extend(chunk)
                            if len(data) > limit:
                                return None
                        return bytes(data), str(response.url), response.encoding or "utf-8"
                else:
                    return None
            except (httpx.HTTPError, OSError):
                pass
            except (httpx.InvalidURL, ValueError):
                return None
            if not attempt and not self.offline:
                time.sleep(0.6)
        return None


def _collect(downloader, pages, root):
    candidates = {}
    visited = set()
    # 商店常有数百张推荐商品图，限制每页、每型号的下载量。
    for kind, page_url in pages[:8]:
        page = downloader.read(page_url, 3 * 1024 * 1024)
        if not page:
            continue
        data, base, encoding = page
        try:
            links = extract_image_urls(data.decode(encoding, "replace"), base)
        except (ValueError, LookupError, AssertionError):
            continue
        for url in links[:6]:
            if url in visited:
                continue
            visited.add(url)
            result = downloader.read(url, MAX_IMAGE_BYTES)
            if result:
                try:
                    item = store_photo(result[0], root, source_url=result[1], source_type=kind, origin="fetched")
                    candidates.setdefault(item["sha256"], item)
                except ValueError:
                    pass
            if len(candidates) >= 8 or len(visited) >= 18:
                return candidates
    return candidates


def fetch_photos(media_dir=None, sources_path=SOURCES, *, model_ids=None, limit=None, transport=None, force=False):
    """每个型号完成后合并一次。型号候选不自动认定为特定配色的实拍。"""
    root = resolve_media_dir(media_dir)
    sources = load_sources(sources_path)
    manifest = load_manifest(root)
    models = {e["model_id"]: e for e in manifest["entries"].values() if e["color_key"] == DEFAULT_COLOR}
    targets = []
    for model in models if model_ids is None else sorted(set(model_ids)):
        if model not in models:
            reason = "不在本机清单中"
        elif model not in sources:
            reason = "没有可采集的商品页，可在工作台手动补图"
        elif models[model]["appearance_3d"]["manual_override"] and not force:
            reason = "已手动保存外观，跳过自动采集"
        else:
            targets.append(model)
            continue
        if model_ids is not None:
            print(f"{model} {reason}", file=sys.stderr)
    with httpx.Client(transport=transport, timeout=httpx.Timeout(7, connect=4), trust_env=False,
                      headers={"User-Agent": "KeyMind/1.0"}) as client, ThreadPoolExecutor(3) as pool:
        downloader = _Downloader(client, offline=isinstance(transport, httpx.MockTransport))
        tasks = {pool.submit(_collect, downloader, sources[model], root): model for model in targets[:limit]}
        for task in as_completed(tasks):
            model = tasks[task]
            try:
                photos = task.result()
            except OSError:
                # 网络异常已在下载阶段隔离，保留本地落盘错误以便及时排查。
                raise
            except Exception as exc:
                print(f"{model} 采集失败，已跳过（{type(exc).__name__}）", file=sys.stderr)
                continue
            if not photos:
                print(f"{model} 未获取到通过质检的图片", file=sys.stderr)
                continue
            with edit_manifest(root) as manifest:
                entry = manifest["entries"][entry_key(model)]
                # 下载期间工作台可能已人工保存，须以落盘前重读的状态为准。
                if entry["appearance_3d"]["manual_override"] and not force:
                    continue
                for item in entry["candidates"]:
                    photos.pop(item["sha256"], None)
                if not photos and not force:
                    continue
                entry["candidates"].extend(photos.values())
                entry["candidates"].sort(key=lambda c: -c["quality_score"])
                if not entry.get("manual_selection"):
                    best = next((c for c in entry["candidates"] if not c["rejected"]), None)
                    if best:
                        set_selected_photo(entry, best["sha256"])
                        entry["status"] = "needs_review"
                if force or not entry.get("manual_selection"):
                    refresh_appearance(entry, root, force=force)
                touch(entry)
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media-dir", type=Path, help="本地相册目录")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, description in (
        ("init", "只读同步台账及默认配色"), ("fetch", "按型号采集候选图"),
        ("extract-colors", "从主图重新取色"), ("status", "查看相册覆盖情况"),
    ):
        sub = commands.add_parser(command, help=description)
        sub.add_argument("--media-dir", type=Path, default=argparse.SUPPRESS, help="本地相册目录")
        if command != "status":
            sub.add_argument("--force", action="store_true", help="允许自动重算手动外观")
        if command == "init":
            sub.add_argument("--db", type=Path, default=CATALOG, help="商品台账路径")
        if command == "extract-colors":
            sub.add_argument("--db", type=Path, help="回查配列证据，默认查找媒体目录上一级的 catalog_v3.db")
        if command == "fetch":
            sub.add_argument("--sources", type=Path, default=SOURCES, help="公开来源表路径")
            target = sub.add_mutually_exclusive_group(required=True)
            target.add_argument("--model-ids", nargs="+", help="型号编号，以空格或逗号分隔")
            target.add_argument("--limit", type=int, help="最多采集的型号数")
    args = parser.parse_args(argv)
    if args.command == "init":
        manifest = init_manifest(args.db, args.media_dir, force=args.force)
    elif args.command == "fetch":
        if args.limit is not None and args.limit <= 0:
            parser.error("型号数必须为正整数")
        if not load_manifest(args.media_dir)["entries"]:
            parser.error("请先运行 init 初始化台账")
        ids = {model for group in args.model_ids for model in group.split(",")} if args.model_ids else None
        manifest = fetch_photos(args.media_dir, args.sources, model_ids=ids, limit=args.limit, force=args.force)
    elif args.command == "extract-colors":
        manifest = extract_colors(args.media_dir, force=args.force, db_path=args.db)
    else:
        manifest = load_manifest(args.media_dir)
    print(json.dumps(summary(manifest), ensure_ascii=False))


if __name__ == "__main__":
    main()

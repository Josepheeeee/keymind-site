"""本机三路冷加载对照。首次运行按 tools/optimize_keyboard_glb.mjs 注释准备编码器。

在仓库根目录执行 .venv\\Scripts\\python.exe -m backend.bench_3d_coldstart。
每次从 Git 源文件重建对照及独立 Vite 包，不写 public 或 dist。每轮每组启动
全新 Chrome 进程，禁用 HTTP 缓存，交错次序。回环 HTTP 实发逐文件 gzip-5。
首帧计时从创建 canvas 到 renderOnce 返回。模块下载、GPU 读回及导出分别隔离。
可另加 --mbps 10 --rounds 3，模拟 10 Mbps 下行、30 ms 延迟，单独保存结果。
"""

import argparse
import base64
import gzip
import json
import math
import statistics
import subprocess
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".local/ui/glb_bench"
LIBS = ROOT / "frontend/node_modules/three/examples/jsm/libs"
PREFIX = "/models/keyboard3d/"
GROUPS = ("original", "meshopt", "draco")
NAMES = ("Original", "Meshopt", "Draco")
STANDARD = dict(
    layout_pct=75, keycap_profile="cherry", has_knob=True, has_screen=True,
    case_material="aluminum", case_color="#243549", alpha_color="#f8efda",
    mod_color="#92b2bc", accent_color="#ffac44",
    key_colors={"KC_E": "#ef8b67", "KC_A": "#366477", "KC_SPC": "#578496"},
)
BOARDS = {
    "standard": STANDARD,
    "moa": dict(STANDARD, keycap_profile="moa", has_screen=False, has_knob=False,
                case_color="#dac5ca", alpha_color="#fff2ef", mod_color="#b5a4c7",
                accent_color="#ae5477", key_colors={"KC_SPC": "#dab6c4"}),
}
RUN = """
async ({appearance, capture}) => {
  const start = performance.now();
  const {createKeyboardStudio} = await import("/bench.js");
  const moduleReady = performance.now();
  const canvas = document.createElement("canvas");
  document.body.append(canvas);
  const studio = createKeyboardStudio(canvas, appearance, {mode:"interactive", capture:true});
  studio.resize(1920, 1200);
  await studio.ready;
  const ready = performance.now();
  studio.renderOnce();
  const first = performance.now();
  const gl = canvas.getContext("webgl2");
  gl.readPixels(960, 600, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
  const synced = performance.now();
  if (studio.fallback || gl.isContextLost() || studio.board.layoutKind !== "75")
    throw new Error("Invalid keyboard render");
  const resources = performance.getEntriesByType("resource").map(
    ({name, encodedBodySize}) => [new URL(name).pathname, encodedBodySize]);
  const png = capture ? canvas.toDataURL("image/png").split(",")[1] : null;
  studio.dispose();
  return {moduleMs:moduleReady-start, readyMs:ready-moduleReady, frameMs:first-moduleReady,
          syncedMs:synced-moduleReady, totalMs:first-start, resources, png};
}
"""


def compress(data):
    return gzip.compress(data, compresslevel=5, mtime=0)


def prepare(source_ref):
    source = ["--source-ref", source_ref] if source_ref else []
    subprocess.run(["node", "tools/optimize_keyboard_glb.mjs", *source], cwd=ROOT, check=True)
    subprocess.run(["node", "tools/build_keyboard_bench.mjs"], cwd=ROOT, check=True)
    manifest = json.loads((OUT / "models.json").read_text())
    assets = {}
    for group in GROUPS:
        files = {PREFIX + p: OUT / group / p for p in manifest["paths"]}
        files["/bench.js"] = OUT / "bundles" / group / "bench.js"
        if group == "draco":
            for name in ("draco_decoder.wasm", "draco_wasm_wrapper.js"):
                files["/draco/" + name] = LIBS / "draco/gltf" / name
        assets[group] = {}
        for path, file in files.items():
            data = file.read_bytes()
            assets[group][path] = (len(data), compress(data))
    return manifest, assets


@contextmanager
def serve(files):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/":
                data = b'<!doctype html><link rel="icon" href="data:,"><body>'
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
            elif path in files:
                _, data = files[path]
                self.send_response(200)
                mime = {".glb": "model/gltf-binary", ".js": "text/javascript", ".wasm": "application/wasm"}
                self.send_header("Content-Type", mime[Path(path).suffix])
                self.send_header("Content-Encoding", "gzip")
            else:
                self.send_error(404)
                return
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def measure(api, files, board, image, mbps):
    with serve(files) as url, api.chromium.launch(
        channel="chrome", headless=True,
        args=["--enable-unsafe-swiftshader", "--disable-gpu-shader-disk-cache"],
    ) as browser:
        page = browser.new_page(viewport={"width": 1920, "height": 1200})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        cdp = page.context.new_cdp_session(page)
        cdp.send("Network.enable")
        cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})
        if mbps:
            cdp.send("Network.emulateNetworkConditions", {
                "offline": False, "latency": 30, "downloadThroughput": mbps * 125000, "uploadThroughput": -1,
            })
        page.goto(url)
        result = page.evaluate(RUN, {"appearance": BOARDS[board], "capture": bool(image)})
        if errors:
            raise RuntimeError(errors)
        png = result.pop("png")
        if image:
            image.write_bytes(base64.b64decode(png))
        resources = result.pop("resources")
        for path, size in resources:
            if size != len(files[path][1]):
                raise ValueError(f"gzip mismatch: {path}, {size}")
        paths = sorted(path for path, _ in resources if path.endswith(".glb"))
        space = "MOA_6_25u.glb" if board == "moa" else "R1_6_25u.glb"
        if not any(p.endswith(space) for p in paths) or len(set(paths)) != len(paths):
            raise ValueError(paths)
        expected = {p for p in files if not p.endswith(".glb")}
        if not expected.issubset(dict(resources)):
            raise ValueError("Decoder or bundle not requested")
        return browser.version, paths, result


def size(files, paths):
    return {"raw": sum(files[p][0] for p in paths), "gzip5": sum(len(files[p][1]) for p in paths)}


def compare(board):
    images = [Image.open(OUT / f"{board}_{g}.png").convert("RGB") for g in GROUPS]
    width, height = images[0].size
    if (width, height) != (1920, 1200) or np.std(np.asarray(images[0])) < 10:
        raise ValueError("Empty or invalid frame")
    sheet = Image.new("RGB", (3 * width, height + 96), "#172132")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=44)
    metrics = {}
    for i, (name, image) in enumerate(zip(NAMES, images)):
        diff = np.abs(np.asarray(image, dtype=np.float32) - np.asarray(images[0], dtype=np.float32))
        mse = float(np.mean(diff ** 2, dtype=np.float64))
        psnr = 10 * math.log10(255 ** 2 / mse) if mse else None
        metrics[GROUPS[i]] = dict(psnr=psnr, mae=float(diff.mean(dtype=np.float64)), maximum=int(diff.max()),
                                  pixelsAbove8=int(np.count_nonzero(diff.max(axis=2) > 8)))
        label = "Standard Cherry" if board == "standard" else "MOA"
        draw.text((i * width + 50, 22), f"{name}   /   75% {label}", font=font, fill="#ffffff")
        sheet.paste(image, (i * width, 96))
        if i:
            Image.fromarray(np.clip(diff * 10, 0, 255).astype("uint8")).save(
                OUT / f"diff10_{board}_{GROUPS[i]}.png")
    sheet.save(OUT / f"compare_{board}.png")
    return metrics


def report(data):
    print(f"Chrome {data['chrome']}, n={data['rounds']}, {data['mbps'] or 'loopback'} "
          f"({'Mbps, 30 ms' if data['mbps'] else 'unthrottled'}), bytes / ms / RGB")
    print("Group      All raw    gzip5    Extra JS raw/gz   External decoder raw/gz")
    for group, name in zip(GROUPS, NAMES):
        row = data["sizes"][group]
        print(f"{name:<9} {row['all']['raw']:>9} {row['all']['gzip5']:>9}   "
              f"{row['extraJs']['raw']:>6}/{row['extraJs']['gzip5']:<6}   "
              f"{row['decoder']['raw']:>6}/{row['decoder']['gzip5']}")
    print("75% board   Group     GLBs     raw    gzip5    import    ready   frame   sync    total    PSNR     MAE    Max")
    for board in BOARDS:
        for group, name in zip(GROUPS, NAMES):
            sizes = data["sizes"][group][board]
            med = data["medianMs"][board][group]
            pixel = data["pixels"][board][group]
            psnr = pixel["psnr"] or math.inf
            print(f"{board:<11} {name:<9} {len(data['paths'][board]):>3} {sizes['raw']:>8} {sizes['gzip5']:>8} "
                  f"{med['moduleMs']:>7.1f} {med['readyMs']:>7.1f} {med['frameMs']:>7.1f} "
                  f"{med['syncedMs']:>7.1f} {med['totalMs']:>7.1f} {psnr:>7.2f} {pixel['mae']:>8.5f} {pixel['maximum']:>4}")


def main(rounds, mbps, source_ref):
    manifest, assets = prepare(source_ref)
    paths, sizes, samples, medians, pixels = {}, {}, {}, {}, {}
    for group, files in assets.items():
        bundle = size(files, ["/bench.js"])
        base = size(assets["original"], ["/bench.js"])
        sizes[group] = dict(all=size(files, [p for p in files if p.endswith(".glb")]),
                            decoder=size(files, [p for p in files if p.startswith("/draco/")]),
                            extraJs={k: bundle[k] - base[k] for k in base})
    with sync_playwright() as api:
        for board in BOARDS:
            samples[board] = {g: [] for g in GROUPS}
            medians[board] = {}
            for r in range(rounds):
                # 轮换先后顺序，避免把启动顺序和编码方式绑定。
                offset = r % len(GROUPS)
                for group in GROUPS[offset:] + GROUPS[:offset]:
                    image = None if r else OUT / f"{board}_{group}.png"
                    version, loaded, timings = measure(api, assets[group], board, image, mbps)
                    if paths.setdefault(board, loaded) != loaded:
                        raise ValueError("模型请求集合不一致")
                    samples[board][group].append(timings)
                    print(f"{board} {r+1}/{rounds} {group}: {timings['frameMs']:.1f} ms", flush=True)
            for group, runs in samples[board].items():
                sizes[group][board] = size(assets[group], paths[board])
                medians[board][group] = {k: statistics.median(run[k] for run in runs) for k in runs[0]}
            pixels[board] = compare(board)
    data = dict(chrome=version, source=manifest["source"], rounds=rounds, mbps=mbps, boards=BOARDS,
                paths=paths, sizes=sizes, samplesMs=samples, medianMs=medians, pixels=pixels)
    name = f"results_{mbps}mbps.json" if mbps else "results.json"
    (OUT / name).write_text(json.dumps(data, indent=2), encoding="utf-8")
    report(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--mbps", type=int)
    parser.add_argument("--source-ref")
    args = parser.parse_args()
    if args.rounds < 1 or (args.mbps is not None and args.mbps < 1):
        parser.error("--rounds and --mbps must be positive")
    main(args.rounds, args.mbps, args.source_ref)

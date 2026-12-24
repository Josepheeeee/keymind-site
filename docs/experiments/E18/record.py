"""E18 本机采集页。不会读取百炼配置或向外网发送声音。"""

import json
import sys
import webbrowser
import wave
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

from evaluate import CASES, DATA, HERE, ROOT, latest, local_model, recognize, score

FILES = {
    "/": (HERE / "index.html", "text/html"),
    "/pcm.js": (ROOT / "frontend/public/pcm.js", "text/javascript"),
}


def save(folder, code, pcm, model):
    if code not in CASES or not 16000 <= len(pcm) <= 960000 or len(pcm) % 2:
        raise ValueError("无效录音")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / f"{code}-{datetime.now():%Y%m%d-%H%M%S-%f}.wav"
    with path.open("xb") as raw, wave.open(raw, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        audio.writeframes(pcm)
    result = {"file": path.name, "id": code, "model": "Zipformer" if model else None}
    if model:
        try:
            text = recognize(model, pcm, realtime=False)["text"]
            result.update(score(CASES[code], text))
        except Exception:
            result["error"] = "本次未得到完整定稿，请试听确认。"
    else:
        result["error"] = "本机模型未加载，可稍后回放。"
    path.with_suffix(".json").write_text(
        json.dumps(result, ensure_ascii=False), encoding="utf8"
    )
    rows = saved_rows(folder)
    lines = [
        "# E18 · 本机快速核对",
        "",
        f"已保存 {len(rows)}/{len(CASES)} 条。每题取最新一次，快速转写不计时。",
        "",
        "|编号|参考|本机转写|漏词或乱序|编辑数|",
        "|---|---|---|---|---|",
    ]
    for key, row in rows.items():
        got = row.get("text", "—").replace("|", "／").replace("\n", " ")
        check = row.get("error") or "、".join(row.get("missed", [])) or "—"
        lines.append(
            f"|{key}|{CASES[key]['text']}|{got}|{check}|{row.get('edits', '—')}|"
        )
    (folder / "quick.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    return result


def saved_rows(folder):
    rows = {}
    for code, path in latest(folder).items():
        meta = path.with_suffix(".json")
        rows[code] = (
            json.loads(meta.read_text(encoding="utf8"))
            if meta.exists()
            else {"file": path.name, "error": "缺转写"}
        )
    return rows


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; media-src blob:; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != self.server.address:
            return self.send_error(403)
        if self.path == "/cases":
            with self.server.write_lock:
                saved = saved_rows(self.server.folder)
            return self.reply(
                dict(
                    cases=list(CASES.values()),
                    saved=saved,
                    local=bool(self.server.model),
                )
            )
        if self.path not in FILES:
            return self.send_error(404)
        path, kind = FILES[self.path]
        self.reply(path.read_bytes(), kind)

    def do_POST(self):
        if (
            self.headers.get("Host") != self.server.address
            or self.headers.get("Origin") != "http://" + self.server.address
            or self.headers.get("Content-Type") != "application/octet-stream"
        ):
            return self.send_error(403)
        code = self.path.removeprefix("/save/")
        size = self.headers.get("Content-Length", "")
        if code not in CASES or not size.isdigit() or not 16000 <= int(size) <= 960000:
            return self.send_error(400)
        pcm = self.rfile.read(int(size))
        if len(pcm) != int(size) or len(pcm) % 2:
            return self.send_error(400)
        with self.server.write_lock:
            result = save(self.server.folder, code, pcm, self.server.model)
        self.reply(result)


def server(port, folder, model):
    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    http.write_lock = Lock()
    http.address = "127.0.0.1:" + str(http.server_port)
    http.folder, http.model = folder, model
    return http


if __name__ == "__main__":
    try:
        model = local_model()
    except (ImportError, ValueError, OSError):
        model = None
    with server(8918, DATA / "recordings", model) as http:
        print(f"http://{http.address}/", "Zipformer" if model else "仅录音", flush=True)
        if "--open" in sys.argv:
            webbrowser.open(f"http://{http.address}/")
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass

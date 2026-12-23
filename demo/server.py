"""KeyMind 电脑端内部 Demo。仅监听回环地址，不托管仓库目录。"""
import argparse
import getpass
import http.client
import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __package__:
    from . import intent
    from .asr import BLOCK, Utterance, Zipformer, deepseek_transcribe
else:
    import intent
    from asr import BLOCK, Utterance, Zipformer, deepseek_transcribe

ROOT = Path(__file__).resolve().parent
FILES = {'voice-journal.js', 'voice-journal.css', 'guide-flow.js', 'index.html', 'style.css', 'app.js', 'voice-control.js', 'guide.js', 'guide.css', 'chat-history.js', 'art.js', 'engine.js', 'session.js', 'speech.js',
         'directory.js', 'parts.js', 'store.css', 'store-extra.css', 'chat.css', 'store.js', 'rank-worker.js', 'live-search.js',
         'knowledge.js', 'key-sound.js', 'audition.js', 'audition.css', 'shelf.js', 'shelf.css', 'library.js', 'library.css', 'public/catalog.js'}
MIME = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'}
LABELS = {
    'local': '本机识别 · 音频仅在本机处理',
    'deepseek': 'DeepSeek 识别 · 语音分段发送至 DeepSeek',
    'browser': '浏览器识别 · 音频可能发送至浏览器服务',
}


class Recording:
    def __init__(self, recognizer):
        self.recognizer = recognizer
        self.seq = 0
        self.updated = time.monotonic()
        self.busy = False


class DemoServer(ThreadingHTTPServer):
    # 首屏同时请求脚本、样式和语音模式，留出并发连接队列。
    request_queue_size = 32

    def __init__(self, port, mode, factory=None, assistant=None, *, globex=True):
        self.globex = bool(globex and assistant)
        self.assistant = assistant
        self.slots = threading.BoundedSemaphore(3)
        self.mode = mode
        self.factory = factory
        self.recordings = {}
        self.lock = threading.Lock()
        super().__init__(('127.0.0.1', port), Handler)

    def service_actions(self):
        # 即使浏览器异常退出、取消请求丢失，也释放缓存。
        now = time.monotonic()
        with self.lock:
            for token, record in list(self.recordings.items()):
                if now - record.updated > 35:
                    del self.recordings[token]

    def handle_error(self, request, client_address):
        # 不将来自请求或服务商的内容写到终端。
        pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def respond(self, status, payload=None, mime='application/json'):
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Permissions-Policy', 'microphone=(self), camera=(), display-capture=()')
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        return self.headers.get('Host') in {
            f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}

    def do_GET(self):
        if not self.valid_host():
            return self.respond(403)
        path = self.path.partition('?')[0]
        if path == '/api/speech/info':
            return self.respond(200, {'mode': self.server.mode, 'label': LABELS[self.server.mode], 'globex': self.server.globex,
                                      'assistant': intent.MODEL if self.server.assistant else None})
        name = 'index.html' if path == '/' else path[1:]
        if not path.startswith('/') or name not in FILES:
            return self.respond(404)
        file = (ROOT.parent if name == 'public/catalog.js' else ROOT) / name
        if not file.is_file() or file.resolve() != file:
            return self.respond(404)
        self.respond(200, file.read_bytes(), MIME[file.suffix])

    def handle_intent(self):
        if self.server.assistant is None:
            return self.respond(404)
        length = self.headers.get('Content-Length', '')
        if (self.headers.get('Transfer-Encoding') or self.headers.get('Content-Type') != 'application/json'
                or not length.isascii() or not length.isdigit() or len(length) > 5 or not 0 < int(length) <= 12288):
            return self.respond(400)
        try:
            data = json.loads(self.rfile.read(int(length)))
            if not self.server.globex and isinstance(data, dict):
                data.pop('context', None)
            payload = intent.request_data(data)
        except (ValueError, RecursionError):
            return self.respond(400)
        if not self.server.slots.acquire(blocking=False):
            return self.respond(429)
        try:
            answer = intent.interpret(self.server.assistant(payload), data['current'], payload=payload)
        except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, IndexError, RuntimeError):
            return self.respond(502)
        finally:
            self.server.slots.release()
        return self.respond(200, answer)

    def do_POST(self):
        host = self.headers.get('Host')
        if not self.valid_host() or self.headers.get('Origin') != f'http://{host}':
            return self.respond(403)
        mode = self.server.mode
        if mode == 'browser' or self.headers.get('X-KeyMind-Mode') != mode:
            return self.respond(403)
        if self.path == '/api/intent':
            return self.handle_intent()
        action = self.path.removeprefix('/api/speech/')
        if action not in {'open', 'audio', 'finish', 'cancel'} or self.path != '/api/speech/' + action:
            return self.respond(404)
        length = self.headers.get('Content-Length', '')
        if (self.headers.get('Transfer-Encoding') or not length.isdigit() or len(length) > 5
                or self.headers.get('Content-Type') != 'application/octet-stream'):
            return self.respond(400)
        size = int(length)
        if size > BLOCK or size % 2 or (action == 'audio' and size != BLOCK) or (
                action in {'open', 'cancel'} and size):
            return self.respond(400)
        data = self.rfile.read(size)
        if len(data) != size:
            return self.respond(400)
        recordings = self.server.recordings
        with self.server.lock:
            if action == 'open':
                if len(recordings) >= 3:
                    return self.respond(429)
                token = secrets.token_urlsafe(24)
                recordings[token] = Recording(self.server.factory())
                return self.respond(200, {'session': token})
            token = self.headers.get('X-KeyMind-Session')
            record = recordings.get(token)
            if record is None:
                return self.respond(410)
            if action == 'cancel':
                del recordings[token]
                return self.respond(200, {})
            if record.busy or str(record.seq) != self.headers.get('X-KeyMind-Sequence'):
                return self.respond(409)
            record.busy = True
            record.updated = time.monotonic()
        # 不持有全局锁等待识别；允许另一请求立即作废本轮。
        try:
            results = record.recognizer.accept(data, final=action == 'finish')
        except Exception:
            with self.server.lock:
                recordings.pop(token, None)
            return self.respond(502)
        with self.server.lock:
            if token not in recordings:
                return self.respond(410)
            record.seq += 1
            record.busy = False
            record.updated = time.monotonic()
            if action == 'finish':
                del recordings[token]
        self.respond(200, {'results': results})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-globex', action='store_true', help='关闭上下文工具路由，回到 1.3 的条件提取')
    parser.add_argument('--max-seconds', type=int, choices=(10, 15), default=15)
    parser.add_argument('--pause-ms', type=int, choices=(400, 700), default=700)
    parser.add_argument('--no-lookup', action='store_true', help='关闭云端知识路由，保留本地知识卡')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--mode', choices=LABELS)
    parser.add_argument('--model-dir', help='本地 Zipformer 14M int8 模型目录')
    args = parser.parse_args()
    if args.mode is None:
        args.mode = 'local' if args.model_dir else 'browser'
    if args.model_dir and args.mode != 'local':
        parser.error('--model-dir 仅用于本机识别，不能同时选择其他接收方')
    factory = assistant = None
    if args.mode == 'local':
        if not args.model_dir:
            parser.error('本机模式需用 --model-dir 指定模型目录')
        try:
            model = Zipformer(args.model_dir)
        except Exception:
            parser.error('请检查 14M int8 模型文件和 demo/requirements.txt 中的依赖')
        factory = lambda: Utterance(model=model)
    elif args.mode == 'deepseek':
        key = os.environ.get('DEEPSEEK_API_KEY', '').strip()
        if not key and sys.stdin.isatty():
            key = getpass.getpass('DeepSeek API 密钥（本次运行有效，不回显） ').strip()
        if not key:
            parser.error('请选择已配置 DeepSeek 语音服务的进程或明确改用其他模式')
        factory = lambda: Utterance(remote=lambda pcm: deepseek_transcribe(pcm, key), pause_blocks=args.pause_ms//100,
                                   max_seconds=args.max_seconds)
        assistant = lambda payload: intent.complete(payload, key, lookup=not args.no_lookup, globex=not args.no_globex)
    with DemoServer(args.port, args.mode, factory, assistant, globex=not (args.no_globex or args.no_lookup)) as server:
        if assistant:
            print('DeepSeek Flash 已启用，筛选文字、当前条件和分段语音将发至官方接口，按量计费。')
        print(f'KeyMind Demo  http://127.0.0.1:{server.server_port}/  {LABELS[args.mode]}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()

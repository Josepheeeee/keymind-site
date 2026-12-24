"""纯合成调度回放。仅启动无语音凭据的回环服务，输出逐项测量 JSON。"""
import argparse
import json
from pathlib import Path
import sys
import threading

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.server import DemoServer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--order', default='ABC', choices=('ABC', 'BCA', 'CAB', 'A', 'B', 'C'))
    args = parser.parse_args()
    with DemoServer(0, 'browser') as server, sync_playwright() as pw:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            browser = pw.chromium.launch(channel='chrome', headless=True)
            for mode in args.order:
                page = browser.new_page(viewport={'width': 1440, 'height': 960})
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                page.add_script_tag(path=str(Path(__file__).with_suffix('.js')))
                result = page.evaluate('mode => runScheduling(mode)', mode)
                print(json.dumps(dict(chrome=browser.version, **result), ensure_ascii=False), flush=True)
                page.close()
            browser.close()
        finally:
            server.shutdown()
            thread.join()


if __name__ == '__main__':
    main()

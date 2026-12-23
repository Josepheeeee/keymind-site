"""本机故障回归。真实回环 HTTP、AudioWorklet 与检索，输入为合成音轨和固定转写。"""
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.server import BLOCK, DemoServer


class Scripted:
    def __init__(self):
        self.mode = 'ok'
        self.entered = threading.Event()
        self.release = threading.Event()
        self.done = threading.Event()
        self.calls = 0

    def accept(self, data, final):
        self.calls += 1
        if self.mode == 'hold' or (self.mode == 'fault' and self.calls > 1):
            self.entered.set()
            if not self.release.wait(12):
                raise TimeoutError()
            self.done.set()
            if self.mode == 'fault':
                raise RuntimeError('模拟识别中断')
        return [{'id': 0, 'text': '500元以内', 'final': final}]


def wait_empty(server, start):
    while time.perf_counter() - start < 5:
        with server.lock:
            if not server.recordings:
                return round((time.perf_counter() - start) * 1000, 1)
        time.sleep(.005)
    raise AssertionError('服务端仍有语音会话')


def isolation(server, instances):
    def post(action, session='', seq=0):
        conn = HTTPConnection('127.0.0.1', server.server_port, timeout=10)
        try:
            headers = {'Origin': f'http://127.0.0.1:{server.server_port}',
                       'Content-Type': 'application/octet-stream', 'X-KeyMind-Mode': 'local',
                       'X-KeyMind-Sequence': str(seq), 'X-KeyMind-Session': session}
            conn.request('POST', '/api/speech/' + action, bytes(BLOCK if action == 'audio' else 0), headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    a = post('open')[1]['session']
    held = instances[-1]
    held.mode = 'hold'
    b = post('open')[1]['session']
    assert a != b
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(post, 'audio', a)
        try:
            assert held.entered.wait(3)
            assert post('audio', b, 1)[0] == 409
            assert post('audio', b)[0] == 200
            start = time.perf_counter()
            assert post('cancel', a)[0] == 200
            ms = round((time.perf_counter() - start) * 1000, 1)
            assert not held.done.is_set() and not pending.done()
            assert post('finish', b, 1)[0] == 200
        finally:
            held.release.set()
        assert pending.result()[0] == 410
    assert not server.recordings
    print(f'双会话 1/1，缺序 409，B 正常完成，取消 A 往返 {ms} ms，识别仍在执行，放行后迟到响应 410')


SYNTHETIC = """
(() => {
  window.SpeechRecognition = window.webkitSpeechRecognition = undefined;
  const probe = window.probe = {calls:0};
  document.addEventListener('click', event => {
    if (event.target.closest('#cancel')) probe.cancelled = performance.now();
  }, true);
  window.AudioContext = new Proxy(AudioContext, {construct(C, args) {
    return probe.ctx = new C(...args);
  }});
  navigator.mediaDevices.getUserMedia = async () => {
    probe.calls++;
    if (probe.deny) throw new DOMException('模拟拒绝','NotAllowedError');
    const out = probe.ctx.createMediaStreamDestination();
    const src = probe.ctx.createConstantSource();
    src.offset.value = .001;
    src.connect(out);
    src.start();
    probe.track = out.stream.getAudioTracks()[0];
    const stop = probe.track.stop.bind(probe.track);
    probe.track.stop = () => {
      stop();
      if (probe.track.readyState === 'ended') probe.ended = performance.now();
    };
    return out.stream;
  };
})();
"""


def browser_cases(server, instances):
    url = f'http://127.0.0.1:{server.server_port}'
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome', headless=True,
                                    args=['--mute-audio', '--use-fake-device-for-media-stream'])
        try:
            page = browser.new_page(permissions=[], viewport={'width': 1280, 'height': 800})
            page.set_default_timeout(6000)
            page.add_init_script(SYNTHETIC)
            errors = []
            statuses = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('response', lambda r: statuses.append(r.status) if r.url.endswith('/speech/audio') else None)
            print('Chrome', browser.version)
            for mode in ('deny', 'fault', 'disconnect', 'cancel', 'exit'):
                page.goto(url)
                page.locator('#store [data-act=guide]').click()
                expect(page.locator('#mode')).to_contain_text('本机识别')
                assert page.evaluate('probe.calls') == 0
                page.evaluate('value => probe.deny = value', mode == 'deny')
                server.factory = lambda: make(instances, mode)
                statuses.clear()
                start = time.perf_counter()
                page.locator('#mic').click()
                if mode != 'deny':
                    expect(page.locator('#count')).to_have_text('620 款')
                    assert page.evaluate('probe.calls === 1 && probe.track.readyState === "live"')
                    if mode == 'fault':
                        assert instances[-1].entered.wait(3)
                    start = time.perf_counter()
                    if mode == 'fault':
                        instances[-1].release.set()
                    elif mode == 'disconnect':
                        page.evaluate("probe.track.stop(); probe.track.dispatchEvent(new Event('ended'))")
                    elif mode == 'cancel':
                        page.locator('#cancel').click()
                    else:
                        page.goto(url + '/api/speech/info')
                released = wait_empty(server, start)
                if mode != 'exit':
                    page.wait_for_function("""probe.ctx.state === 'closed' &&
                        (!probe.track || probe.track.readyState === 'ended')""")
                    expect(page.locator('#historyCount')).to_be_empty()
                    if mode == 'cancel':
                        expect(page.locator('#count')).to_have_text('1000 款')
                        elapsed = page.evaluate('probe.ended - probe.cancelled')
                        assert elapsed >= 0
                        print(f'取消点击至音轨结束 {elapsed:.1f} ms')
                    else:
                        field = page.locator('#text')
                        expect(field).to_be_editable()
                        expect(field).to_have_value('' if mode == 'deny' else '500元以内')
                        expect(page.locator('#feedback')).to_contain_text(
                            {'deny':'权限', 'fault':'识别未完成', 'disconnect':'断开'}[mode])
                        if mode == 'fault':
                            assert 502 in statuses
                observed = round((time.perf_counter() - start) * 1000, 1)
                if mode in ('deny', 'fault', 'disconnect'):
                    field.fill('450元以内')
                    field.press('Enter')
                    expect(page.locator('#count')).to_have_text('513 款')
                label = '未开会话' if mode == 'deny' else f'服务会话清空观测 {released} ms'
                print(f'{mode} 1/1 {label}，完成状态核对 {observed} ms')
            assert not errors, errors
        finally:
            browser.close()


def make(instances, mode='ok'):
    instance = Scripted()
    instance.mode = mode
    instances.append(instance)
    return instance


def main():
    instances = []
    with DemoServer(0, 'local', lambda: make(instances)) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            isolation(server, instances)
            browser_cases(server, instances)
        finally:
            for instance in instances:
                instance.release.set()
            server.shutdown()
            thread.join()


if __name__ == '__main__':
    main()

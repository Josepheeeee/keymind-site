"""使用指定合成 WAV 驱动 Chrome 模拟麦克风。进程内只启动独立的本机识别服务。"""
import argparse
import hashlib
import sys
import threading
import tempfile
import wave
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.asr import Utterance, Zipformer
from demo.server import DemoServer
from demo.start_local import MODEL, cache_base, valid_cache


def prepare_commands(folder, path):
    with wave.open(str(path), 'wb') as output:
        output.setparams((1, 2, 16000, 0, 'NONE', ''))
        output.writeframes(bytes(16000))
        for name in ('Huihui0', 'Kangkang1', 'Huihui2'):
            with wave.open(str(folder / (name + '.wav'))) as clip:
                output.writeframes(clip.readframes(clip.getnframes()))
            output.writeframes(bytes(32000))
    return path


def audition(page, assistant):
    assistant.locator('[data-example="0"]').click()
    page.evaluate("""() => {
        window.heard = [];
        KeyMindSound.onChange(() => heard.push([KeyMindSound.activeId,
            document.querySelector('#state').textContent]));
    }""")
    assistant.locator('#mic').click()
    expect(assistant.locator('#reply')).to_contain_text('已停止试听', timeout=18000)
    events = page.evaluate('heard')
    assert events == [[key, '正在聆听'] for key in ('K01', None, 'K05', None)], events
    expect(assistant.locator('#count')).to_have_text('620 款')
    expect(assistant.locator('#filters [data-remove="maxFen"]')).to_contain_text('500')
    assistant.locator('#speak').click()
    expect(assistant.locator('#speak')).to_have_text('点击说话')
    print('连续模拟口令经本机识别后播放并停止，原条件保留', events)


def replay(port, wav, commands=False):
    # 测试页面只能打开刚创建的本机服务，且强制使用文件设备。
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome', headless=True, args=[
            '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream',
            '--use-file-for-fake-audio-capture=' + str(wav.resolve()) + '%noloop',
        ])
        page = browser.new_page(viewport={'width': 1440, 'height': 960})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(f'http://127.0.0.1:{port}/')
        page.locator('#store [data-act=guide]').click()
        assistant = page.locator('#assistant')
        expect(assistant).to_be_visible()
        expect(assistant.locator('#mode')).to_contain_text('本机识别')
        expect(assistant.locator('#count')).to_have_text('1000 款')
        expect(assistant.locator('#historyCount')).to_be_empty()
        if commands:
            audition(page, assistant)
            assert not errors, errors
            browser.close()
            return
        # 记下各次实时预览的总数、条件和主双卡，防止只有提交后才换款。
        page.evaluate("""() => {
          const root = document.querySelector('#assistant');
          const chip = key => root.querySelector('#filters [data-remove="'+key+'"]');
          window.trace = [];
          window.pendingChecks = [];
          window.sampleText = [];
          const observe = () => {
            const said = root.querySelector('#said').textContent.trim();
            if (root.querySelector('#state').textContent==='正在聆听' && window.sampleText.at(-1)!==said) {
              window.sampleText.push(said);
            }
            const count = root.querySelector('#count').textContent.trim();
            const max = chip('maxFen')?.textContent.trim() || '';
            const wireless = !!chip('wireless');
            if (count === '筛选中') {
              const status = root.querySelector('#searchStatus');
              const busy = !!status.getClientRects().length && status.textContent.includes('正在');
              const visible = [...root.querySelectorAll('#cards [data-id]')].some(c => c.getClientRects().length);
              const prior = window.pendingChecks.at(-1);
              if (!prior || prior.max!==max || prior.wireless!==wireless || !busy || visible) {
                window.pendingChecks.push({max,wireless,busy,visible});
              }
              return;
            }
            const pair = [...root.querySelectorAll('#cards [data-id]')]
              .filter(c => c.getClientRects().length).map(c => c.dataset.id).join(',');
            const last = window.trace.at(-1);
            if (!last || last.count!==count || last.max!==max || last.wireless!==wireless ||
                (count!=='1000 款' && last.pair!==pair)) {
              window.trace.push({count,max,wireless,pair});
            }
          };
          observe();
          new MutationObserver(observe).observe(root,{childList:true,characterData:true,subtree:true});
        }""")
        assistant.locator('#mic').click()
        try:
            page.wait_for_function("window.trace.at(-1)?.count==='513 款'", timeout=18000)
            expect(assistant.locator('#said')).to_contain_text('取消无线要求')
        finally:
            print('固定合成样本转写', page.evaluate('window.sampleText'))
        expect(assistant.locator('#historyCount')).to_be_empty()
        assistant.locator('#speak').click()
        expect(assistant.locator('#historyCount')).to_have_text('1')
        expect(assistant.locator('#count')).to_have_text('513 款')
        cards = assistant.locator('#cards [data-id]:visible')
        expect(cards).to_have_count(2)
        for index, key in enumerate(['K01', 'K05']):
            expect(cards.nth(index)).to_have_attribute('data-id', key)
        trace = page.evaluate('window.trace')
        pending = page.evaluate('window.pendingChecks')
        print(trace)
        print('检索等待状态', pending)
        assert pending and all(r['busy'] and not r['visible'] for r in pending), pending
        assert [(r['max'], r['wireless']) for r in pending] == [
            ('最高 500 元', False), ('最高 500 元', True),
            ('最高 450 元', True), ('最高 450 元', False)]
        assert [r['count'] for r in trace] == ['1000 款', '620 款', '310 款', '241 款', '513 款']
        assert [r['pair'] for r in trace[1:]] == ['K01,K05', 'K01,K02', 'K01,K03', 'K01,K05']
        assert [r['wireless'] for r in trace] == [False, False, True, True, False]
        assert [r['max'] for r in trace] == ['', '最高 500 元', '最高 500 元', '最高 450 元', '最高 450 元']
        assert not errors, errors
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audition', action='store_true', help='使用 -Audition 生成的指令目录')
    parser.add_argument('wav', type=Path, help='Huihui0.wav 合成音频')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='keymind-check-') as temp:
        wav = prepare_commands(args.wav, Path(temp) / 'commands.wav') if args.audition else args.wav
        run(parser, wav, args.audition)


def run(parser, wav, commands):
    expected = ('7238937c0e3c9ca99e7ee885489cd1febfe5725c1d291033ab48f97820952249' if commands else
                '0a09c154cc64000c1c5d6fe37e36c415bc7dee400a0a98475a908a18b6ed1eb2')
    if hashlib.sha256(wav.read_bytes()).hexdigest() != expected:
        parser.error('合成样本与固定版本不符，请勿上传或使用真人语音。')
    folder = cache_base() / MODEL
    if not valid_cache(folder):
        parser.error('先运行 python -B demo/start_local.py --prepare-only 准备缓存。')
    model = Zipformer(folder)
    with DemoServer(0, 'local', lambda: Utterance(model=model)) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            replay(server.server_port, wav, commands)
            assert not server.recordings
        finally:
            server.shutdown()
            worker.join()
    print('合成语音 → 本机识别 → 页面预览 → 确认通过')


if __name__ == '__main__':
    main()

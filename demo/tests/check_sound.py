"""本地桌面回归。验证合成键音的启停、互斥和文字指令，不采集麦克风或音频样本。"""
import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


INDEX = Path(__file__).resolve().parents[1] / 'index.html'

# 保留原生 Web Audio 的创建、播放和结束过程。只观察节点状态，不读取声道数据。
PROBE = """
(() => {
  const probe = window.soundProbe = {starts: 0, playing: new Set(), micCalls: 0};
  const blocked = () => {
    probe.micCalls++;
    throw Error('试听测试不允许使用麦克风');
  };
  if (navigator.mediaDevices) navigator.mediaDevices.getUserMedia = blocked;
  for (const key of ['SpeechRecognition', 'webkitSpeechRecognition']) {
    if (window[key]) window[key] = class { start() { blocked(); } };
  }
  const proto = AudioContext.prototype;
  const create = proto.createBufferSource;
  proto.createBufferSource = function (...args) {
    const node = create.apply(this, args);
    const start = node.start;
    node.start = function (...params) {
      const result = start.apply(this, params);
      if (this.buffer?.duration > 0) {
        const serial = ++probe.starts;
        probe.playing.add(serial);
        this.addEventListener('ended', () => probe.playing.delete(serial), {once: true});
      }
      return result;
    };
    return node;
  };
})();
"""


def check(page):
    store = page.locator('#store')
    assistant = page.locator('#assistant')
    cards = assistant.locator('#cards')
    field = assistant.locator('#text')

    def button(root, sku):
        return root.locator(f'button[data-listen="{sku}"]')

    def play(sku, action):
        before = page.evaluate('soundProbe.starts')
        action()
        # 切换后，前一款的源节点也必须结束，不能只改按钮和 activeId。
        page.wait_for_function("""([sku, before]) =>
            KeyMindSound.activeId === sku && soundProbe.starts > before &&
            soundProbe.playing.size > 0 && [...soundProbe.playing].every(n => n > before)
        """, arg=[sku, before])
        expect(page.locator(f'button[data-listen="{sku}"]:visible').first).to_have_attribute(
            'aria-pressed', 'true')
        expect(page.locator(f'[data-listen][aria-pressed=true]:not([data-listen="{sku}"])')).to_have_count(0)

    def stop(action):
        action()
        page.wait_for_function('KeyMindSound.activeId === null && !soundProbe.playing.size', timeout=800)
        expect(page.locator('[data-listen][aria-pressed=true]')).to_have_count(0)

    def submit(text):
        if not field.is_visible():
            assistant.locator('#type').click()
        field.fill(text)
        field.press('Enter')

    def unchanged():
        expect(assistant.locator('#count')).to_have_text('620 款')
        expect(assistant.locator('#filters [data-remove]')).to_have_count(1)
        expect(assistant.locator('#filters [data-remove="maxFen"]')).to_contain_text('500')
        pair = cards.locator('article[data-id]:visible')
        expect(pair).to_have_count(2)
        for index, sku in enumerate(('K01', 'K05')):
            expect(pair.nth(index)).to_have_attribute('data-id', sku)
        expect(assistant.locator('#pickCount')).to_have_text('0/2')

    expect(store).to_be_visible()
    assert page.evaluate('KeyMindSound.activeId === null && soundProbe.starts === 0')
    expect(button(store, 'K08')).to_be_disabled()
    first, second = button(store, 'K01'), button(store, 'K02')
    play('K01', first.click)
    stop(first.click)
    play('K01', first.click)
    play('K02', second.click)
    stop(store.locator('[data-act=guide]').click)

    expect(assistant).to_be_visible()
    assistant.locator('[data-example="0"]').click()
    unchanged()
    right = button(cards, 'K05')
    play('K05', right.click)
    stop(right.click)
    unchanged()
    play('K01', lambda: submit('听听左边这款'))
    expect(assistant.locator('#reply')).to_contain_text('雾白 75')
    unchanged()
    play('K05', lambda: submit('换右边听听'))
    expect(assistant.locator('#reply')).to_contain_text('紫藤 98')
    unchanged()
    stop(lambda: submit('停止试听'))
    # 切到打字模式也会中断声音，另查答复以确认停止指令本身已被识别。
    expect(assistant.locator('#reply')).to_contain_text('已停止试听')
    unchanged()
    assert page.evaluate('soundProbe.micCalls') == 0
    for phrase, side in [('听听左边这款','left'), ('换右边听听','right'),
                         ('停止试听','stop'), ('听听左右两款',None),
                         ('不要听右边这款',None), ('左边声音大吗',None),
                         ('放一下右边的键音','right'), ('我想听一下左边键盘的声音','left')]:
        assert page.evaluate('s=>KeyMindAudition.command(s)',phrase) == side, phrase
    for phrase, side in [('天天作遍这款','left'), ('换又敢听听','right')]:
        assert page.evaluate('s=>KeyMindAudition.command(s,true)',phrase) == side
        assert page.evaluate('s=>KeyMindAudition.command(s)',phrase) is None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--channel', default='chrome')
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.channel, headless=True, args=['--mute-audio'])
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 900}, permissions=[])
            page.set_default_timeout(5000)
            errors = []
            page.on('pageerror', lambda exc: errors.append(str(exc)))
            page.add_init_script(PROBE)
            page.goto(INDEX.as_uri())
            check(page)
            assert not errors, errors
            print('模拟试听回归通过', browser.version, 'Web Audio 节点启动数', page.evaluate('soundProbe.starts'))
        finally:
            browser.close()


if __name__ == '__main__':
    main()

"""桌面商品区与导购联动。只加载本地文件和本机测试服务，不录音、不调用云端。"""
from pathlib import Path
import sys
import threading

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.server import DemoServer


INDEX = Path(__file__).resolve().parents[1] / 'index.html'


def check(page):
    page.set_default_timeout(3500)
    ui = page.locator
    page.goto(INDEX.as_uri())
    page.evaluate('KeyMindStore.enable(true, true)')

    def snapshot():
        return page.evaluate('KeyMindStore.snapshot()')

    def update(**changes):
        page.evaluate('changes => KeyMindStore.update(changes)', changes)

    def status(**data):
        page.evaluate('data => KeyMindStore.status(data)', data)

    def geometry():
        page.evaluate('new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
        assert page.evaluate("""() => {
            const rect = s => document.querySelector(s)?.getBoundingClientRect();
            const answer = rect('#storeAnswer'), input = rect('.guide-dock input');
            const shelf = rect('#store .shelf');
            return answer.top > 0 && answer.bottom <= input.top && input.bottom <= innerHeight
                && (!shelf || shelf.bottom <= answer.top)
                && document.documentElement.scrollWidth <= innerWidth;
        }""")

    # 原先声控改完条件仍选中“全部”，再点“无数字区”会把两个相反条件相交。
    update(criteria=dict(snapshot()['criteria'], maxFen=50000, wireless='must'))
    expect(ui('.resultsLine')).to_contain_text('310 款')
    wireless = ui('[data-filter="无线"]')
    expect(wireless).to_have_attribute('aria-pressed', 'true')
    expect(ui('.resultsLine')).to_contain_text('500 元')
    ui('[data-filter="带数字区"]').click()
    assert snapshot()['total'] == 102
    update(criteria=snapshot()['criteria'])
    ui('[data-filter="无数字区"]').click()
    state = snapshot()
    assert state['criteria']['numpad'] is False and state['total'] == 208
    expect(wireless).to_have_attribute('aria-pressed', 'true')
    ui('#store [data-color="白色"]').click()
    update(criteria=dict(snapshot()['criteria'], maxFen=45000))
    expect(ui('#store [data-color="白色"]')).to_have_attribute('aria-pressed', 'true')
    assert snapshot()['criteria']['colors'] == ['白色']
    ui('#query').fill('K10001')
    update(criteria=dict(snapshot()['criteria'], maxFen=50000))
    assert snapshot()['query'] == 'K10001' and snapshot()['total'] == 0
    assert snapshot()['ids'] == []
    ui('[data-release="numpad"]').click()
    assert snapshot()['criteria']['numpad'] is None
    assert snapshot()['criteria']['wireless'] == 'must'
    ui('.zero [data-act=reset]').click()
    assert snapshot()['total'] == 1000
    assert snapshot()['criteria']['colors'] is None

    # 三列按视觉顺序定位。上排只露出少量按钮时，不把上排当作目标。
    assert snapshot()['visibleIds'] == ['K01', 'K02', 'K03']
    assert snapshot()['ids'] == ['K01', 'K03']
    page.evaluate("scrollBy(0, document.querySelector('.item').getBoundingClientRect().bottom - 72)")
    if page.viewport_size['height']==800:
        # 两排标题和卡片同样完整时先问清楚。再向上滚动，直到末排部分被挡。
        assert snapshot()['ids'] == []
        page.evaluate('scrollBy(0,-70)')
    assert snapshot()['ids'] == ['K04', 'K06']
    page.evaluate('scrollTo(0,0)')
    ui('#query').fill('K01')
    assert snapshot()['ids'] == ['K01']
    update(command='reset')
    assert snapshot()['total'] == 1000

    # 保留手选槽位，明确选定和加入分别生效。
    update(command='select', selected='K03')
    expect(ui('#store .item[data-selected=true] h2')).to_have_text('砂岩 65')
    assert snapshot()['picks'] == []
    update(picks=['K01', 'K03'])
    ui('[data-remove="0"]').click()
    update(picks=['K03', 'K02'])
    assert snapshot()['picks'] == ['K02', 'K03']
    assert snapshot()['selected'] == 'K03'

    # 用户说的话、进度、结论和异常提示各有位置，详情展开不挡对比栏。
    dock = ui('.guide-dock')
    expect(dock).to_contain_text('录音在此浏览器保留 7 天')
    journal = dock.get_by_role('button', name='录音诊断')
    journal.click()
    expect(ui('#voiceJournal')).to_be_visible()
    ui('#journalClose').click()
    status(live=True, transcript='想知道分贝是什么意思', stage='正在查知识库')
    expect(journal).to_be_disabled()
    expect(ui('#storeAnswer')).to_contain_text('想知道分贝是什么意思')
    expect(ui('#storeAnswer')).to_contain_text('正在查知识库')
    geometry()
    assert page.evaluate("""document.querySelector('.item .cardActions').getBoundingClientRect().bottom
        <= document.querySelector('#store .shelf').getBoundingClientRect().top""")
    status(text='dB 是分贝。\n这是详细依据。', notice='录音已到时，请核对文字。')
    expect(ui('#storeAnswer .conclusion')).to_be_visible()
    expect(ui('#storeAnswer .guidance')).to_be_visible()
    ui('#storeAnswer summary').click()
    geometry()
    ui('#storeAnswer .dismiss').click()
    expect(ui('#storeAnswer')).to_be_hidden()
    status(temporary=True)
    expect(journal).to_be_disabled()
    expect(dock).to_contain_text('临时对话')
    expect(dock).not_to_contain_text('保留')
    status(recordingEnabled=False)
    expect(journal).to_be_enabled()
    expect(dock).not_to_contain_text('7 天')

    # 换页后先清旧回复。置换列后，所选标志随商品移动。
    update(command='compare')
    assert snapshot()['ids'] == ['K02', 'K03']
    update(command='swap', picks=['K03', 'K02'])
    assert snapshot()['ids'] == ['K03', 'K02']
    expect(ui('.modelLine button').first).to_have_attribute('data-selected', 'true')
    status(text='两款价格不同。')
    geometry()
    ui('[data-act=overview]').click()
    expect(ui('#storeAnswer')).to_be_hidden()
    ui('[data-open="0"]').first.click()
    assert snapshot()['ids'] == ['K01']
    status(text='这款使用静音线性轴。', live=True, transcript='这个是什么意思')
    expect(ui('#detail #storeAnswer')).to_be_visible()
    ui('#detail [data-act=back]').click()
    ui('#toLibrary').click()
    assert snapshot()['ids'] == []
    status(text='dB 是分贝。')
    geometry()


def integration(page):
    # 用替身提供语音分段和模型输出，保留实际页面、服务端校验和会话提交。
    samples = {
        '预算五百，想要无线的': {'max': 500, 'wireless': 'must'},
        '这两把多花一百值吗': {'command': 'value'},
        '我要第二款': {'tool':'propose_action','command':'select','target':'right','evidence':'我要第二款'},
        '我想要右边这款': {'command': 'select', 'target': 'right'},
        '帮我选左边的': {'command': 'select', 'target': 'left'},
        '对比一下': {'command': 'compare'},
        '换个位置': {'command': 'swap'},
        '返回候选': {'command': 'back'},
        '我要带数字区的': {'numpad': True},
        '换一批': {'command': 'next'},
        '改成四百五': {'max': 450},
    }
    ui = page.locator
    with DemoServer(0, 'deepseek', assistant=lambda data: samples[data['本次输入']]) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            ui('#talk').wait_for()
            ui('.guide-dock .journal').click()
            ui('#journalEnabled').uncheck()
            ui('#journalClose').click()
            expect(ui('#storePrivacy')).to_contain_text('不保存录音')
            page.evaluate("""() => {
                window.KeyMindSpeech = {start:async options => {
                    let id = 0;
                    window.say = text => options.onResult({id:id++, text, final:true});
                    return {finish:async()=>{}, cancel(){}};
                }};
            }""")
            ui('#talk').click()

            def say(text, answer):
                page.evaluate('text => say(text)', text)
                expect(ui('#storeAnswer .heard')).to_contain_text(text)
                expect(ui('#storeAnswer .stage')).not_to_contain_text('正在理解')
                expect(ui('#storeAnswer .conclusion')).to_contain_text(answer)
                return page.evaluate('KeyMindStore.snapshot()')

            assert say('预算五百，想要无线的', '310 款')['total'] == 310
            expect(ui('#storeAnswer .stage')).to_contain_text('筛选商品')
            assert say('这两把多花一百值吗', '哪两')['picks'] == []
            assert say('我要第二款', '暮蓝 98')['selected'] == 'K02'
            assert say('选雾白75', '雾白 75')['selected'] == 'K01'
            assert say('我想要右边这款', '砂岩 65')['selected'] == 'K03'
            assert say('加', '已加入对比')['picks'] == ['K03']
            assert say('帮我选左边的', '雾白 75')['selected'] == 'K01'
            assert say('加', '已加入对比')['picks'] == ['K03', 'K01']
            assert say('对比一下', '贵 70 元')['ids'] == ['K03', 'K01']
            assert say('换个位置', '贵 70 元')['ids'] == ['K01', 'K03']
            say('返回候选', '回到')
            ui('[data-filter="无数字区"]').click()
            assert say('我要带数字区的', '102 款')['total'] == 102
            assert say('换一批', '第 2 页')['page'] == 1
            ui('#query').fill('K02')
            assert say('改成四百五', '0 款')['total'] == 0
            assert say('结束语音', '已结束')['picks'] == ['K01', 'K03']
        finally:
            server.shutdown()
            thread.join()


if __name__ == '__main__':
    with sync_playwright() as pw:
        with pw.chromium.launch(channel='chrome', headless=True, args=['--use-fake-device-for-media-stream']) as chrome:
            for width, height in [(1440, 900), (1350, 800), (1280, 720)]:
                page = chrome.new_page(viewport={'width': width, 'height': height})
                errors = []
                page.on('pageerror', lambda exc: errors.append(str(exc)))
                check(page)
                if width == 1280:
                    integration(page)
                assert not errors, errors
                page.close()
                print(width, height, '条件同步、操作反馈、实际可见商品、保留手选与诊断入口通过')

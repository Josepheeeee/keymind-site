"""无需联网或麦克风。替代转写与模型输出，验证真实页面、接口、会话及位置变更。"""
from pathlib import Path
import sys
import threading

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.server import DemoServer


def assistant(payload):
    text = payload['本次输入']
    if text == '选刚才右边那把':
        threading.Event().wait(.45)
        return {'command': 'select', 'target': 'right'}
    return {
        '预算五百，想要无线的': {'max': 500, 'wireless': 'must'},
        '一百以内': {'max': 100},
        '我还要带数字区的': {'numpad': True},
        '只看蓝色和白色': {'colors': ['蓝色', '白色']},
        '帮我选左边的': {'command': 'select', 'target': 'left'},
        '我想要右边这款': {'command': 'select', 'target': 'right'},
        '右边那把也加上': {'command': 'add', 'target': 'right'},
        '对比一下': {'command': 'compare'},
        '换个位置': {'command': 'swap'},
        '返回候选': {'command': 'back'},
        '改到四百五，顺便解释一下dB': {'command':'lookup','topic':'level','max':450},
        '我想买左边的': {'command':'select','target':'left'},
        '这个是什么意思': {'command': 'explain'},
        '这两把多花一百值吗': {'command': 'value'},
        '我平时很少输数字呢': {'command': 'value', 'use': 'typing'},
    }.get(text, {'question': '你更在意哪方面？'})


def check(browser, url, width):
    page = browser.new_page(viewport={'width': width, 'height': 890})
    page.set_default_timeout(4000)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    ui = page.locator

    def load(route=''):
        page.goto(url+route)
        ui('#talk').wait_for()
        page.evaluate("""() => {
          window.KeyMindSpeech={start:async options=>{
            window.voice=options;
            let id=0;window.say=text=>voice.onResult({id:id++,text,final:true});
            return {finish:async()=>{if(!options.continuous)say('一百以内')},cancel:()=>{}};
          }};
        }""")

    def guide():
        ui('#store [data-act=guide]').click()
        expect(ui('#handsFree')).to_be_visible()

    def ask(text, part):
        field = ui('.guide-dock input')
        field.fill(text)
        field.press('Enter')
        expect(field).to_be_enabled()
        expect(ui('#storeAnswer')).to_contain_text(part)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')

    def say(text, expected, selector='#reply'):
        page.evaluate('s=>say(s)', text)
        expect(ui(selector)).to_contain_text(expected)

    load()
    ask('这个是什么意思', '参数')
    with page.expect_request('**/api/intent'):
        ui('.guide-dock input').fill('选刚才右边那把')
        ui('.guide-dock input').press('Enter')
    ui('#endAsk').click()
    page.wait_for_timeout(500)
    expect(ui('#storeAnswer')).not_to_contain_text('已选中')
    ui('#store [data-color="白色"]').click()
    expect(ui('.resultsLine')).to_contain_text('97 款')
    ui('#store [data-color="蓝色"]').click()
    expect(ui('.resultsLine')).to_contain_text('200 款')
    ui('#query').fill('K10001')
    expect(ui('.zero')).to_be_visible()
    ui('.zero [data-act=reset]').click()
    expect(ui('.resultsLine')).to_contain_text('1000 款')
    ui('[data-open="0"]').first.click()
    ui('#detail [data-term="静音线性轴"]').last.focus()
    ask('这个是什么意思', '按下去')
    expect(ui('#detail #storeAnswer')).to_contain_text('资料来源')
    ui('#detail [data-act=back]').click()
    ask('预算五百，想要无线的', '310 款')
    ask('我还要带数字区的', '102 款')
    expect(ui('.resultsLine')).to_contain_text('102 款')
    position = ui('#storeAnswer').bounding_box()
    page.evaluate('window.scrollTo(0,800)')
    assert ui('#storeAnswer').bounding_box()['y'] == position['y']
    assert position['y']+position['height'] <= ui('.guide-dock input').bounding_box()['y']
    ask('改到四百五，顺便解释一下dB', '分贝')
    assert page.evaluate('KeyMindStore.snapshot().criteria.maxFen')==45000
    load('#library')
    ask('这个是什么意思', '资料来源')
    load('#D-0-pair-0-1')
    ask('这两把多花一百值吗', '贵 100 元')
    ask('我平时很少输数字呢', '没必要')
    ask('我想要右边这款', '已选中暮蓝')
    with page.expect_request('**/api/intent'):
        ui('.guide-dock input').fill('选刚才右边那把')
        ui('.guide-dock input').press('Enter')
    ui('[data-act=swap]').click()
    expect(ui('#storeAnswer')).to_contain_text('商品位置变了')
    expect(ui('#storeAnswer')).to_contain_text('雾白')
    expect(ui('#storeAnswer')).to_contain_text('暮蓝')
    ask('我想要右边这款', '已选中雾白')
    load()
    ui('#talk').click()
    say('预算五百，想要无线的', '310 款', '#storeAnswer')
    say('帮我选左边的', '已选中雾白', '#storeAnswer')
    say('加', '已加入对比', '#storeAnswer')
    say('右边那把也加上', '可以说', '#storeAnswer')
    say('对比一下', '贵', '#storeAnswer')
    expect(ui('.modelLine button')).to_have_count(2)
    say('结束语音', '语音已结束', '#storeAnswer')
    load()
    guide()
    ui('#type').click()
    ui('#text').fill('什么是 PBT')
    ui('#text').press('Enter')
    expect(ui('#reply')).to_contain_text('塑料')
    expect(ui('#historyCount')).to_have_text('')
    load()
    guide()
    ui('#conversations').click()
    expect(ui('.saved-chat').first).to_contain_text('什么是 PBT')
    ui('[data-resume]').first.click()
    expect(ui('#reply')).to_contain_text('塑料')
    ui('#handsFree').click()
    say('预算五百，想要无线的', '310 款')
    say('帮我选左边的', '已选中雾白')
    say('加', '已加入对比')
    # 同一分段即使被重复投递，也不再执行一次。
    page.evaluate("voice.onResult({id:2,text:'右边那把也加上',final:true})")
    expect(ui('#pickCount')).to_have_text('1/2')
    say('右边那把也加上', '可以说')
    expect(ui('#pickCount')).to_have_text('2/2')
    say('对比一下', '贵 100 元')
    say('换个位置', '贵 100 元')
    expect(ui('#cards [data-id]').first).to_have_attribute('data-id', 'K02')
    say('返回候选', '已回到')
    say('只看蓝色和白色', '59 款')
    say('结束语音', '语音已结束')
    expect(ui('#state')).to_have_text('语音助手')
    expect(ui('#dialog')).not_to_be_visible()
    box=ui('#reply').bounding_box()
    assert box['y']+box['height'] <= ui('.composer .voice').bounding_box()['y']
    load()
    guide()
    ui('#conversations').click()
    ui('[data-resume]').first.click()
    expect(ui('#count')).to_have_text('59 款')
    expect(ui('#pickCount')).to_have_text('2/2')
    ui('#toneToggle').click()
    ui('#palette [data-color=""]').click()
    expect(ui('#count')).to_have_text('310 款')
    ui('#conversations').click()
    ui('[data-delete]').first.click()
    ui('[data-erase]').click()
    expect(ui('#dialogBody')).not_to_contain_text('什么是 PBT')
    ui('[data-private]').click()
    count = page.evaluate('KeyMindHistory.list().length')
    ui('#mic').click()
    page.evaluate('voice.onLimit()')
    expect(ui('.composer #feedback')).to_contain_text('录音已到时')
    expect(ui('#text')).to_have_value('一百以内')
    ui('#send').click()
    expect(ui('#count')).to_have_text('0 款')
    assert page.evaluate('KeyMindHistory.list().length') == count
    assert not errors, errors
    print(width, '页面查词、价格、换位、真实控件、连续指令、历史、临时与到时草稿通过')
    page.close()


if __name__ == '__main__':
    with DemoServer(0, 'deepseek', assistant=assistant) as server, sync_playwright() as pw:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with pw.chromium.launch(channel='chrome', headless=True, args=['--use-fake-device-for-media-stream']) as chrome:
                for viewport in (1440, 1280):
                    check(chrome, f'http://127.0.0.1:{server.server_port}/', viewport)
        finally:
            server.shutdown()
            thread.join()

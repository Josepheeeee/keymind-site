"""显式 --live-port 才使用 DeepSeek。只发送固定文字，统计文字改口到 DOM 和两帧的耗时。"""
import argparse
import math
from playwright.sync_api import sync_playwright, expect

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--live-port', type=int, required=True)
args=parser.parse_args()
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':900})
    page.goto(f'http://127.0.0.1:{args.live_port}/')
    field=page.locator('.guide-dock input')
    field.wait_for()
    def send(text, expected):
        field.fill(text)
        page.evaluate("window.started=performance.now()")
        field.press('Enter')
        expect(field).to_be_enabled(timeout=18000)
        expect(page.locator('#storeAnswer')).to_contain_text(expected)
        return page.evaluate('new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done(Math.round(performance.now()-started)))))')
    send('预算五百，必须无线','310 款')
    send('这个DB是干嘛的，能解释下吗','分贝')
    expect(page.locator('.resultsLine')).to_contain_text('310 款')
    send('改到四百五，顺便解释一下dB','分贝')
    expect(page.locator('.resultsLine')).to_contain_text('241 款')
    timings=[]
    for text,count in [('调回五百','310 款'),('改为四百五十元','241 款')]*5:
        timings.append(send(text,count))
        expect(page.locator('.resultsLine')).to_contain_text(count)
    print('文字改价耗时 ms', timings,'P95',sorted(timings)[math.ceil(.95*len(timings))-1],flush=True)
    browser.close()

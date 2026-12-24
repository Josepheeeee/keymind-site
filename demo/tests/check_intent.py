"""默认用本机替身测接管和失败。--live-port 会向指定的本机 DeepSeek 服务发送固定测试文字并计费。"""
import argparse
from pathlib import Path
import sys
import threading

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.server import DemoServer


def check(port, live):
    url = f'http://127.0.0.1:{port}/'
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome', headless=True)
        page = browser.new_page(viewport={'width': 1440, 'height': 960})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        ui = page.locator('#assistant')

        def start():
            page.goto(url)
            page.locator('#store [data-act=guide]').click()
            expect(ui.locator('#mode')).to_contain_text('DeepSeek Flash')

        def send(text):
            ui.locator('#type').click()
            ui.locator('#text').fill(text)
            ui.locator('#text').press('Enter')

        def verify(text, count, *filters):
            send(text)
            expect(ui.locator('#state')).to_have_text('语音助手', timeout=18000)
            expect(ui.locator('#count')).to_have_text(f'{count} 款')
            for value in filters:
                expect(ui.locator('#filters')).to_contain_text(value)
            print(text, count, ui.locator('#filters').text_content(), flush=True)

        if live:
            start()
            verify('预算五百，平时在办公室用，想要无线的', 310, '最高 500 元', '必须无线')
            verify('右边的数字键我用不上，帮我找不带的吧', 208, '无数字区')
            verify('再便宜五十，有线的也行', 350, '最高 450 元', '无数字区')
            verify('我还要个能连蓝牙的', 350)
            expect(ui.locator('#reply')).to_contain_text('蓝牙')
            expect(ui.locator('#historyCount')).to_have_text('3')
            for text, count, label in [
                ('预算500元，必须无线，不能带数字区', 208, '无数字区'),
                ('五百块以内，必须带数字区和无线', 102, '带数字区'),
                ('预算500元，必须是静音轴', 212, '仅静音轴'),
                ('价格低于400', 405, '399.99'),
                ('只看75%配列', 167, '75% 配列'),
                ('预算500元，只看98键', 106, '98% 配列'),
            ]:
                start()
                verify(text, count, label)
            start()
            verify('预算500元，只要蓝牙连接', 1000)
            expect(ui.locator('#reply')).to_contain_text('蓝牙')
            expect(ui.locator('#cards')).to_be_hidden()
            verify('那就只要求无线吧，预算不变', 310, '最高 500 元', '必须无线')
        else:
            for width in (1440, 390):
                page.set_viewport_size({'width': width, 'height': 900})
                start()
                verify('我最多花五百', 620, '最高 500 元')
                verify('需要蓝牙', 620)
                expect(ui.locator('#reply')).to_contain_text('蓝牙')
                verify('最多一百', 620)
                expect(ui.locator('#reply')).to_contain_text('未能确认')
                with page.expect_request('**/api/intent'):
                    send('晚到的改价')
                ui.locator('#cancel').click()
                page.wait_for_timeout(800)
                expect(ui.locator('#count')).to_have_text('620 款')
                expect(ui.locator('#historyCount')).to_have_text('1')
                verify('能不能看看一百以内的', 0)
                ui.locator('#reset').click()
                expect(ui.locator('#count')).to_have_text('1000 款')
                page.goto(url+'#D-0-pair-4-1')
                page.locator('#store [data-act=guide]').click()
                send('选右边')
                expect(ui.locator('#dialogTitle')).to_contain_text('暮蓝 98')
                ui.locator('[data-done]').click()
                ui.locator('#history').click()
                expect(ui.locator('.history-row').first).to_contain_text('紫藤 98 / 暮蓝 98')
                print(width, '取消、失败、重置与手选记录通过')
        assert not errors, errors
        browser.close()


def simulate(payload):
    text = payload['本次输入']
    if text == '最多一百':
        raise RuntimeError('模拟服务失败')
    if text == '需要蓝牙':
        return {'question': '没有蓝牙资料，是否只要求无线？'}
    if text == '晚到的改价':
        threading.Event().wait(.6)
        return {'max': 300}
    return {'max': 500 if text == '我最多花五百' else 100}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port', type=int)
    args = parser.parse_args()
    if args.live_port:
        check(args.live_port, True)
    else:
        with DemoServer(0, 'deepseek', assistant=simulate) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                check(server.server_port, False)
            finally:
                server.shutdown()
                thread.join()

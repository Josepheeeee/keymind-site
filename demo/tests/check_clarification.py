"""默认隔离的服务替身。--live-port 才会将合成测试文字送往官方接口并计费。"""
import argparse
from pathlib import Path
import sys
import threading
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from demo.server import DemoServer

SAMPLE='我想知道有没有纯有线键盘，我想要七五配列，还得是白色，想选金银轴。'
DIRECT=SAMPLE.replace('金银轴','静音轴')
THREE=['K25','K403','K763']
SIX=['K223','K25','K403','K523','K763','K883']


def proposal(payload):
    text=payload['本次输入']
    assert '金银轴' not in text
    if text=='对':
        return {'tool':'clarify','reason':'uncertain'}
    if text=='预算五百以内':
        return {'max':500}
    if text=='静音轴是什么意思':
        return {'command':'lookup','topic':'silent'}
    if text=='只要纯有线、75配列、白色':
        return {'layout':'75%','colors':['白色'],'wireless':'wiredOnly'}
    if text=='再加个要求，得是静音轴':
        return {'quiet':True}
    if text.startswith('稍等'):
        threading.Event().wait(.4)
    if text.startswith('模拟错误'):
        raise RuntimeError
    if '改' in text:
        return {'tool':'product_search','change':{'colors':['黑色']},'evidence':text}
    assert '静音轴' in text
    return {'tool':'product_search','change':{'layout':'75%','colors':['白色'],'wireless':'wiredOnly','quiet':True},
            'evidence':text}


def check(browser,port,live):
    page=browser.new_page(viewport={'width':1350,'height':800})
    errors=[]
    page.on('pageerror', lambda e: errors.append(str(e)))
    ui=page.locator
    def load():
        page.goto(f'http://127.0.0.1:{port}/')
        ui('#talk').wait_for()
        page.evaluate("""() => {
          window.KeyMindSpeech={start:async options=>{
            let id=0;
            window.say=text=>options.onResult({id:id++,text,final:true});
            window.fail=()=>options.onError('模拟下一段识别失败');
            window.showDraft=options.onPreview;
            return {finish:async()=>{},cancel:()=>{}};
          }};
        }""")
    def ask(q):
        field=ui('.guide-dock input')
        field.fill(q)
        field.press('Enter')
        expect(field).to_be_enabled(timeout=18000)
        return page.evaluate('KeyMindStore.snapshot()')
    def ids(expected):
        assert ui('#store .overview .item').evaluate_all('items=>items.map(i=>i.dataset.modelId).sort()')==expected
    def listen():
        ui('#talk').click()
        page.wait_for_function('typeof window.say==="function"')
    def verify():
        expect(ui('#storeAnswer .conclusion')).to_contain_text('6 款',timeout=18000)
        expect(ui('#storeAnswer .conclusion')).to_contain_text('3 款')
        expect(ui('#storeAnswer .conclusion')).to_contain_text('静音轴吗')
        expect(ui('#storeAnswer .heard')).to_contain_text('金银轴')
        assert page.evaluate('KeyMindStore.snapshot().total')==1000
        assert page.evaluate('''() => {
            const names=Array.from(KeyMindCatalog).filter(p=>['K25','K223','K403','K523','K763','K883'].includes(p.id)).map(p=>p.name);
            return names.length===6 && names.every(n=>document.querySelector('#storeAnswer details').textContent.includes(n));
        }''')
        print('候选预览',ui('#storeAnswer .conclusion').inner_text(),flush=True)
    load()
    assert ask(DIRECT)['total']==3
    ids(THREE)
    load()
    assert ask('只要纯有线、75配列、白色')['total']==6
    ids(SIX)
    assert ask('再加个要求，得是静音轴')['total']==3
    ids(THREE)
    load()
    ask(SAMPLE)
    verify()
    assert ask('对，是静音轴')['total']==3
    ids(THREE)
    expect(ui('#storeAnswer')).to_contain_text('3 款')
    assert page.evaluate('KeyMindHistory.list()[0].messages.length')==2
    load()
    ui('#storePreview').check()
    ui('#talk').click()
    page.wait_for_function('typeof window.showDraft==="function"')
    page.evaluate('showDraft("暂时听成了买左边")')
    expect(ui('#storeDraft')).to_be_visible()
    assert page.evaluate('!KeyMindStore.snapshot().selected')
    page.evaluate("showDraft('')")
    page.evaluate('q=>say(q)',SAMPLE)
    verify()
    page.evaluate("say('不限定轴体')")
    expect(ui('.resultsLine')).to_contain_text('6 款')
    ids(SIX)
    page.evaluate("say('结束语音')")
    expect(ui('#talk')).to_have_text('连续语音')
    if not live:
        load()
        ask(SAMPLE)
        ui('#store [data-color="黑色"]').click()
        assert ask('对')['criteria']['colors']==['黑色']
        expect(ui('#storeAnswer')).to_contain_text('页面已经变了')
        load()
        ask(SAMPLE)
        assert ask('不是')['total']==1000
        with page.expect_request('**/api/intent') as followup:
            ask('改成黑色')
        assert followup.value.post_data_json['clarify']==''
        load()
        ask(SAMPLE)
        assert ask('不，我没说静音轴，先不限制轴体')['total']==6
        ids(SIX)
        load()
        ask(SAMPLE)
        assert ask('静音轴是什么意思')['total']==1000
        load()
        ask(SAMPLE)
        ui('#storeAnswer .dismiss').click()
        assert ask('对')['total']==1000
        load()
        listen()
        page.evaluate('q=>{say(q);say("对")}',SAMPLE)
        page.wait_for_function('KeyMindHistory.list()[0]?.messages.length===2')
        assert page.evaluate('KeyMindStore.snapshot().total')==1000
        ui('#endAsk').click()
        assert ask('对')['total']==1000
        load()
        listen()
        page.evaluate('q=>say(q)',SAMPLE)
        verify()
        page.evaluate('say("对视静音轴。")')
        expect(ui('.resultsLine')).to_contain_text('3 款')
        ids(THREE)
        load()
        ask(SAMPLE)
        page.evaluate('performance.now=()=>1e10')
        assert ask('对')['total']==1000
        expect(ui('#storeAnswer')).to_contain_text('过期')
        load()
        ask(SAMPLE)
        ui('#store [data-step="1"]').first.click()
        assert ask('对')['total']==1000
        load()
        ui('#query').fill('K10001')
        assert ask(SAMPLE)['total']==0
        expect(ui('#storeAnswer')).to_contain_text('暂时没有匹配')
        assert ask('对')['total']==0
        load()
        assert ask('模拟错误'+SAMPLE)['total']==1000
        expect(ui('#storeAnswer')).to_contain_text('未能确认')
        load()
        with page.expect_request('**/api/intent'):
            ui('.guide-dock input').fill('稍等'+SAMPLE)
            ui('.guide-dock input').press('Enter')
        ui('#endAsk').click()
        page.wait_for_timeout(500)
        assert ask('对')['total']==1000
        load()
        ask(SAMPLE)
        assert ask('改成黑色')['criteria']['quiet'] is None
        load()
        ui('#talk').click()
        page.wait_for_function('typeof window.say==="function"')
        page.evaluate('q=>{ say(q); fail(); }',SAMPLE)
        verify()
        expect(ui('#storeAnswer .guidance')).to_contain_text('下一段识别失败')
        assert ask('静音轴')['total']==3
        load()
        ui('#store [data-act=guide]').click()
        ui('#type').click()
        ui('#text').fill(SAMPLE)
        ui('#text').press('Enter')
        expect(ui('#reply')).to_contain_text('3 款')
        ui('#type').click()
        ui('#text').fill('对')
        ui('#text').press('Enter')
        expect(ui('#count')).to_have_text('3 款')
        load()
        ui('#store [data-act=guide]').click()
        ui('#mic').click()
        page.wait_for_function('typeof window.say==="function"')
        page.evaluate('q=>{say("预算五百以内");say(q)}',SAMPLE)
        ui('#mic').click()
        expect(ui('#reply')).to_contain_text('4 款')
        ui('#type').click()
        ui('#text').fill('对')
        ui('#text').press('Enter')
        expect(ui('#count')).to_have_text('3 款')
        expect(ui('#filters')).to_contain_text('500 元')
    assert not errors,errors
    print('核对疑词、原转写、只读、确认、取消轴体通过')
    page.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port',type=int)
    port=parser.parse_args().live_port
    with sync_playwright() as pw, pw.chromium.launch(channel='chrome',headless=True,
        args=['--use-fake-device-for-media-stream']) as browser:
        if port:
            check(browser,port,True)
        else:
            with DemoServer(0,'deepseek',assistant=proposal) as server:
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                try:
                    check(browser,server.server_port,False)
                finally:
                    server.shutdown()
                    thread.join()

"""只改变第二句起音相对第一句提交的顺序。无真实语音或云端请求。"""
import json
from pathlib import Path
import sys
import threading
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.server import DemoServer

FIRST='帮我找五百元以内的无线键盘'
CASES=[('改价','不对预算改成四百五十元以内',{'maxFen':45000},241),
       ('取消无线','取消无线要求预算不变',{'wireless':None},620)]


def test(browser,port,case,sequence):
    name,second,patch,count=case
    page=browser.new_page(viewport={'width':1440,'height':900})
    calls=[]
    def answer(route):
        calls.append(route.request.post_data_json['text'])
        route.fulfill(json={'actions':[{'maxFen':50000,'wireless':'must'} if len(calls)==1 else patch]})
    page.route('**/api/intent',answer)
    page.goto(f'http://127.0.0.1:{port}/')
    page.locator('#talk').wait_for()
    page.evaluate("""window.KeyMindSpeech={start:async options=>{
      let id=0;
      window.onset=()=>{options.onLevel(.12);return KeyMindStore.snapshot().revision};
      window.feed=text=>options.onResult({text,final:true,id:id++});
      return {finish:async()=>{},cancel:()=>{}};
    }}""")
    page.locator('#talk').click()
    page.wait_for_function('typeof onset==="function"')
    start=page.evaluate("""([text,overlap])=>{
        onset(); feed(text);
        return overlap ? onset() : null;
    }""",[FIRST,sequence=='overlap'])
    page.wait_for_function('KeyMindStore.snapshot().total===310&&KeyMindHistory.list()[0]?.messages.length===1')
    if sequence!='overlap':
        start=page.evaluate('onset()')
    if sequence=='manual':
        page.locator('#store [data-color="黑色"]').click()
    before=page.evaluate('KeyMindStore.snapshot()')
    page.evaluate('t=>feed(t)',second)
    page.wait_for_function('KeyMindHistory.list()[0]?.messages.length===2')
    page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
    after=page.evaluate('KeyMindStore.snapshot()')
    reply=page.locator('#storeAnswer .conclusion').inner_text()
    assert calls==[FIRST,second] and not after['picks'] and not after['selected']
    ok=(after['criteria']==before['criteria'] and after['criteria']['colors']==['黑色']
        if sequence=='manual' else after['total']==count and after['criteria']=={**before['criteria'],**patch})
    page.close()
    return dict(task=name,timing=sequence,onset=start,final=before['revision'],
                count=after['total'],passed=ok,reply=reply)


if __name__=='__main__':
    with DemoServer(0,'deepseek',assistant=lambda data:None) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw,pw.chromium.launch(channel='chrome',headless=True,
                    args=['--use-fake-device-for-media-stream']) as browser:
                for case in CASES:
                    for sequence in ('after','overlap','manual'):
                        print(json.dumps(test(browser,server.server_port,case,sequence),ensure_ascii=False),flush=True)
        finally:
            server.shutdown()
            thread.join()

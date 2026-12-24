"""离线检查页面版本实验，复用原有重叠及人工改色用例。"""
import json
import threading
from business_matrix import HERE, app_variant
from overlap_revision import CASES, DemoServer, sync_playwright, test


class Candidate:
    def __init__(self, browser):
        self.browser = browser

    def new_page(self, **kwargs):
        page = self.browser.new_page(**kwargs)
        code = app_variant()
        page.route('**/app.js*', lambda route: route.fulfill(content_type='text/javascript', body=code))
        page.add_init_script(path=str(HERE/'matrix_page.js'))
        page.add_init_script("""window.addEventListener('load',()=>installMatrix('A',null))""")
        return page


def swapped(browser, port):
    page = browser.new_page(viewport={'width':1440,'height':900})
    page.route('**/api/intent',lambda r:r.fulfill(json=dict(actions=[],command='select',target='right')))
    page.goto(f'http://127.0.0.1:{port}/')
    page.locator('#talk').wait_for()
    page.evaluate("""()=>{
      window.swap=picks=>KeyMindStore.update({command:'compare',picks,selected:'K03'});
      swap(['K01','K02']);
      window.KeyMindSpeech={start:async o=>{
        window.turn=o; return {finish:async()=>{},cancel:()=>{}};
      }};
    }""")
    page.locator('#talk').click()
    page.wait_for_function('!!window.turn')
    page.evaluate("""()=>{
       turn.onLevel(.12);
       document.querySelector('[data-act="swap"]').click();
       if(KeyMindStore.snapshot().picks.join()!=='K02,K01')throw Error('未真正换位');
       turn.onResult({text:'选右边',final:true,id:0});
    }""")
    page.wait_for_function('KeyMindHistory.list()[0]?.messages.length===1',timeout=5000)
    state=page.evaluate('KeyMindStore.snapshot()')
    reply=page.locator('#storeAnswer .conclusion').inner_text()
    page.close()
    return dict(task='换位',passed=state['selected']=='K03' and state['picks']==['K02','K01'],
                selected=state['selected'],picks=state['picks'],reply=reply)


if __name__=='__main__':
    with DemoServer(0,'deepseek',assistant=lambda data:None) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw,pw.chromium.launch(channel='chrome',headless=True,
                    args=['--use-fake-device-for-media-stream']) as browser:
                for target in (browser,Candidate(browser)):
                    def record(row):
                        print(json.dumps(dict(candidate=target is not browser,**row),ensure_ascii=False),flush=True)
                    for case in CASES:
                        for sequence in ('after','overlap','manual'):
                            record(test(target,server.server_port,case,sequence))
                    record(swapped(target,server.server_port))
        finally:
            server.shutdown()
            thread.join()

"""V12/V13 使用隔离页与固定协议返回，不联网。"""
from pathlib import Path
import sys
import threading
from playwright.sync_api import sync_playwright,expect

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.server import DemoServer

HOOK="""() => {
  const original=window.fetch;
  window.calls=0;
  window.fetch=async (url,...args)=>{
    if(url!='/api/intent') return original(url,...args);
    calls++;
    if(window.delayed) await new Promise(r=>window.release=r);
    if(window.fail) throw new DOMException('模拟超时','TimeoutError');
    return Response.json(window.answer);
  };
}"""


def run(browser,port):
    def fresh():
        page=browser.new_page(viewport={'width':1440,'height':900})
        page.goto(f'http://127.0.0.1:{port}/')
        page.locator('#talk').wait_for()
        page.evaluate(HOOK)
        return page

    def ask(text,reply=None,late=False):
        page.evaluate('([a,delay])=>{window.answer=a;window.delayed=delay;window.fail=a==="timeout"}',[reply,late])
        field=page.locator('.guide-dock input')
        field.fill(text)
        field.press('Enter')
        if late:
            page.wait_for_function('typeof window.release==="function"')
            return
        expect(field).to_be_enabled()
        return inspect()

    def inspect():
        page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
        return page.evaluate("""()=>[KeyMindStore.snapshot().total,window.calls,
          document.querySelector('#storeAnswer .conclusion')?.innerText||'',
          document.querySelector('#storeAnswer')?.textContent.includes('资料来源')||false,
          document.querySelector('#storeAnswer .guidance')?.innerText||'']""")

    for mode in ('normal','missing','timeout','undo'):
        page=fresh()
        assert ask('五百元内还要无线',{'actions':[{'maxFen':50000,'wireless':'must'}]})[0]==310
        if mode!='undo':
            proposal={'actions':[{'maxFen':45000}],'command':'lookup','topic':'level' if mode=='normal' else 'missing'}
            print(mode,ask('改到四百五，顺便解释分贝','timeout' if mode=='timeout' else proposal))
        else:
            print('base',ask('什么是无线'))
            print('two',ask('改到四百五，再取消无线',{'actions':[{'maxFen':45000},{'wireless':None}]}))
            print('card',ask('dB 是什么意思'))
            print('undo',ask('撤销上一步',{'actions':[],'command':'undo'}))
        page.close()
    page=fresh()
    page.locator('[data-open="0"]').first.click()
    page.locator('#detail [data-term="静音线性轴"]').last.focus()
    print('focus',inspect())
    ask('你能解释我点的这个吗',{'actions':[],'command':'explain'},True)
    page.locator('#detail [data-act=back]').click()
    page.locator('[data-open="1"]').first.click()
    page.evaluate('release()')
    expect(page.locator('.guide-dock input')).to_be_enabled()
    print('late',inspect(),page.evaluate('KeyMindStore.snapshot().ids'))
    page.close()


if __name__=='__main__':
    with DemoServer(0,'deepseek',assistant=lambda data:None) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw,pw.chromium.launch(channel='chrome',headless=True) as browser:
                run(browser,server.server_port)
        finally:
            server.shutdown()
            thread.join()

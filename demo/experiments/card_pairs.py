"""E07 真实页面查词和数字歧义。默认只列计划，--live-port 触发 DeepSeek 计费。"""
import argparse
import json
import time
from playwright.sync_api import sync_playwright,expect

CASES=[
    ('dB 是什么意思','level'),('什么是无线键盘','wireless'),('静音轴是什么意思','silent'),
    ('PBT 和 ABS 有什么区别','material'),('预算里包含运费吗','budget'),('独立数字区在哪里','numpad'),
    ('键盘上标的分贝越小就代表越安静么','level'),('外面说的七五配列是七十五个键的意思吗','layout'),
    ('有个叫数字小键盘的到底在哪一块儿','numpad'),('我要是换成静音轴就保证一点声音也没有么','silent'),
    ('想搞清楚无线跟有线这两个连接法有什么不同','wireless'),
    ('我只想知道五百元以内这几把的分贝数','unknown'),
]
NUMBERS=['175','75','七五']


def run(browser,port,numbers_only,repeat):
    page=browser.new_page(viewport={'width':1440,'height':900})
    calls=[]
    page.on('request',lambda req:calls.append(1) if req.url.endswith('/api/intent') else None)
    numbers=['175','75','75','175','175','75'] if repeat else NUMBERS
    for i,(text,goal) in enumerate(CASES+[('帮我筛出白色的纯有线键盘配列'+n+'的。','six') for n in numbers],1):
        if (numbers_only or repeat) and goal!="six":
            continue
        if repeat:
            page.close()
            page=browser.new_page(viewport={'width':1440,'height':900})
            page.on('request',lambda req:calls.append(1) if req.url.endswith('/api/intent') else None)
        page.goto(f'http://127.0.0.1:{port}/')
        page.locator('#talk').wait_for()
        calls.clear()
        probe=page.evaluate("""text=>({a:KeyMindFlow.localCard(text,KeyMindKnowledge)?.id||null,
                    cards:KeyMindKnowledge.cards,initial:KeyMindStore.snapshot()})""", text)
        if goal=='six':
            page.evaluate("""window.KeyMindSpeech={start:async options=>{
                window.inject=text=>options.onResult({id:0,text,final:true});return {finish:async()=>{},cancel:()=>{}}
            }}""")
            page.locator('#talk').click()
            page.wait_for_function('typeof inject==="function"')
            start=time.monotonic()
            page.evaluate('text=>inject(text)',text)
            page.wait_for_function('t=>KeyMindHistory.list()[0]?.messages.at(-1)?.text===t && document.querySelector("#storeAnswer .conclusion")?.innerText',arg=text,timeout=20000)
        else:
            ui=page.locator('.guide-dock input')
            ui.fill(text)
            start=time.monotonic()
            ui.press('Enter')
            expect(ui).to_be_enabled(timeout=20000)
        page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
        ms=round((time.monotonic()-start)*1000)
        after=page.evaluate('KeyMindStore.snapshot()')
        changed=any(after[k]!=probe['initial'][k] for k in ('total','criteria','picks','selected'))
        answer=page.locator('#storeAnswer .conclusion').inner_text()
        body=page.locator('#storeAnswer').text_content()
        card=next((c for c in probe['cards'] if c['summary'] in answer),{})
        print(json.dumps(dict(i=i,goal=goal,digit=numbers[i-len(CASES)-1] if goal=='six' else None,local=probe['a'],card=card.get('id'),
                sourced=bool(card and card['source'] in body),changed=changed,total=after['total'],
                ids=page.locator('#store .overview .item').evaluate_all('nodes=>nodes.map(n=>n.dataset.modelId)') if goal=='six' else None,answer=answer,calls=len(calls),ms=ms),ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port',type=int)
    parser.add_argument('--numbers-only',action='store_true')
    parser.add_argument('--repeat',action='store_true')
    args=parser.parse_args()
    if args.live_port is None:
        print(CASES,NUMBERS)
    elif 1<=args.live_port<=65535:
        with sync_playwright() as pw,pw.chromium.launch(channel='chrome',headless=True,
                args=['--use-fake-device-for-media-stream']) as browser:
            run(browser,args.live_port,args.numbers_only,args.repeat)
    else:
        parser.error('端口无效')

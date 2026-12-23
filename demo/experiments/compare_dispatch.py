"""核对固定中文回放的真实提交事件。显式指定 --live-port 时才对固定合成文字使用 DeepSeek。"""
import argparse
from pathlib import Path
import hashlib
import json

EVIDENCE=Path(__file__).resolve().parents[2]/'docs/experiments/evidence'
EXPECTED=['K25','K403','K763']
CASES=('连续补充','延迟改口','取消','合成转写一','合成转写二')

def records(name):
    return [json.loads(line) for line in (EVIDENCE/(name+'.jsonl')).read_text().splitlines()]

def shared():
    left={r['label']:r for r in records('open-skydive')}
    right={r['label']:r for r in records('mini-skydive')}
    voice=records('condition')
    for case in CASES:
        a,b=left[case],right[case]
        assert a['partials']+a['submissions']==b['prompts']
        assert a['submissions']==b['accepted']
        assert a['aborted']==b['cancelled']==int(case in ('延迟改口','取消'))
        print(case,len(a['partials']),'次草稿',len(a['submissions']),'次提交')
    # 两个项目不重复请求。只接受本次固定的合成转写，不能从任意文件提交到模型。
    texts=[]
    for case,idx in zip(CASES[-2:],(0,2)):
        event=left[case]
        assert event['submissions']==[voice[idx]['asr']]
        assert event['partials']==[e[1] for e in voice[idx]['drafts']]
        texts.extend(event['submissions'])
    texts.append(voice[3]['asr'])
    if hashlib.sha256('\n'.join(texts).encode()).hexdigest()!='6006e5db41c22d696bf034c783c8c8cd4c48e991b27f4d34548f36dd7b2b44b3':
        raise ValueError('仅允许原始合成回放')
    return texts

def check_page(port,texts):
    from playwright.sync_api import sync_playwright,expect
    with sync_playwright() as pw, pw.chromium.launch(channel='chrome',headless=True,
            args=['--use-fake-device-for-media-stream']) as browser:
        page=browser.new_page(viewport={'width':1440,'height':900})
        url=f'http://127.0.0.1:{port}/'
        for case in (0,1):
            page.goto(url)
            page.locator('#talk').wait_for()
            page.evaluate("""window.KeyMindSpeech={start:async options=>{
              let id=0;window.accept=t=>options.onResult({id:id++,text:t,final:true});
              return {finish:async()=>{},cancel:()=>{}}
            }}""")
            page.locator('#talk').click()
            page.wait_for_function('typeof window.accept==="function"')
            page.evaluate('text=>accept(text)',texts[case])
            if case:
                expect(page.locator('#storeAnswer .conclusion')).to_contain_text('6 款',timeout=18000)
                assert page.evaluate('KeyMindStore.snapshot().total')==1000
                page.evaluate('text=>accept(text)',texts[2])
            expect(page.locator('.resultsLine')).to_contain_text('3 款',timeout=18000)
            ids=page.locator('#store .overview .item').evaluate_all('a=>a.map(e=>e.dataset.modelId).sort()')
            assert ids==EXPECTED and page.evaluate('!KeyMindStore.snapshot().selected&&!KeyMindStore.snapshot().picks.length')
            print(CASES[case+3],ids,flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port',type=int)
    args=parser.parse_args()
    if not __debug__:
        raise SystemExit('请不要关闭断言')
    texts=shared()
    if args.live_port is not None:
        if not 1<=args.live_port<=65535:
            parser.error('无效端口')
        check_page(args.live_port,texts)

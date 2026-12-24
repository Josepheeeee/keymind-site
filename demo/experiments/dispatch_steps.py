"""核对两套上游合成事件，显式 --live-port 8766 才发送两条固定定稿。"""
import argparse
import json
from urllib.parse import urlsplit

from compare_dispatch import records, EXPECTED

FIRST = '找一把纯有线键盘'
SECOND = FIRST + '，配列七五，颜色白色'
STEPS = (
    ('连续补充', [FIRST, SECOND], SECOND + '，轴体要静音轴'),
    ('延迟改口', ['帮我挑左边那款'], '改成右边那款'),
    ('取消', ['帮我把它加进对比'], None),
)


def verify():
    mini, opened = (records(name) for name in ('mini-skydive', 'open-skydive'))
    sent = set()
    for name, drafts, final in STEPS:
        a, = [r for r in mini if r['label'] == name]
        b, = [r for r in opened if r['label'] == name]
        expected = [final] if final else []
        assert a['prompts'] == drafts + expected and b['partials'] == drafts
        assert a['accepted'] == b['submissions'] == expected
        assert [v for k,v in a['events'] if k == 'input.accepted'] == expected
        assert a['cancelled'] == b['aborted'] == int(name != '连续补充')
        assert b['lookups'] == (drafts if name == '连续补充' else [])
        assert b['verdicts'] == ['临时']*len(drafts) + (['定稿'] if final else [])
        assert [v for k,v in a['events'] if k == 'task.stopped'] == {
            '连续补充':[], '延迟改口':['superseded_by_new_input'], '取消':['user_stop']}[name]
        assert final not in sent
        sent.add(final)
        print(name, '草稿', len(drafts), '提交', len(expected), '中断', b['aborted'])


SETUP = """() => {
  window.KeyMindSpeech={start:async options=>{
    window.accept = text => options.onResult({id:0,text,final:true});
    return {finish:async()=>{},cancel:()=>{}}
  }};
  window.changes=[];
  const record=()=>{
    const v=KeyMindStore.snapshot();
    const row=JSON.stringify([v.total,v.selected,v.picks,v.criteria]);
    if(changes.at(-1)!==row)changes.push(row);
  };
  record();
  new MutationObserver(record).observe(document.querySelector('#store'),{attributes:true,subtree:true,childList:true});
  const request=window.fetch;
  window.fetch=async(...args)=>{
    if(args[0]!=='/api/intent') return request(...args);
    const start=performance.now();
    const response=await request(...args);
    window.httpMs=performance.now()-start;
    window.statusCode=response.status;
    return response;
  };
}"""


def live(port):
    from playwright.sync_api import sync_playwright
    url = f'http://127.0.0.1:{port}'
    passed = 0
    with sync_playwright() as pw, pw.chromium.launch(channel='chrome',headless=True,
            args=['--use-fake-device-for-media-stream']) as browser:
        for name, _, final in STEPS:
            page = browser.new_page(viewport={'width':1440,'height':900}, service_workers='block')
            calls, blocked = [], []

            def guard(route):
                req = route.request
                if req.url.startswith(url+'/'):
                    if req.method == 'GET':
                        return route.continue_()
                    if (req.method=='POST' and urlsplit(req.url).path=='/api/intent' and final
                            and not calls and req.post_data_json.get('text') == final
                            and req.post_data_json.get('spoken') is True):
                        calls.append(1)
                        return route.continue_()
                blocked.append(req.method)
                route.abort()

            page.route('**/*',guard)
            page.goto(url+'/')
            info=page.evaluate("async()=> (await fetch('/api/speech/info')).json()")
            assert info['mode']=='deepseek' and info['assistant']=='deepseek-flash'
            page.locator('#talk').wait_for()
            before=page.evaluate('KeyMindStore.snapshot()')
            assert before['visibleIds']==['K01','K02','K03'] and not before['picks'] and not before['selected']
            page.evaluate(SETUP)
            page.locator('#talk').click()
            page.wait_for_function('typeof window.accept==="function"')
            if final:
                page.evaluate('t=>{window.t0=performance.now();accept(t)}',final)
                page.wait_for_function("""window.statusCode && !document.querySelector('#storeAnswer .stage')
                    .textContent.includes('正在理解') && document.querySelector('#storeAnswer .conclusion').textContent""",
                    timeout=18000)
            else:
                page.evaluate("()=>{window.t0=performance.now();document.querySelector('#endAsk').click()}")
            ms=page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(performance.now()-t0))))")
            page.wait_for_timeout(500)
            after=page.evaluate('KeyMindStore.snapshot()')
            rows=page.locator('#store .overview .item').evaluate_all('a=>a.map(e=>e.dataset.modelId)')
            trace=page.evaluate('()=>({changes:changes.map(s=>JSON.parse(s)),http:window.httpMs,status:window.statusCode})')
            criteria=before['criteria'].copy()
            if name=='连续补充':
                criteria.update(wireless='wiredOnly',layout='75%',colors=['白色'],quiet=True)
            selected='K03' if name=='延迟改口' else None
            target=[3 if name=='连续补充' else 1000,selected,[],criteria]
            ok=(trace['changes']==([[1000,None,[],before['criteria']],target] if final else [target])
                and [after['total'],after['selected'],after['picks'],after['criteria']]==target
                and (sorted(rows)==EXPECTED if name=='连续补充' else rows[:3]==before['visibleIds'])
                and len(calls)==int(bool(final)) and not blocked and (not final or trace['status']==200))
            print(json.dumps(dict(case=name,ok=ok,calls=len(calls),blocked=blocked,rows=rows[:3],
                                  ms=round(ms),trace=trace),ensure_ascii=False),flush=True)
            passed+=ok
            page.close()
    assert passed==len(STEPS), f'通过 {passed}/{len(STEPS)}'


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port',type=int,choices=[8766])
    args=parser.parse_args()
    if not __debug__:
        raise SystemExit('需要开启断言')
    verify()
    if args.live_port:
        live(args.live_port)

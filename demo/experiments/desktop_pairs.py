"""默认只展示合成输入，--live-port 会用 DeepSeek 付费语音和意图接口。"""
import argparse
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.tests import check_condition_live as replay
from playwright.sync_api import sync_playwright

CASES = [
    ('口语', ['然后我我想知道有没有纯有线的键盘我想要那个七五配列的然后要呃白色的我还要静音轴'], [3]),
    ('换序', ['颜色呢要白色还得用静音轴就看纯有线的配列给我选七五的'], [3]),
    ('拆句', ['帮我筛出白色的纯有线键盘配列要七五的', '轴体还得是静音轴'], [6,3]),
    ('只问', ['静音轴是什么意思', '我没说要选左边那款'], ['explain','hold']),
    ('位置', ['我就要左边那把', '把它加进对比栏', '右边那款也加上'], ['left','first','both']),
    ('追加', ['我想知道有没有五百块以内的无线键盘帮我筛出来', '颜色限制成白色'], [310,28]),
]
STOP='结束语音'


def ok(r, target):
    if not r:
        return False
    if target == STOP:
        return r['mic']=='连续语音' and '结束' in r['answer']
    if target in ('left','first','both'):
        return (r['picks']=={'left':[],'first':['K01'],'both':['K01','K03']}[target]
                and (target=='both' or r['selected']=='K01') and r['count']==1000)
    if r['selected'] or r['picks']:
        return False
    if target in ('explain','hold'):
        return r['count']==1000 and (target=='hold' or '静音' in r['answer'] and '轴' in r['answer']
                                     and '静音轴' in r['stage']+r['answer'] and '查' in r['stage'])
    if target in (310,28):
        c=r['criteria']
        return r['count']==target and c['maxFen']==50000 and c['wireless']=='must' and (
            target==310 or c['colors']==['白色'])
    return r['count']==target and sorted(r['ids'])==sorted(replay.EXPECTED if target==3 else replay.BEFORE_CONFIRM)


def text_trial(pw, port, phrases):
    with pw.chromium.launch(channel='chrome',headless=True,args=['--use-fake-device-for-media-stream']) as browser:
        page=browser.new_page(viewport={'width':1440,'height':900})
        page.add_init_script('('+replay.WORKERS+')()')
        page.goto(f'http://127.0.0.1:{port}/')
        page.locator('#talk').wait_for()
        page.evaluate(replay.PROBE)
        page.evaluate("""window.KeyMindSpeech={start:async options=>{
            let id=0;window.feed=t=>options.onResult({id:id++,text:t,final:true});
            return {finish:async()=>{},cancel:()=>{}}
        }}""")
        page.locator('#talk').click()
        page.wait_for_function('typeof window.feed==="function"')
        for i,t in enumerate(phrases,1):
            page.evaluate('text=>{times.push(performance.now());feed(text)}',t)
            page.wait_for_function('i=>screenEvents.some(r=>r.committed>=i && r.paint)',arg=i,timeout=20000)
        return page.evaluate('()=>({times,screen:screenEvents,api:apiEvents})')


def summarize(name, mode, data, goals):
    ends=[]
    for t in data['times']:
        if mode=='audio' and ends and t-ends[-1]<1100:
            ends[-1]=t
        else:
            ends.append(t)
    output=[]
    rows=[r for r in data['screen'] if 'paint' in r]
    for i,goal in enumerate([*goals,STOP],1):
        r=next((r for r in rows if r['committed']==i),None)
        ms=round(r['paint']-ends[i-1]) if r and len(ends)==len(goals)+1 else None
        output.append(dict(goal=goal,passed=ok(r,goal),ms=ms,**({k:r.get(k) for k in
            ('text','stage','answer','selected','picks','count')} if r else {})))
    aligned=len(ends)==len(goals)+1 and max(r['committed'] for r in rows)==len(ends)
    return dict(name=name,mode=mode,aligned=aligned,passed=aligned and all(x['passed'] for x in output[:-1]),
                intent=sum(e['path']=='/api/intent' for e in data['api']),
                asr=sum(bool(e.get('text')) for e in data['api']),
                errors=[e['status'] for e in data['api'] if e['status']!=200],steps=output)


def run(port):
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
        for idx,(name,lines,goals) in enumerate(CASES):
            phrases=[*lines,STOP]
            replay.replay.PHRASES=phrases
            with contextlib.redirect_stdout(io.StringIO()):
                path,duration=replay.replay.build_track(tmp)
            for mode in (['text','audio'] if idx%2==0 else ['audio','text']):
                data=(text_trial(pw,port,phrases) if mode=='text' else
                      replay.measure(pw,port,path,duration,None,False))
                print(json.dumps(summarize(name,mode,data,goals),ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port',type=int)
    args=parser.parse_args()
    if args.live_port is None:
        print(CASES)
    elif 1<=args.live_port<=65535:
        run(args.live_port)
    else:
        parser.error('无效端口')

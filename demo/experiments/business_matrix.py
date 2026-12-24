"""四组调度与真实业务。默认只校验冻结输入，--live 或 --mic 会调用 DeepSeek。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import contextlib
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
from voice_matrix import CASES, EVIDENCE, ORIGIN, build, check_service, live

HERE=Path(__file__).resolve().parent
INPUT='5b1a2556b2a42cf8a278305b91284fc14a45849e70027bfaba42a6d069fe237e'
APP='39be4fd65b8dffdb109bb438d56029b2ec717e7d6348374f23d03a959a0c7ff9'


def frozen():
    data=(EVIDENCE/'matrix-input.jsonl').read_bytes()
    if hashlib.sha256(data).hexdigest()!=INPUT:
        raise ValueError('仅允许已核对的合成输入')
    return {r['name']:r for r in map(json.loads,data.splitlines())}


def read(proc):
    if not select.select([proc.stdout],[],[],12)[0]:
        raise TimeoutError('调度桥未返回')
    value=proc.stdout.readline()
    if not value:
        raise RuntimeError('上游退出')
    return value.strip()


@contextlib.contextmanager
def bridges(mode,args):
    procs={}
    try:
        for label in {'A':[],'B':['mini'],'C':['open'],'D':['open','mini']}[mode]:
            if label=='open':
                root=args.open.resolve()
                cmd=['node','--permission','--allow-fs-read='+str(root),'--allow-fs-read='+str(HERE),
                     str(HERE/'matrix_open.mjs'),str(root)]
            else:
                root=args.mini.resolve()
                cmd=[str(root/'.venv/bin/python'),'-I','-B',str(HERE/'matrix_mini.py'),str(root)]
            proc=procs[label]=subprocess.Popen(cmd,env={'PATH':os.environ['PATH']},stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,text=True)
            if read(proc)!='ready':
                raise RuntimeError('调度桥未就绪')

        def dispatch(final,text):
            status=[]
            for label,proc in procs.items():
                print(json.dumps([final,text]),file=proc.stdin,flush=True)
                output,kind=json.loads(read(proc))
                status.append([label,kind])
                if len(output)!=1:
                    return {'text':None,'status':status}
                text=output[0]
            return {'text':text,'status':status}
        yield dispatch
    finally:
        for proc in procs.values():
            proc.stdin.close()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stdout.close()


def app_variant():
    code=(HERE.parent/'app.js').read_bytes()
    if hashlib.sha256(code).hexdigest()!=APP:
        raise ValueError('前端版本变化，重新核对')
    original="if(inline&&mark.revision!==snapshot().revision&&(!interpretation.command||interpretation.command==='lookup'))"
    replacement=original[:-1]+'&&!window.matrixAdvance(mark,snapshot(),interpretation))'
    if code.decode().count(original)!=1:
        raise RuntimeError('未定位版本检查')
    return code.decode().replace(original,replacement)


def inspect(page):
    return page.evaluate("""()=>({m:matrix,screen:screenEvents.filter(e=>e.paint),times,
        api:apiEvents.filter(e=>e.path.startsWith('/api/speech/')),searches,
        history:KeyMindHistory.list()[0]?.messages.map(({kind,text})=>({kind,text}))||[]})""")


def play(args,mode,track,folder,advance):
    name=track['name']
    parts=track['parts']
    flags=['--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream']
    if args.mic:
        path,duration,sha=build(folder,name)
        if sha!=track['sha']:
            raise RuntimeError('音轨变化')
        flags.append('--use-file-for-fake-audio-capture='+str(path.resolve())+'%noloop')
    errors=[]
    with bridges(mode,args) as dispatch,sync_playwright() as pw,pw.chromium.launch(
            channel='chrome',headless=True,args=flags) as browser:
        page=browser.new_page(viewport={'width':1440,'height':900})
        page.on('pageerror',lambda e:errors.append(e.name))
        page.expose_function('upstream',dispatch)
        page.add_init_script('('+live.WORKERS+')()')
        if advance:
            code=app_variant()
            page.route('**/app.js*',lambda route:route.fulfill(content_type='text/javascript',body=code))
        page.goto(ORIGIN+'/')
        page.locator('#talk').wait_for()
        page.locator('#storePreview').check()
        page.evaluate(live.PROBE)
        page.add_script_tag(path=str(HERE/'matrix_page.js'))
        page.evaluate('([mode,parts])=>installMatrix(mode,parts)',[mode,None if args.mic else parts])
        page.locator('#talk').click()
        if args.mic:
            page.wait_for_timeout(duration+1000)
        else:
            page.wait_for_timeout(parts[-1]['final']+120)
        try:
            page.wait_for_function('n=>screenEvents.some(r=>r.committed>=n && r.paint)',arg=len(parts),timeout=5000)
        except PlaywrightTimeout:
            errors.append('missing')
        page.wait_for_timeout(500)
        data=inspect(page)
        if page.locator('#talk').inner_text()=='结束语音':
            page.locator('#talk').click()
            page.wait_for_timeout(160)
    return report(data,mode,name,parts,args.mic,advance,errors)


def report(data,mode,name,parts,mic,advance,errors):
    m=data['m']
    offset=m.get('start',0)
    events=data['screen']
    if mic:
        groups=[]
        for t in data['times']:
            if not groups or t-groups[-1][1]>680:
                groups.append([t-10,t])
            else:
                groups[-1][1]=t
        finals=[e for e in data['api'] if e.get('text') and e['path']=='/api/speech/audio']
        if len(groups)!=len(parts) or len(finals)!=len(parts):
            errors.append('asr alignment')
        parts=[dict(start=g[0],end=g[1],final=r['end'],request=r['start'],text=r['text'])
               for g,r in zip(groups,finals)]
    steps=[]
    for i,p in enumerate(parts,1):
        row=next((e for e in events if e['committed']==i),None)
        if not row:
            continue
        steps.append(dict(ms=round(row['paint']-offset-p['end']),afterFinal=round(row['paint']-offset-p['final']),
            toRequest=round(p['request']-p['end']),asr=round(p['final']-p['request']),
            paint=round(row['paint']-row['dom']),answer=row['answer'],notice=row['notice'],
            stage=row['stage'],total=row['count'],criteria=row['criteria'],picks=row['picks'],
            selected=row['selected'],ids=row['ids'],text=p['text'],display=row['text'],list=row['list']))
    calls=[dict(early=c['early'],ms=round(c['end']-c['start']) if 'end' in c else None,
                status=c.get('status'),kind=c.get('kind')) for c in m['calls']]
    times=[round(e['end']-e['start'],2) for e in data['searches'] if e['name']=='rank']
    drafts=[round(r['paint']-offset-parts[0]['start']) for r in events if r['draft']] if parts else []
    return dict(mode=mode,advance=advance,mic=mic,name=name,errors=errors+m['failures'],steps=steps,
                calls=calls,hits=m['hits'],rebased=m['rebased'],bridges=m['bridges'],
                changes=m['changes'],history=data['history'],rank=times,
                firstDraft=drafts[0] if drafts else None,asrErrors=[r['status'] for r in data['api'] if r['status']!=200],
                asrCalls=sum(r['path']=='/api/speech/finish' or bool(r.get('text')) for r in data['api']))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mini',type=Path)
    parser.add_argument('--open',type=Path)
    flag=parser.add_mutually_exclusive_group()
    flag.add_argument('--live',action='store_true')
    flag.add_argument('--mic',action='store_true')
    parser.add_argument('--control',action='store_true')
    args=parser.parse_args()
    tracks=frozen()
    app_variant()
    if not (args.live or args.mic):
        print('冻结任务',list(tracks),'定稿',sum(len(r['parts']) for r in tracks.values()))
        return
    if not args.mini or not args.open:
        parser.error('须指定两个已校验的上游源码目录')
    check_service()
    if args.control:
        jobs=[(mode,name,True) for name in ('price','drop') for mode in ('A','D')]
    elif args.mic:
        jobs=[(mode,'price',False) for mode in 'ABCD']
    else:
        jobs=[]
        for i,name in enumerate(tracks):
            order='ABCD'[i%4:]+'ABCD'[:i%4]
            jobs.extend((mode,name,False) for mode in order)
    def run(job):
        mode,name,advance=job
        with tempfile.TemporaryDirectory() as folder:
            return play(args,mode,tracks[name],folder,advance)
    width=1 if args.mic else 2
    with ThreadPoolExecutor(width) as pool:
        for i in range(0,len(jobs),width):
            rows=list(pool.map(run,jobs[i:i+width]))
            for row in rows:
                print(json.dumps(row,ensure_ascii=False),flush=True)
            if any(429 in r['asrErrors'] or any(c['status']==429 for c in r['calls']) for r in rows):
                break


if __name__=='__main__':
    main()

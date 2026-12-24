"""桌面长句和同音确认对照。--live-port 会发送固定合成音频和转写到付费接口。"""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.tests import check_preview_live as replay

BASE = '3b8f92e41e95cf183a765940f36ca5fd782dc753'
STEM = '帮我找一把办公室写报告用的键盘连接方式只要有线的配列选七五配列外壳要白色的轴体我想用'
CASES = {'normal': (STEM+'静音轴','结束语音'), 'confirm': (STEM+'金银轴','对是静音轴','结束语音')}
EXPECTED = ['K25','K403','K763']
BEFORE_CONFIRM = ['K25','K223','K403','K523','K763','K883']
ASSETS = re.compile(r'^(demo/[\w-]+\.(?:js|css|html)|public/catalog\.js)$')


def baseline(repo):
    # 不使用工作区的未跟踪文件，也不解压到项目目录。
    raw = subprocess.check_output(['git','-C',str(repo),'archive',BASE,'demo','public/catalog.js'])
    with tarfile.open(fileobj=io.BytesIO(raw)) as files:
        assets = {'/'+member.name.removeprefix('demo/'):files.extractfile(member).read()
                  for member in files if member.isfile() and ASSETS.fullmatch(member.name)}
    assets['/'] = assets['/index.html']
    return assets


def tracks(directory):
    original = replay.PHRASES
    try:
        for name, phrases in CASES.items():
            replay.PHRASES = phrases
            folder = Path(directory)/name
            folder.mkdir()
            path, duration = replay.build_track(folder)
            yield name, path, duration
    finally:
        replay.PHRASES = original


# 工作线程计时含排队及通信。主线程 rank 是同步调用，可能嵌套在 previewMatches，二者不能相加。
WORKERS = """() => {
  window.searches = [];
  const Original = window.Worker;
  window.Worker = class extends Original {
    constructor(...args){
      super(...args);
      const pending=new Map();
      const post=this.postMessage.bind(this);
      this.postMessage=(msg,...args)=>{
        if(msg.type==='search')pending.set(msg.id,performance.now());
        return post(msg,...args);
      };
      this.addEventListener('message',({data})=>{
        const t=pending.get(data.id);
        if(t===undefined)return;
        pending.delete(data.id);
        searches.push({name:'worker',start:t,end:performance.now(),count:data.ids?.length});
      });
    }
  };
}"""

# 只观察本次隔离页面，禁止记录请求头、音频数据和任意请求正文。
PROBE = """() => {
  const t=()=>performance.now();
  const times=window.times=[], screen=window.screenEvents=[], api=window.apiEvents=[];
  const Original=window.AudioWorkletNode;
  window.AudioWorkletNode=class extends Original {
    constructor(...args){
      super(...args);
      this.port.addEventListener('message',event=>{
        const pcm=new Int16Array(event.data.pcm), end=t();
        for(let i=0;i<pcm.length;i+=160){
          let energy=0;
          for(let j=i;j<i+160&&j<pcm.length;j++)energy+=pcm[j]*pcm[j];
          if(energy>=160**3)times.push(end-(pcm.length-i-160)/16);
        }
      });
    }
  };
  const request=window.fetch;
  window.fetch=async (url,...args)=>{
    const event={path:url,start:t()};
    let res;
    try { res=await request(url,...args); }
    catch(error){api.push({...event,end:t(),status:error.name});throw error;}
    event.status=res.status;
    if(!res.ok) {api.push({...event,end:t()});return res;}
    const read=res.json.bind(res);
    res.json=async()=>{
      const value=await read();
      const final=value.results?.find(s=>s.final);
      if(url==='/api/intent'||final||url==='/api/speech/finish')
        api.push({...event,end:t(),text:final?.text,ms:final?.audioBytes/32});
      return value;
    };
    return res;
  };
  function watch(target,name){
    const original=target[name];
    if(!original)return;
    target[name]=function(...args){
      const start=t(), result=original.apply(this,args), end=t();
      const record={name,start,end};
      if(name==='rank'||name==='previewMatches'){
        record.count=result.length;
        if(result.length<=9)record.ids=result.map(r=>r.id);
      }
      searches.push(record);
      return result;
    };
  }
  watch(KeyMindEngine,'rank');
  watch(KeyMindStore,'previewMatches');
  watch(KeyMindStore,'update');
  const visible=selector=>{
    const el=document.querySelector(selector);
    return el?.getClientRects().length?el.innerText:'';
  };
  let last='';
  function tick(){
    const view={draft:visible('#storeDraft'),text:visible('#storeAnswer .heard'),
      stage:visible('#storeAnswer .stage'),answer:visible('#storeAnswer .conclusion'),
      notice:visible('#storeAnswer .guidance'),list:visible('.resultsLine'),mic:visible('#talk')};
    const key=JSON.stringify(view);
    if(last!==key){
      const dom=t(), state=KeyMindStore.snapshot(), history=KeyMindHistory.list()[0]?.messages||[];
      const row={...view,dom,count:state.total,criteria:state.criteria,
        selected:state.selected,picks:state.picks,committed:history.length,
        ids:Array.from(document.querySelectorAll('#store .overview .item[data-model-id]'),n=>n.dataset.modelId)};
      screen.push(row);
      requestAnimationFrame(()=>row.paint=t());
      last=key;
    }
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}"""


def measure(pw, port, path, duration, assets, preview):
    origin = f'http://127.0.0.1:{port}'
    errors = []
    flags = ['--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream',
             '--use-file-for-fake-audio-capture='+str(path.resolve())+'%noloop']
    with pw.chromium.launch(channel='chrome',headless=True,args=flags) as browser:
        page = browser.new_page(viewport={'width':1440,'height':900})
        page.on('pageerror',lambda exc:errors.append(exc.name))
        page.add_init_script('('+WORKERS+')()')

        def route_static(route):
            if not assets:
                return route.continue_()
            name = route.request.url[len(origin):].split('?',1)[0]
            if name not in assets:
                errors.append('缺少基线资源 '+name)
                return route.abort()
            kind = 'text/javascript' if name.endswith('.js') else 'text/css' if name.endswith('.css') else 'text/html'
            route.fulfill(content_type=kind+'; charset=utf-8',body=assets[name])

        page.route(re.compile('^'+re.escape(origin)+r'/(?:$|[^?]+\.(?:js|css|html)(?:\?.*)?$)'),route_static)
        page.goto(origin+'/')
        page.locator('#talk').wait_for(timeout=8000)
        if preview:
            page.locator('#storePreview').check()
        page.evaluate(PROBE)
        page.locator('#talk').click()
        page.wait_for_timeout(duration+1800)
        data = page.evaluate("""() => ({times,screen:screenEvents,api:apiEvents,searches,
            history:KeyMindHistory.list()[0]?.messages.map(({text,kind,summary})=>({text,kind,summary}))||[]})""")
        if page.locator('#talk').inner_text()=='结束语音':
            page.locator('#talk').click()
        data['errors'] = errors
        return data


def percentiles(values):
    times = sorted(v for v in values if v is not None)
    return {'n':len(times),'p50':times[math.ceil(len(times)*.5)-1],
            'p95':times[math.ceil(len(times)*.95)-1]} if times else {'n':0}


def report(case, data):
    # 同一单调时钟，10 ms RMS 估算话尾。每帧读取可见 DOM，下一帧近似绘制。
    groups = []
    for t in data['times']:
        if groups and t-groups[-1][1]<1100:
            groups[-1][1] = t
        else:
            groups.append([t-10,t])
    events = [row for row in data['screen'] if 'paint' in row]
    asr = [r for r in data['api'] if r['path']=='/api/speech/audio' and r.get('text')]
    extras = [r for r in data['api'] if r['path']=='/api/speech/finish']
    errors = [r for r in data['api'] if r['status']!=200]
    print('请求',json.dumps({'asr':len(asr),'extra':len(extras),'extraStatus':[r['status'] for r in extras],
          'errors':errors,'pageErrors':data['errors']},ensure_ascii=False))
    if not len(groups)==len(asr)==len(data['history'])==len(CASES[case]):
        print('分段、定稿、提交未对齐，停止计算耗时',groups,data['api'],data['history'])
        return []
    rows = []
    for index, ((start,end),speech,item) in enumerate(zip(groups,asr,data['history']),1):
        text = speech['text']
        def delta(a,b=end):
            return round(a-b,2)
        first = next((r for r in events if text in r['text']),None)
        final = next((r for r in events if r['committed']==index),None)
        if not final or not first or text!=item['text']:
            print('缺少屏幕反馈或正式文字不一致',index,text,item)
            continue
        drafts = [(delta(r['paint'],start),r['draft']) for r in events if start<=r['dom']<first['dom'] and r['draft']]
        intent = [r for r in data['api'] if r['path']=='/api/intent' and speech['end']<=r['start']<=final['dom']]
        searches = [r for r in data['searches'] if speech['end']<=r['start']<=final['dom']]
        spans = {key:[delta(r['end'],r['start']) for r in searches if r['name']==key]
                 for key in ('rank','previewMatches','worker','update')}
        previews = [r.get('ids',[]) for r in searches if r['name']=='previewMatches']
        waiting = case=='confirm' and index==1
        correct = final['count']==3 and sorted(final['ids'])==EXPECTED
        if waiting:
            correct = (final['count']==1000 and item['kind']=='question' and '静音轴' in final['answer']
                       and '6 款' in final['answer'] and '3 款' in final['answer']
                       and BEFORE_CONFIRM in previews and EXPECTED in previews)
        elif index==len(groups):
            correct = correct and item['kind']=='finish' and final['mic']=='连续语音'
        else:
            correct = correct and item['kind']=='filter'
        correct = correct and not final['selected'] and not final['picks']
        row = dict(index=index,asr=text,answer=final['answer'],stage=final['stage'],drafts=drafts,
                   case=case,stop=index==len(groups),waiting=waiting,previewIds=previews,
                   voiced=delta(end,start),toRequest=delta(speech['start']),asrCost=delta(speech['end'],speech['start']),
                   intent=[delta(r['end'],r['start']) for r in intent],**spans,
                   searchSets=[r['ids'] for r in searches if 'ids' in r],
                   firstText=delta(first['paint']),finalDOM=delta(final['dom']),paint=delta(final['paint'],final['dom']),
                   result=delta(final['paint']),count=final['count'],ids=final['ids'],correct=correct,
                   firstFromStart=drafts[0][0] if drafts else delta(first['paint'],start))
        rows.append(row)
        print(json.dumps(row,ensure_ascii=False),flush=True)
    return rows


def run(pw, port, recordings, assets=None, preview=False):
    print('前端',BASE if assets else '当前','预览',preview,flush=True)
    results = []
    for name,path,duration in recordings:
        print('合成轨道',name,hashlib.sha256(path.read_bytes()).hexdigest(),flush=True)
        results.extend(report(name,measure(pw,port,path,duration,assets,preview)))
    tasks = [row for row in results if not row['stop']]
    print('不含停录，预期 3 项任务，收到',len(tasks),'正确',sum(r['correct'] for r in tasks))
    for key in ('toRequest','asrCost','firstText','finalDOM','paint','result'):
        print(key,percentiles(row[key] for row in tasks))
    for key in ('intent','rank','previewMatches','worker','update'):
        print(key,percentiles(value for row in tasks for value in row[key]))
    print('正确反馈',percentiles(row['result'] for row in tasks if row['correct']))
    print('严格命中目标三款',percentiles(row['result'] for row in tasks
                                  if row['correct'] and not row['waiting']),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port',type=int,required=True)
    parser.add_argument('--baseline',type=Path,help='独立仓库根目录，使用 git archive 读取 3b8f92e 的前端')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--baseline-only',action='store_true')
    group.add_argument('--preview',action='store_true',help='仅在当前前端开启额外付费的草稿预览')
    group.add_argument('--compare-previews',action='store_true',
                       help='当前前端依次关闭、开启预览，各测两条相同音轨，额外计费')
    args = parser.parse_args()
    if not 1<=args.live_port<=65535 or args.baseline_only and not args.baseline:
        parser.error('请指定有效的端口和基线仓库')
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        recordings = list(tracks(folder))
        if args.baseline:
            run(pw,args.live_port,recordings,baseline(args.baseline))
        if args.compare_previews:
            run(pw,args.live_port,recordings)
            run(pw,args.live_port,recordings,preview=True)
        elif not args.baseline_only:
            run(pw,args.live_port,recordings,preview=args.preview)


if __name__=='__main__':
    main()

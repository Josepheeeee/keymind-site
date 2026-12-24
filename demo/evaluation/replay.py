"""可信快照独立进程，合成输入，保留真实页面、校验、存储与断句。"""
import json
from pathlib import Path
import sys
import threading
from playwright.sync_api import sync_playwright, expect, TimeoutError as Timeout

sys.path.insert(0, sys.argv[1])
from demo.server import DemoServer
from demo.intent import MODEL
from demo.asr import BLOCK, Utterance

# 同一语义按请求协议编码，不按版本号选答案。
SEARCH = {'预算五百，想要无线的':dict(max=500, wireless='must'),
          '我还要带数字区的':dict(numpad=True), '还要白色':dict(colors=['白色']),
          '一百以内':dict(max=100)}
ACTION = {'我要右边这把':('select','right'),'帮我选左边的': ('select','left'), '加':('add','selected'),
          '右边那把也加上': ('add','right'), '对比一下':('compare',''),
          '换个位置':('swap',''), '我想买左边的':('select','left'),
          '选第二款':('select','right'), '选刚才右边那把':('select','right'),
          '我没说要加右边那款':('add','right'), '怎么把这把放到对比里':('add','right'),
          '结束语音':('finish','')}
sent = threading.Event()
release = threading.Event()

def assistant(payload):
    t = payload['本次输入']
    modern = '页面上下文' in payload
    if t == '选刚才右边那把':
        sent.set()
        release.wait(3)
    if t=='改到四百五，顺便解释一下dB':
        return (dict(tool='category_insight',topic='level',change=dict(max=450),evidence='改到四百五')
                if modern else dict(command='lookup',topic='level',max=450))
    if t=='我怎么把这把加入对比？':
        return dict(tool='clarify',reason='action') if modern else dict(question='想了解操作方法吗？')
    if t in SEARCH:
        return dict(tool='product_search', change=SEARCH[t], evidence=t) if modern else SEARCH[t]
    if t in ACTION:
        command, target = ACTION[t]
        obj = dict(command=command)
        if target:
            obj['target'] = target
        return dict(obj, tool='propose_action', evidence=t) if modern else obj
    if t == '我刚才的预算是多少':
        return dict(tool='conversation_fact_lookup',topic='budget') if modern else dict(command='recall',topic='budget')
    if t == '这两把多花一百值吗':
        return dict(tool='compare_products',use='general') if modern else dict(command='value')
    topic = {'这个DB是什么意思':'level','右边那把有数字区吗':'numpad',
             '什么是 PBT':'material','这个是什么意思':'focus'}[t]
    obj = dict(tool='category_insight',topic=topic) if modern else dict(command='lookup',topic=topic)
    if topic=='numpad':
        obj['target']='right'
    if topic=='focus' and not modern:
        return dict(command='explain')
    return obj

def segments(pattern):
    calls=[]
    def transcribe(pcm):
        calls.append(len(pcm)//BLOCK)
        return '测试'
    u=Utterance(remote=transcribe)
    for n in pattern:
        for _ in range(abs(n)):
            u.accept(bytes(BLOCK) if n<0 else b'\x00\x04'*(BLOCK//2))
    u.accept(b'',True)
    return calls

data={k:segments(v) for k,v in dict(pause=[8,-5,8],long=[120],two=[6,-10,6],quiet=[-20],short=[2]).items()}
FAKE="""() => {
window.KeyMindSpeech={start:async options=>{
 window.voice=options;let id=0;
 window.say=text=>voice.onResult({id:id++,text,final:true});
 return {finish:async()=>{if(!options.continuous)say('一百以内')},cancel:()=>{}};
}}}"""
READ="""() => {
 const el=s=>document.querySelector(s), txt=s=>el(s)?.innerText||'',
 row=KeyMindHistory.list()[0], box=s=>el(s)?.getBoundingClientRect(),
 a=box('#reply'), b=box('.composer .voice');
 return {count:txt('#count'),cards:[...document.querySelectorAll('#cards [data-id]')].map(e=>e.dataset.id),
 highlight:el('#cards .selected')?.dataset.id||null, selected:row?.selected||null,
 picks:row?.picks||[], criteria:row?.criteria||{}, turns:row?.messages.length||0,
 answer:txt('#reply'), state:txt('#state'), badge:txt('#pickCount'),
 gap:a&&b?Math.round(b.top-a.bottom):null, height:a?.height, visible:!!(a?.height&&a.top>=0&&a.bottom<=innerHeight)}
}"""
def observe(p):
    p.evaluate('new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r())))')
    return p.evaluate(READ)

def check(browser,url,scene):
    p=browser.new_page(viewport=dict(width=1440,height=900))
    p.set_default_timeout(2200)
    ui=p.locator
    def load(route=''):
        p.goto(url+route)
        p.evaluate(FAKE)
    def guide():
        load()
        ui('#store [data-act=guide]').click()
        ui('#handsFree').wait_for()
    def ask(t):
        f=ui('.guide-dock input')
        f.fill(t)
        f.press('Enter')
        expect(f).to_be_enabled(timeout=3000)
    try:
        if scene=='color':
            load()
            counts=[]
            for c in ('白色','蓝色'):
                ui(f'#store [data-color="{c}"]').click()
                counts.append(ui('.resultsLine').inner_text())
            ui('#query').fill('K10001')
            ui('.zero [data-act=reset]').click()
            counts.append(ui('.resultsLine').inner_text())
            data[scene]=counts
        elif scene in ('ordinal','focus','race','value','library','unclear'):
            load('#D-0-pair-0-1' if scene in ('race','value') else '#library' if scene=='library' else '')
            if not ui('.guide-dock input').count():
                data[scene]=dict(missing='无页内入口')
                return
            if scene=='ordinal':
                ask('选第二款')
            elif scene=='focus':
                ui('[data-open="0"]').first.click()
                ui('#detail [data-term="静音线性轴"]').first.focus()
                ask('这个是什么意思')
            elif scene in ('library','unclear'):
                ask('这个是什么意思')
            elif scene=='value':
                ask('这两把多花一百值吗')
            else:
                ask('我想买左边的')
                before=p.evaluate("""()=>({...KeyMindStore.snapshot(),selected:
                  document.querySelector('#store [data-model-id][data-selected=true]')?.dataset.modelId||null})""")
                with p.expect_response('**/api/intent'):
                    ask_field=ui('.guide-dock input')
                    ask_field.fill('选刚才右边那把')
                    ask_field.press('Enter')
                    if not sent.wait(1):
                        raise RuntimeError('未触发延迟请求')
                    ui('[data-act=swap]').click()
                    release.set()
                expect(ask_field).to_be_enabled()
            s=p.evaluate("""()=>({...KeyMindStore.snapshot(),selected:
                  document.querySelector('#store [data-model-id][data-selected=true]')?.dataset.modelId||null})""")
            data[scene]={k:s.get(k) for k in ('selected','ids','picks','total')}
            if scene=='race':
                data[scene].update(before=before['selected'],original=before['ids'])
            data[scene]['answer']=ui('#storeAnswer').inner_text()
            if scene=='ordinal':
                a=ui('#storeAnswer').bounding_box()
                b=ui('.guide-dock input').bounding_box()
                p.evaluate('window.scrollTo(0,800)')
                p.wait_for_timeout(350)
                data[scene].update(y=a['y'],after=ui('#storeAnswer').bounding_box()['y'],
                                   height=a['height'],gap=b['y']-a['y']-a['height'],scroll=p.evaluate('scrollY'))
        elif scene=='history':
            guide()
            ui('#type').click()
            ui('#text').fill('什么是 PBT')
            ui('#text').press('Enter')
            p.wait_for_function('KeyMindHistory.list().length>0')
            guide()
            ui('#conversations').click()
            ui('[data-resume]').first.click()
            data[scene]=observe(p)
            ui('#conversations').click()
            ui('[data-private]').click()
            old=p.evaluate('KeyMindHistory.list()')
            ui('#mic').click()
            p.evaluate('voice.onLimit()')
            p.wait_for_function("document.querySelector('#text').value.length>0")
            data['limit']=p.evaluate("""()=>({draft:document.querySelector('#text').value,
             notice:document.querySelector('#feedback').innerText,visible:!!document.querySelector('#feedback').offsetHeight,
             count:document.querySelector('#count').innerText})""")
            data['limit']['unchanged']=old==p.evaluate('KeyMindHistory.list()')
            ui('#send').click()
            expect(ui('#count')).to_have_text('0 款')
            data['private']=bool(old and old==p.evaluate('KeyMindHistory.list()'))
        else:
            guide()
            ui('#handsFree').click()
            p.wait_for_function('!!window.say')
            for k,t in scene:
                n=p.evaluate('KeyMindHistory.list()[0]?.messages.length||0')
                p.evaluate('t=>{say(t)}',t)
                try:
                    p.wait_for_function("n=>(KeyMindHistory.list()[0]?.messages.length||0)>n || document.querySelector('#state').innerText==='语音助手'",arg=n,timeout=950)
                except Timeout:
                    pass
                data[k]=observe(p)
                data[k].update(text=t,delta=data[k]['turns']-n)
                if k=='add':
                    p.evaluate(f"voice.onResult({{id:{scene.index((k,t))},text:'右边那把也加上',final:true}})")
                    p.wait_for_timeout(250)
                    data['repeat']=observe(p)
    finally:
        p.close()

base=('base','预算五百，想要无线的')
scenes=['color','ordinal','focus','race','value','history','library','unclear',
 [('mixedBase',base[1]),('mixed','改到四百五，顺便解释一下dB')],
 [base,('db','这个DB是什么意思'),('fact','右边那把有数字区吗'),('budget','我刚才的预算是多少')],
 [('start',base[1]),('pad','我还要带数字区的'),('white','还要白色')],
 [('pair',base[1]),('left','帮我选左边的'),('add','加'),('both','右边那把也加上'),
  ('compare','对比一下'),('again','帮我选左边的'),('swap','换个位置'),('buy','我想买左边的'),('stop','结束语音')],
 [('rightBase',base[1]),('right','我要右边这把')],
 [('guideBase',base[1]),('method','我怎么把这把加入对比？')],
 [('negBase',base[1]),('neg','我没说要加右边那款')],
 [('howBase',base[1]),('how','怎么把这把放到对比里')]]
with DemoServer(0,'deepseek',assistant=assistant) as server, sync_playwright() as pw:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with pw.chromium.launch(channel='chrome',headless=True,args=['--use-fake-device-for-media-stream']) as browser:
            for scene in scenes:
                check(browser,f'http://127.0.0.1:{server.server_port}/',scene)
            print(json.dumps(dict(browser=browser.version,model=MODEL,data=data),ensure_ascii=False))
    finally:
        server.shutdown()

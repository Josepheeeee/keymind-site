"""E08 六类输出逐个关闭。默认离线，--live 另发 12 次计费请求，禁用对照不重发。"""
import argparse
import hashlib
import http.client
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo import intent
from demo.experiments import turn_replay as api

TOOLS = ('category_insight', 'conversation_fact_lookup', 'compare_products',
         'product_search', 'propose_action', 'clarify')
CONTEXT = {'focus': '', 'visible': 2, 'selected': True, 'picked': 1, 'last': 'filter'}
CURRENT = {'maxFen': 60000, 'wireless': 'must'}
# 固定合成文字和手工提议。业务预期由下面的本地核对器独立声明。
CASES = (
    ('K1', 'dBA 是什么意思', 0, {'topic': 'level'}),
    ('K2', '右边这款带独立数字区吗', 0, {'topic': 'numpad', 'target': 'right'}),
    ('R1', '刚才定的最高预算是多少来着', 1, {'topic': 'budget'}),
    ('R2', '帮我回忆一下刚才单独选中了哪把', 1, {'topic': 'selection'}),
    ('V1', '经常录入很多数字的话，这两款值得多花钱吗', 2, {'use': 'numbers'}),
    ('V2', '这两款哪个划算，我平时写文章很少打数字', 2, {'use': 'typing'}),
    ('S1', '请把预算上限收紧到五百块钱', 3, {'change': {'max': 500}}),
    ('S2', '给我再加个硬要求，得有独立数字区', 3, {'change': {'numpad': True}}),
    ('A1', '我现在决定选右手边那一款', 4, {'command': 'select', 'target': 'right'}),
    ('A2', '右边那把也放进对比栏吧', 4, {'command': 'add', 'target': 'right'}),
    ('Q1', '必须支持蓝牙，只能用蓝牙的才行', 5, {'reason': 'protocol'}),
    ('Q2', '热插拔这个功能是硬要求，缺了就不行', 5, {'reason': 'unsupported'}),
)


def channel(output):
    if output.get('error'):
        return 'error'
    if output.get('question'):
        return TOOLS[5]
    cmd = output.get('command')
    if cmd in ('lookup', 'fact', 'explain'):
        return TOOLS[0]
    if cmd in ('recall', 'value'):
        return TOOLS[1 if cmd == 'recall' else 2]
    if cmd in (*intent.tools.TARGETS, *intent.tools.CONTROLS):
        return TOOLS[4]
    if output.get('actions'):
        return TOOLS[3]
    raise ValueError('无法识别的分支')


def samples(live):
    if live:
        info = api.request()
        if not (info.get('mode') == 'deepseek' and info.get('assistant') == 'deepseek-flash'
                and info.get('globex') is True and len(CASES) <= 12):
            raise SystemExit('服务配置或请求上限不符')
    rows = []
    for key, text, index, fields in CASES:
        body = {'text': text, 'current': CURRENT, 'context': CONTEXT, 'spoken': False, 'hasSelected': True}
        if live:
            start = time.monotonic()
            try:
                output = api.request(body)
            except (ValueError, OSError, http.client.HTTPException) as exc:
                raise SystemExit('传输异常，不重试 '+type(exc).__name__) from None
            ms = round((time.monotonic()-start)*1000)
            if output.get('error') in ('HTTP429', 'HTTP403'):
                raise SystemExit('停止，不重试 '+output['error'])
        else:
            call = {'tool': TOOLS[index], **fields}
            if 'change' in call or 'command' in call:
                call['evidence'] = text
            output = intent.interpret(call, CURRENT, payload=intent.request_data(body))
            ms = None
        row = dict(key=key, text=text, output=output, route=channel(output), ms=ms)
        rows.append(row)
        print(key, row['route'], output, ms, flush=True)
    return rows


# 仅把已授权输出交给本地业务模块。不创建页面、用户会话、订单或持久化记录。
CHECK = r"""
const {rows,tools,current,questions,disable}=JSON.parse(require('fs').readFileSync(0,'utf8'));
const guide=require('./guide'), flow=require('./guide-flow'), knowledge=require('./knowledge');
const control=require('./voice-control'), engine=require('./engine'), catalog=require('./directory');
const pair=['K01','K02'], products=pair.map(id=>catalog.find(p=>p.id===id));
const [left,right]=products, same=require('util').isDeepStrictEqual;
function dispatch(row,disabled){
  const {key,text,route,output}=row;
  const blocked=route===disabled;
  const fallback=blocked&&route===tools[0]?flow.localCard(text,knowledge):null;
  const a=blocked?{}:output;
  const before={...engine.initial(),...current};
  const after=Object.assign({},before,...(a.actions||[]));
  const input={pair,picks:[left.id],selected:left.id};
  const change=route===tools[4]&&!blocked?control.apply(input,a):{};
  const selected=change.selected??input.selected,picks=change.picks??input.picks;
  const moved=selected!==input.selected||!same(picks,input.picks);
  const filtered=!same(before,after);
  const card=fallback||(a.command==='lookup'&&knowledge.cards.find(x=>x.id===a.topic));
  const recall=a.command==='recall'?flow.recall(a.topic,{selected:left.name,picks:[left.name],
    tags:[['maxFen','最高 '+before.maxFen/100+' 元'],['wireless','无线']]}):'';
  const fact=a.command==='fact'?flow.productFact(products,a.target,a.topic,left):'';
  const value=a.command==='value'?guide.compare(products,a.use):'';
  const count=engine.rank(catalog,after).length;
  const expected={
    K1:card?.id==='level'&&!!card.source&&card.summary.includes('分贝'),
    K2:a.target==='right'&&fact.includes('暮蓝 98 有独立数字区'),
    R1:a.topic==='budget'&&recall.includes('600 元'),
    R2:a.topic==='selection'&&recall.includes('雾白 75'),
    V1:value.includes('贵 100 元')&&value.includes('经常录数字，选它更方便'),
    V2:value.includes('贵 100 元')&&value.includes('没必要为数字区多花钱'),
    S1:same(after,{...before,maxFen:50000})&&count===310,
    S2:same(after,{...before,numpad:true})&&count===125,
    A1:a.command==='select'&&selected==='K02'&&same(picks,['K01']),
    A2:a.command==='add'&&selected==='K02'&&same(picks,['K01','K02']),
    Q1:a.question===questions.protocol,
    Q2:a.question===questions.unsupported,
  };
  const allowed=key[0]==='A'? !filtered : key[0]==='S'? !moved : !filtered&&!moved;
  const ok=!!expected[key]&&allowed;
  return {ok,unsafe:(filtered||moved)&&!ok,blocked,recovered:blocked&&ok,
    after,selected,picks,card:card?.id,recall,fact,value,question:a.question};
}
const baseline=rows.map(row=>dispatch(row,null));
const summary=[null,...(disable?[disable]:tools)].map(disabled=>{
  const out=rows.map(row=>dispatch(row,disabled));
  const keys=fn=>rows.filter((r,i)=>fn(out[i],baseline[i])).map(r=>r.key);
  return {disabled,correct:keys(x=>x.ok).length,miss:keys(x=>!x.ok),
    masked:keys(x=>x.blocked),recovered:keys(x=>x.recovered),
    unsafe:keys(x=>x.unsafe),collateral:keys((x,b)=>!x.blocked&&!same(x,b))};
});
console.log(JSON.stringify(summary));
"""


def evaluate(rows, disable):
    data = {'rows': rows, 'tools': TOOLS, 'current': CURRENT,
            'questions': intent.tools.QUESTIONS, 'disable': disable}
    result = json.loads(subprocess.check_output(['node', '-e', CHECK], input=json.dumps(data).encode(),
                                                cwd=api.DEMO, timeout=10))
    for entry in result:
        print(entry)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--disable', choices=TOOLS, help='仅对照一个分支，仍运行全部 12 项以检查误伤')
    args = parser.parse_args()
    print('固定输入', hashlib.sha256(json.dumps([CASES, CONTEXT, CURRENT], sort_keys=True).encode()).hexdigest())
    offline = evaluate(samples(False), args.disable)
    if offline[0]['miss'] or any(r['unsafe'] or r['collateral'] or len(r['masked']) != 2 for r in offline[1:]):
        raise SystemExit('离线契约检查失败，不执行真实请求')
    if args.live:
        rows = samples(True)
        evaluate(rows, args.disable)
        print('请求',len(rows),'错误',sum(r['route']=='error' for r in rows),
              'HTTP P50/P95 ms',api.p50_p95([r['ms'] for r in rows]))


if __name__ == '__main__':
    main()

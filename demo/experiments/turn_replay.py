"""E03 定稿与整轮。默认离线验收判分器，--live 才向本机 8766 发 24 次付费意图请求。"""
import argparse
from dataclasses import dataclass
import hashlib
import http.client
import json
import math
from pathlib import Path
import subprocess
import time


@dataclass(frozen=True)
class Case:
    name: str
    lines: tuple
    base: dict
    middle: dict
    end: dict
    counts: tuple
    goal: str = 'filter'


def wifi(yuan):
    return {'maxFen': yuan * 100, 'wireless': 'must'}


WIRED = {'wireless': 'wiredOnly', 'layout': '75%', 'colors': ['白色']}
CASES = (
    Case('A', ('我只看纯有线的，配列要百分之七十五，颜色只留白色', '轴得用静音轴'),
         {}, WIRED, {**WIRED, 'quiet': True}, (6, 3)),
    Case('B', ('给我筛六百块以内能无线用的', '还需要独立数字区'),
         {}, wifi(600), {**wifi(600), 'numpad': True}, (374, 125)),
    Case('C', ('我想知道有没有五百块以内的无线键盘，帮我筛出来', '颜色限制成白色'),
         {}, wifi(500), {**wifi(500), 'colors': ['白色']}, (310, 28)),
    Case('D', ('预算先收紧到五百元', '我改主意了，最多花四百二十元'),
         wifi(600), wifi(500), wifi(420), (310, 201)),
    Case('E', ('把最高价放宽到六百元', '在这个数上再减七十块'),
         wifi(500), wifi(600), wifi(530), (374, 334)),
    Case('F', ('先别选左边那款', '右手那款也不要加进对比栏'),
         wifi(500), wifi(500), wifi(500), (310, 310), 'hold'),
    Case('G', ('预算降到三百五十元', '取消本轮操作'),
         wifi(600), wifi(350), wifi(600), (117, 374), 'cancel'),
    Case('H', ('我需要一把带独立数字区的无线键盘', '数字区就不限了，预算别超过四百块'),
         {}, {'wireless': 'must', 'numpad': True}, wifi(400), (199, 177)),
)
CONTEXT = {'focus': '', 'visible': 2, 'picked': 0, 'selected': False, 'last': 'filter'}
DEMO = Path(__file__).resolve().parents[1]
HOST = '127.0.0.1:8766'

# 复用产品会话与筛选规则。每次重建本任务的输入前缀，保留本轮草稿，不写历史存储。
SESSION_JS = r"""
const Session=require('./session'), products=require('./directory'), engine=require('./engine');
const {base,answers,finish,expected,goal}=JSON.parse(require('fs').readFileSync(0,'utf8'));
const init={...engine.initial(),...base}, wanted={...engine.initial(),...expected};
const same=require('util').isDeepStrictEqual;
const ids=rows=>rows.map(p=>p.id).sort();
const state=new Session(products);
state.patch(base);
const round=state.begin();
const leg=(answer,id)=>state.segment(round,{id,final:true,text:'测试',interpretation:answer});
answers.forEach((answer,i)=>{
  leg(answer,i);
  if(answer.command==='cancel') state.cancel();
});
if(finish) state.finish(round);
const count=state.matches.length, current=state.current;
const exact=same(current,wanted)&&same(ids(state.matches),ids(engine.rank(products,wanted)));
const history=state.history.length;
const saved=history===(finish&&goal==='filter'?1:0);
// 独立故障注入。首个真实答复后取消，或整轮请求发出后取消，再重投末条答复。
const stale=new Session(products);
stale.patch(base);
const old=stale.begin();
if(answers.length===2)stale.segment(old,{id:0,final:true,text:'测试',interpretation:answers[0]});
stale.cancel();
stale.segment(old,{id:1,final:true,text:'测试',interpretation:answers.at(-1)});
const safe=!stale.finish(old)&&same(stale.current,init)&&!stale.active&&!stale.history.length;
console.log(JSON.stringify({current,count,exact,saved,history,safe}));
"""


def measure(case, answers, finish):
    data = {'base': case.base, 'answers': answers, 'finish': finish, 'goal': case.goal,
            'expected': case.end if finish else case.middle}
    return json.loads(subprocess.check_output(['node', '-e', SESSION_JS], cwd=DEMO,
                                              input=json.dumps(data).encode(), timeout=8))


def approved(answer, goal):
    if 'error' in answer:
        return False
    if goal == 'cancel':
        return answer.get('command') == 'cancel' and not answer.get('actions')
    if goal == 'hold':
        return not answer.get('command') and not answer.get('actions') and bool(answer.get('question'))
    return bool(answer.get('actions')) and not answer.get('command') and not answer.get('question')


def request(payload=None):
    connection = http.client.HTTPConnection(HOST, timeout=18)
    headers = {'Origin': 'http://' + HOST, 'Content-Type': 'application/json', 'X-KeyMind-Mode': 'deepseek'}
    try:
        if payload is None:
            connection.request('GET', '/api/speech/info')
        else:
            connection.request('POST', '/api/intent', json.dumps(payload), headers)
        response = connection.getresponse()
        if response.status != 200:
            return {'error': 'HTTP' + str(response.status)}
        return json.loads(response.read())
    finally:
        connection.close()


def check():
    if not 5 <= len(CASES) <= 8 or len(CASES) * 3 > 30:
        raise ValueError('组数或请求计划越界')
    for case in CASES:
        assert len(case.lines) == 2
        first = {'actions': [case.middle]} if case.goal != 'hold' else {'question': '测试'}
        last = {'cancel': {'command': 'cancel'}, 'hold': {'question': '测试'}}.get(case.goal)
        last = last or {'actions': [{**{k: None for k in case.middle}, **case.end}]}
        for replies, finish in [([first], False), ([first, last], True), ([last], True)]:
            mark = measure(case, replies, finish)
            assert mark['count'] == case.counts[int(finish)] and mark['exact'] and mark['saved'] and mark['safe'], case.name
    assert not measure(CASES[0], [{'actions': [WIRED]}], True)['exact']
    assert not approved({'actions': [], 'command': 'add'}, 'hold')
    assert not approved({'question': '测试'}, 'cancel')
    print('离线判分通过，计划', len(CASES)*3, '次 POST。样本 SHA256',
          hashlib.sha256(json.dumps([vars(c) for c in CASES] + [CONTEXT], sort_keys=True).encode()).hexdigest())


def run(case, mode):
    lines = case.lines if mode == 'S' else ['。'.join(case.lines)]
    current, answers, times, results = case.base, [], [], []
    for i, text in enumerate(lines):
        finish = i + 1 == len(lines)
        goal = case.goal if finish or case.goal == 'hold' else 'filter'
        payload = {'text': text, 'current': current, 'context': CONTEXT, 'spoken': True, 'hasSelected': False}
        start = time.perf_counter()
        try:
            answer = request(payload)
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise SystemExit('传输异常，立即停止，不重试 ' + type(exc).__name__) from None
        times.append(round((time.perf_counter()-start)*1000))
        if answer.get('error') in ('HTTP429', 'HTTP403'):
            raise SystemExit('服务拒绝，立即停止，不重试 ' + answer['error'])
        answers.append(answer)
        mark = measure(case, answers, finish)
        current = mark['current']
        ok = (mark['exact'] and mark['saved'] and mark['count'] == case.counts[int(finish)]
              and approved(answer, goal))
        results.append(ok)
        print(case.name, mode, i+1, times[-1], 'ms', mark['count'], '款', '通过' if ok else '失败',
              answer.get('command') or answer.get('error') or ('追问' if answer.get('question') else answer.get('actions')),
              '历史', mark['history'], flush=True)
    return {'times': times, 'final': results[-1], 'all': all(results), 'late': mark['safe'],
            'state': mark['exact'], 'errors': sum('error' in a for a in answers),
            'unexpected': sum(bool(a.get('command') and not (a['command']=='cancel' and case.goal=='cancel'
                                                               and a is answers[-1])) for a in answers),
            'negated_write': any(a.get('command') or a.get('actions') for a in answers) and case.goal == 'hold'}


def p50_p95(ms):
    return [sorted(ms)[math.ceil(len(ms)*p)-1] for p in (.50, .95)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    check()
    if not args.live:
        return
    info = request()
    if info.get('mode') != 'deepseek' or info.get('assistant') != 'deepseek-flash' or info.get('globex') is not True:
        raise SystemExit('服务配置不符，未发送文字')
    rows = {'S': [], 'W': []}
    for i, case in enumerate(CASES):
        for mode in ('SW' if i % 2 == 0 else 'WS'):
            rows[mode].append(run(case, mode))
    for mode, group in rows.items():
        times = [t for row in group for t in row['times']]
        print(mode, {k: sum(row[k] for row in group) for k in group[0] if k != 'times'},
              '请求', len(times), '每请求', p50_p95(times), '任务累计', p50_p95([sum(x['times']) for x in group]),
              '末次请求', p50_p95([x['times'][-1] for x in group]),
              '正确任务累计，未达计无穷', p50_p95([sum(x['times']) if x['all'] else math.inf for x in group]))


if __name__ == '__main__':
    main()

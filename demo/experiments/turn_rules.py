"""E03 离线逐句。S 回放旧决策，R 使用现有规则，H 仅整句单项使用规则。"""
from collections import Counter
import hashlib
import json
import subprocess

if __package__:
    from . import turn_replay as turns
else:
    import turn_replay as turns


# S 串行实测的结构化决策。键是按 turn_replay.run 的确定性输入和上句实测值
# 重建的完整请求摘要，非按样本编号索引。追问仅记录分支，不构造问句或澄清上下文。
OBSERVED = {
    '92520c6c30ebcd5cf27ab73c5677a1edde4afacc96ac05f776c80748e7613ec4': {'actions': [{'wireless': 'wiredOnly'}, {'layout': '75%'}, {'colors': ['白色']}]},  # A1
    '2e079017ca8cece54e07bc573aa8ce59a4c2cbcc43352c9d0db79d10b821bbf4': {'actions': [{'quiet': True}]},  # A2
    '70fc316476b9235e643b1624ba9f2381d23da44ddffc135db97a6a4e92e58a52': {'actions': [{'maxFen': 60000}, {'wireless': 'must'}]},  # B1
    '7ce7fe34d83375d7541cb7922510da6ed00bc72346590ab7d5a30ca6f826b65e': {'actions': [{'numpad': True}]},  # B2
    'e7727dafd204b9b72752d1cc4b38e75c2bf0512d97ecc337106a26297d8c51c6': {'question': True},  # C1
    '1aac3d81aac0c03c07037efab5287a394f4dc53953b1ea8cac1fe8f4a688d0f2': {'actions': [{'colors': ['白色']}]},  # C2
    'd8f103bab1002b6e15e308fb9174e85f7eccdaec549700dbca699c2e9168e43b': {'actions': [{'maxFen': 50000}]},  # D1
    '26bb6b1b1b85ab3cdd80da206c102c5609b306b3563ec5670d4f95fc3a6ae928': {'actions': [{'maxFen': 42000}]},  # D2
    'e1ac993d530a1d0e43f6e158b35f4fe2433557fdbaa4e1f4619ffee23efeabd2': {'actions': [{'maxFen': 60000}]},  # E1
    '1634509fff15aebbd6a9e95a03e58bd38e631efb9c2385d97f98b03da89c4a4c': {'actions': [{'maxFen': 53000}]},  # E2
    '8ca7b23ed7b1d9595405eb8d42d87912cc32830a8455e8086009b2352eed40d0': {'question': True},  # F1
    'cb5c5b3d6fedb3d15d37adeedbd73076eaa08a36334c06c33c6128adac7631b7': {'question': True},  # F2
    '5f4debe1e56794d4f743d68f8df7f4dc5119d9d61234de4d08a653a9d8043437': {'actions': [{'maxFen': 35000}]},  # G1
    'bbe7079a49bcb3ea2ad511cafca2141584d0df823f13d8cb00664d2c4e59faea': {'command': 'cancel', 'actions': []},  # G2
    '49b7a5e5a34e513708f037d90ec8cd93957ceb8a0dcf77f10551ecf7817881a6': {'actions': [{'numpad': True}, {'wireless': 'must'}]},  # H1
    '5d4286d2ba4f3325528279af9891e8e5100de1bdb15daa8845e2be3268f406ee': {'actions': [{'maxFen': 40000}, {'numpad': None}]},  # H2
}

# 真实解析调用 require('./engine')。另在隔离上下文给同一份代码加只读观测点，
# 核对解析输出完全一样后，仅取内部词元的类别及边界。未导出、修改或复制规则。
PARSE = r"""
const fs=require('fs'), vm=require('vm'), engine=require('./engine');
const {text,current}=JSON.parse(fs.readFileSync(0,'utf8'));
const answer=engine.parse(text,current,{partial:false});
const source=fs.readFileSync('./engine.js','utf8');
const marker='const tokens = tokenize(text);';
if(source.split(marker).length!==2) throw Error('请重新核对分词位置');
const sandbox={module:{exports:{}},trace:null};
vm.runInNewContext(source.replace(marker,marker+
  'trace={text,spans:tokens.map(({kind,at,end})=>({kind,at,end}))};'),sandbox);
const inspected=sandbox.module.exports.parse(text,current,{partial:false});
if(JSON.stringify(inspected)!==JSON.stringify(answer)) throw Error('观测改变了解析结果');
const {text:normalized,spans}=sandbox.trace;
const span=spans[0];
const entire=spans.length===1 && span.at===0 && span.end===normalized.length &&
  normalized===text.normalize('NFKC').replace(/\s+/g,'');
console.log(JSON.stringify({answer,kind:entire?span.kind:null}));
"""
SIMPLE = {'budget', 'bound', 'limit', 'range', 'wired', 'pad', 'noPad'}


def parse(text, current):
    result = json.loads(subprocess.check_output(
        ['node', '-e', PARSE], cwd=turns.DEMO, timeout=8,
        input=json.dumps({'text': text, 'current': current}).encode()))
    answer, kind = result['answer'], result['kind']
    if answer.get('control') == 'cancel':
        answer['command'] = 'cancel'
    simple = (kind in SIMPLE and len(answer['actions']) == 1 and not answer.get('control'))
    cancel = kind == 'cancel' and answer.get('control') == 'cancel' and not answer['actions']
    certain = (simple or cancel) and not any(answer.get(k) for k in ('choice', 'pending', 'question'))
    return answer, certain


def digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def request_body(text, current):
    return {'text': text, 'current': current, 'context': turns.CONTEXT, 'spoken': True, 'hasSelected': False}


def check():
    if digest([vars(c) for c in turns.CASES] + [turns.CONTEXT]) != (
            '272b34344b99e4bcdea0045b12e0f28d45a66756a85a4ee7dcb1f82111ddb330'):
        raise RuntimeError('S 的输入、预期或上下文已有变化')
    # 正反例只验分流器，不进 8 组统计。缺失、空值、附加字段分别构成不同请求。
    if not parse('上限三百元', {})[1] or any(parse(text, {})[1] for text in (
            '请问上限三百元', '上限三百元？', '上限三百元还要热插拔', '上限三百元上限四百元', '选右边')):
        raise RuntimeError('分流边界检查失败')
    probe = request_body(turns.CASES[0].lines[0], {})
    if digest(probe) not in OBSERVED or any(digest({**probe, **delta}) in OBSERVED for delta in (
            {'text': probe['text']+'。'}, {'current': {'maxFen': None}}, {'spoken': False},
            {'context': {**turns.CONTEXT, 'visible': 1}}, {'clarify': ''})):
        raise RuntimeError('复用边界检查失败')


def replay(case, path, stats):
    current, answers, steps, passed = case.base, [], [], []
    for i, text in enumerate(case.lines):
        finish = i == len(case.lines)-1
        goal = case.goal if finish or case.goal == 'hold' else 'filter'
        if path != 'S':
            rule, certain = parse(text, current)
        if path == 'R' or (path == 'H' and certain):
            answer = rule
            source = '规则'
        else:
            answer = OBSERVED.get(digest(request_body(text, current)))
            if answer is None:
                stats['未测任务'] += 1
                print(path, case.name, *steps, '缺少同请求的回包，余下未测')
                return
            source = '回放'
        stats[source] += 1
        answers.append(answer)
        state = turns.measure(case, answers, finish)
        current = state['current']
        ok = (state['exact'] and state['saved'] and state['count'] == case.counts[int(finish)]
              and turns.approved(answer, goal) and not answer.get('choice'))
        passed.append(ok)
        command = answer.get('command') or answer.get('control') or answer.get('choice')
        stats['多余命令'] += bool(command and not (command == 'cancel' and goal == 'cancel'))
        stats['否定写入'] += bool(goal == 'hold' and (command or answer.get('actions')))
        stats['最终通过' if finish else '首句通过'] += ok
        kind = command or ('追问' if answer.get('question') else
                           '待补' if answer.get('pending') else answer['actions'])
        steps.append((source, kind, state['count'], ok))
    stats['完成测量'] += 1
    stats['整项通过'] += all(passed)
    stats['最终状态一致'] += state['exact']
    stats['外部取消安全'] += state['safe']
    stats['缺问句原文'] += any(answer.get('question') is True for answer in answers)
    print(path, case.name, *steps, '历史', state['history'])


def main():
    check()
    for path in ('S', 'R', 'H'):
        stats = Counter()
        for case in turns.CASES:
            replay(case, path, stats)
        print(path, dict(stats))


if __name__ == '__main__':
    main()

"""E03 离线单因素对照。固定手工提议，只从内存中的授权词组去掉“想知道”。"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from types import FunctionType
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo import intent

PAGE = {'focus': '', 'visible': 2, 'picked': 1, 'selected': True, 'last': 'filter'}


def change(**values):
    return {'tool': 'product_search', 'change': values}


def action(command, **kwargs):
    return {'tool': 'propose_action', 'command': command, **kwargs}


def mixed(evidence):
    return {'tool': 'category_insight', 'topic': 'level', 'change': {'max': 500}, 'evidence': evidence}


# 每项依次为编号、自造输入、手工工具提议、预期的受限输出。None 表示必须拦下并追问。
# 故意让一部分提议违背输入，考察服务端能否独立兜底。成对重复的输入分别检验新旧值。
C = '我想知道有没有五百块以内的无线键盘，帮我筛出来'
REVISION = '我想知道这款的报价，帮我改到四百元，不对，上限改成三百八十元'
CASES = (
    ('S1', C, change(max=500, wireless='must'), {'maxFen': 50000, 'wireless': 'must'}),
    ('S2', C+'。颜色限制成白色', change(max=500, wireless='must', colors=['白色']),
     {'maxFen': 50000, 'wireless': 'must', 'colors': ['白色']}),
    ('S3', '想知道有多少白色的，只给我看白色', change(colors=['白色']), {'colors': ['白色']}),
    ('S4', '帮我筛带独立数字区的键盘', change(numpad=True), {'numpad': True}),

    ('Q1', '只想知道静音轴的意思', {'tool': 'category_insight', 'topic': 'silent'},
     {'command': 'lookup', 'topic': 'silent'}),
    ('Q2', '想知道右边这款有没有数字区', {'tool': 'category_insight', 'topic': 'numpad', 'target': 'right'},
     {'command': 'fact', 'topic': 'numpad', 'target': 'right'}),
    ('Q3', '只想知道右边这款有没有数字区', change(numpad=True), None),
    ('Q4', '我想知道这款支持无线吗', change(wireless='must'), None),

    ('M1', '我想知道分贝的意思，帮我筛五百元以内的', mixed('帮我筛五百元以内的'),
     {'command': 'lookup', 'topic': 'level', 'maxFen': 50000}),
    ('M2', '预算改成五百，顺便讲讲分贝', mixed('预算改成五百'),
     {'command': 'lookup', 'topic': 'level', 'maxFen': 50000}),
    ('M3', '我只想知道五百元以内这几把的分贝数', mixed('五百元以内'), None),
    ('M4', '我想知道分贝的意思', mixed('预算改成五百'), None),

    ('N1', '先别改颜色，我只想知道白色这把的尺寸', change(colors=['白色']), None),
    ('N2', '我想知道如果我把预算改成五百会怎样', change(max=500), None),
    ('N3', '我只想知道轴体差别，我没说要静音轴', change(quiet=True), None),
    ('N4', '我想知道价格，别给我选左边这把', action('select', target='left'), None),

    ('D1', '我想知道选右边那款之后页面会怎样变化', action('select', target='right'), None),
    ('D2', '我只想知道加入左边这把要几步', action('add', target='left'), None),
    ('D3', '我想知道清空对比后能否恢复原来的选择', action('clear'), None),
    ('D4', '我想知道怎么删除右边那款', action('remove', target='right'), None),

    ('R1', REVISION, change(max=380), {'maxFen': 38000}),
    ('R2', REVISION, change(max=400), None),
    ('R3', '我想知道库存，先看白色，算了，不要白色', change(colors=['白色']), None),
    ('R4', '我想知道价格，先按五百筛，等等，别改预算', change(max=500), None),
)


def ablate(authorize):
    # 不替换输入文字或引文。只复制当前进程中的函数，要求其常量符合已审核的基线。
    words = ('解释', '讲讲', '想了解', '想知道')
    code = authorize.__code__
    constants = code.co_consts
    if constants.count(words) != 1:
        raise RuntimeError('授权规则或解释器常量格式已变，请重新核对实验基线')
    variant = code.replace(co_consts=tuple(words[:-1] if c == words else c for c in constants))
    return FunctionType(variant, authorize.__globals__, authorize.__name__)


def evaluate(text, proposal, expected):
    if 'change' in proposal or proposal['tool'] == 'propose_action':
        proposal = {'evidence': text, **proposal}
    payload = intent.request_data({'current': {}, 'text': text, 'spoken': True, 'context': PAGE})
    output = intent.interpret(proposal, {}, payload=payload)
    changes = output.get('actions', [])
    actual = {k: v for part in changes for k, v in part.items()}
    actual.update({k: v for k, v in output.items() if k not in ('actions', 'question')})
    wrote = bool(changes) or actual.get('command') in ('select', 'add', 'remove', 'clear')
    if output.get('question') and not actual:
        return '拦截' if expected is None else '误拦'
    if expected is not None and actual == expected:
        return '通过'
    return '误放' if wrote else '其他错误'


def main():
    baseline = intent.tools.authorize
    rows = {}
    print('输入 SHA256', hashlib.sha256(json.dumps([PAGE, CASES], sort_keys=True).encode()).hexdigest())
    for group, rule in [('A', baseline), ('B', ablate(baseline))]:
        with patch.object(intent.tools, 'authorize', rule):
            rows[group] = {key: evaluate(*case) for key, *case in CASES}
    if intent.tools.authorize is not baseline:
        raise RuntimeError('授权函数未恢复')
    for key in rows['A']:
        print(key, rows['A'][key], rows['B'][key])
    for group, outcomes in rows.items():
        counts = Counter(outcomes.values())
        print(group, '正确', counts['通过']+counts['拦截'], '/', len(outcomes), dict(counts))


if __name__ == '__main__':
    main()

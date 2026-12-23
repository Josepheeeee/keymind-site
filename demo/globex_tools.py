"""借鉴 Globex 主助手的工具分工。单次 JSON 提议，实际查库、核价与写入留给页面。

不引入 AgentScope、外部数据或可执行的模型代码。每次请求仅看本轮快照，
不存会话。模型不能指定商品、价格事实、引用、历史原文或任意追问文案。
"""
from unicodedata import normalize


FOCUS = ('', '配列', '轴体', '独立数字区', '宽 × 深', '连接方式', '热插拔', '键帽', '配色', '整机声级 dB',
         '风格与配色', '键帽高度', '材质', '字符工艺', '套件内容', '空格键规格', '包含键盘', '键位覆盖',
         '手感', '触发压力', '触发行程', '总行程', '触底压力', '针脚', '包装价', '录音配置')
TOPICS = {
    'wireless': '连接方式', 'layout': '配列', 'numpad': '数字区', 'playback': '试听与实测区别',
    'level': 'dB、dBA、分贝、声级', 'budget': '参考价规则', 'material': 'PBT、ABS',
    'profile': '键帽高度', 'legends': '字符工艺', 'coverage': '键位覆盖', 'feel': '线性段落',
    'force': '触发力和触底力', 'travel': '行程', 'curve': '压力曲线', 'packs': '整包计价',
    'silent': '静音轴',
}
RECALL = ('budget', 'criteria', 'selection', 'picks')
TARGETS = {'select': ('left', 'right'), 'add': ('left', 'right', 'both', 'selected'),
           'remove': ('left', 'right', 'both', 'selected')}
CONTROLS = ('compare', 'swap', 'clear', 'back', 'next', 'finish', 'cancel', 'undo', 'reset')
LAST = ('', 'fact', 'lookup', 'explain', 'value', 'recall', 'filter', 'question', *TARGETS, *CONTROLS)
# 选中、加对比和删除不是同一种授权。只对可能覆盖用户选择的命令复核动作依据。
ACTION_TERMS = {
    'add': ('加', '放', '对比', '一起比'),
    'remove': ('移', '删', '取出', '拿掉', '去掉', '撤', '取消'),
    'clear': ('清', '全删', '都删', '移除', '去掉'),
    'reset': ('重置', '重新', '清', '默认', '恢复', '不限', '取消所有'),
    'undo': ('撤', '上一步', '回退', '退回'),
}
SIDES = {'left': ('左', '第一', '第1'), 'right': ('右', '第二', '第2')}
QUESTIONS = {
    'uncertain': '我没听准你的意思。想了解参数，还是要调整筛选？',
    'target': '你指的是哪一款？请说一下具体型号。',
    'action': '我先保留原来的选择。你想了解商品，还是要调整对比？',
    'budget': '想把最低价、最高价还是整个范围改到多少？',
    'protocol': '目前只能核实是否支持无线，无法确认蓝牙或 2.4G。只按无线筛选可以吗？',
    'unsupported': '目前没有可靠资料核实这项要求。要改用哪些条件筛选？',
    'price': '目前只能比较本页两款的示例报价。你想比较哪两款？',
}
# 对话中的原话与页面取证分开。工具只指定查询意图，程序再绑定商品和证据。
PROMPT = """
以上条件仅用于 change 对象。按整句意思只提议一个工具，输出下面一种 JSON，不增添字段，不写回答。
页面上下文的 focus 是参数名，visible 是可见款数，picked 是对比栏款数，selected 表示有已选款，last 是上轮意图。它们不是本次命令。不要复用上轮操作。先区分用户问知识、问会话事实、问取舍还是明确要改动。
1. 查术语或原理 {"tool":"category_insight","topic":"level"}。topic 可选 focus(当前参数或文章)、""" + '、'.join(
    f'{key}({meaning})' for key, meaning in TOPICS.items()) + """。明确说出术语时优先查该术语。泛指“这个”“刚才说的那个”询问含义、手感或噪声时，返回 {"tool":"category_insight","topic":"focus"}，由页面定位并在无唯一目标时追问。例如 focus 为轴体，问“你刚才说的这个是啥意思”，要解释当前轴体，不回查筛选，也不需要先澄清。解释无线、不懂数字区、问静音轴是否安静均不改条件。
问某款具体有没有某项配置或多少钱时，查商品事实 {"tool":"category_insight","topic":"numpad","target":"this"}。topic 只限 numpad、wireless、layout、switch、price。target 为 this（指这款）、left、right、selected（明确指已选），不加 change。问术语含义不加 target。
2. 回查 {"tool":"conversation_fact_lookup","topic":"budget"}。问自己之前预算多少用 budget，已设要求用 criteria，选过哪把用 selection，对比栏有什么用 picks。不能把回查当成新要求。
3. 问两款区别、差价、贵的值不值或接着谈用途 {"tool":"compare_products","use":"general"}。常录数字用 numbers，主要打字、写代码或少输数字用 typing。例：“那我主要写文档呢”接着比较，不筛选。禁止预测成交价。
4. 明确要改条件 {"tool":"product_search","change":{"numpad":true},"evidence":"还要带数字区的"}。只写本次增量。例：“还要白色”只追加颜色。“右边的数字键我不要”改数字区，不选商品。答复上次追问时，补全之前尚未生效且仍然有效的条件。
5. 只有用户明确同时要求改条件并问了具体术语，才允许 {"tool":"category_insight","topic":"level","change":{"max":450},"evidence":"改到四百五"}。不能对纯提问附加 change。
6. 明确页面操作 {"tool":"propose_action","command":"select","target":"left","evidence":"我要左边这把"}。select 仅选中，“买右边的”也是选中，不能下单。add 加到对比，remove 移出对比，目标 left/第一款、right/第二款、both/两款、selected/它或已选款。select 只允许 left、right。说“加一下”用 add 和 selected。选好再加入优先 add。其余命令不带 target：compare 打开对比，swap 交换，clear 清空对比，back 返回候选，next 换一批，finish 停录，cancel 取消本轮，undo 撤销，reset 重置筛选。
7. 拿不准 {"tool":"clarify","reason":"uncertain"}。reason 还可选 target 指代不明、action 否定购买/假设/问操作方法/操作混杂、budget 金额含糊、protocol 必须支持某无线协议、price 跨平台或历史价格、unsupported 未知条件如品牌、热插拔、尺寸、实测噪声。任何要求不能核验，都不要漏掉它继续筛选。
每次 change 或 propose_action 必须带 evidence，逐字摘录本次原话中直接要求改动的连续片段，保留原转写、方向和否定。不可用历史或猜测代替。语音候选仅供理解，结合全句决定，不能自行修正数字、否定和方向；有歧义先追问。"""


def compact(text):
    return ''.join(normalize('NFKC', text).casefold().split())


def page_context(value):
    """只允许已知参数名、枚举和数量。页面商品编号、回复和完整历史不会转发。"""
    if not isinstance(value, dict):
        raise ValueError
    page = {key: value.get(key) for key in ('focus', 'visible', 'picked', 'selected', 'last')}
    if (page['focus'] not in FOCUS or page['last'] not in LAST or type(page['selected']) is not bool
            or any(type(page[key]) is not int or not 0 <= page[key] <= 2 for key in ('visible', 'picked'))):
        raise ValueError
    return page


def voice_hints(text):
    # 仅给语音转写中的潜在同音词，不改用户输入，也不从候选直接生成动作。
    q = compact(text)
    hints = {word: 'dB' for word in ('迪比', '低比') if word in q}
    if '无限' in q and not any(term in q for term in ('无限制', '无限预算', '预算无限', '无限量')):
        hints['无限'] = '无线'
    if '业加上' in q:
        hints['业加上'] = '也加上'
    return hints


def ask(reason):
    if not isinstance(reason, str) or reason not in QUESTIONS:
        raise ValueError
    return {'question': QUESTIONS[reason]}


def unpack(call, payload):
    """严格解包模型的单个提议，转换成既有解析器的输入，不执行商品操作。"""
    tool = call.get('tool')
    if tool == 'clarify' and set(call) == {'tool', 'reason'}:
        return ask(call['reason'])
    if tool == 'conversation_fact_lookup' and set(call) == {'tool', 'topic'}:
        topic = call['topic']
        # 模型已判断为只读回查。点名对比栏时绑定该控件，不能用最后单选替代。
        if topic == 'selection' and '对比栏' in compact(payload['本次输入']):
            topic = 'picks'
        return {'command': 'recall', 'topic': topic}
    if tool == 'compare_products' and set(call) == {'tool', 'use'}:
        return {'command': 'value', 'use': call['use']}
    if tool == 'category_insight' and set(call) == {'tool', 'topic', 'target'}:
        return {'command': 'fact', 'topic': call['topic'], 'target': call['target']}
    if tool == 'category_insight' and set(call) == {'tool', 'topic'}:
        if call['topic'] == 'focus':
            return {'command': 'explain'}
        return {'command': 'lookup', 'topic': call['topic']}

    # 有写入可能的提议必须能在本次原话中定位。拒绝任意嵌套命令或自带事实。
    if tool == 'propose_action' and set(call) <= {'tool', 'command', 'target', 'evidence'}:
        command = call.get('command')
        if not isinstance(command, str) or command not in (*TARGETS, *CONTROLS):
            raise ValueError
        result = {'command': command}
        if 'target' in call:
            if command not in TARGETS:
                raise ValueError
            result['target'] = call['target']
    elif tool in ('product_search', 'category_insight'):
        allowed = {'tool', 'change', 'evidence'}
        if tool == 'category_insight':
            allowed.add('topic')
        change = call.get('change')
        if (set(call) - allowed or not isinstance(change, dict) or not change
                or set(change) & {'question', 'command', 'target', 'topic'}):
            raise ValueError
        result = dict(change)
        if tool == 'category_insight':
            result.update(command='lookup', topic=call.get('topic'))
    else:
        raise ValueError
    evidence = call.get('evidence')
    if not isinstance(evidence, str) or not evidence.strip() or evidence not in payload['本次输入']:
        return ask('uncertain')
    return result


def contradicts_filter(text, actions, hints):
    """只拦截与原文直接矛盾的硬要求。最后一次提及优先，未提及的内容不在此推断。"""
    required = []
    for patch in actions:
        required.extend(patch.get('colors') or [])
        if patch.get('numpad') is True:
            required.extend(('数字区', '数字键'))
        if patch.get('quiet') is True:
            required.append('静音轴')
        if patch.get('wireless') == 'must':
            if '无限' in text and '无线' not in text and '无限' not in hints:
                return True
            required.append('无线')
    for term in required:
        before, match, after = text.rpartition(term)
        if match and (before.endswith(('不要', '不要带', '不带', '取消', '不需要'))
                      or after.startswith(('不要', '不用', '不强求', '不是必须'))):
            return True
    return False


def authorize(result, payload, evidence):
    """仅否决与原话或当前快照明确冲突的写入。语义判断由模型完成。"""
    command = result.get('command')
    if 'question' in result or (not result.get('actions') and command not in (*TARGETS, *CONTROLS)):
        return result
    text = compact(payload['本次输入']).rstrip('。!?')
    if any(word in text.replace('主要是', '') for word in ('如果', '假如', '要是', '没说要', '没让')):
        return ask('uncertain')
    if command != 'lookup' and any(word in text for word in ('解释', '讲讲', '想了解', '想知道')):
        return ask('uncertain')
    if result.get('actions'):
        # 混合句只审查明确要求改动的部分，允许后半句继续提问。
        mixed = command == 'lookup'
        change = compact(evidence).rstrip('。!?') if mixed and evidence else text
        if any(word in change for word in ('蓝牙', 'bluetooth', '2.4g')):
            return ask('protocol')
        if mixed and evidence and not any(word in change for word in ('改', '筛', '要', '看', '找', '换', '预算', '以内', '取消')):
            return ask('uncertain')
        if any(word in change for word in ('什么意思', '啥意思', '怎么理解', '是什么', '是啥')):
            return ask('uncertain')
        if change.endswith(('吗', '多少', '来着', '为什么')) or contradicts_filter(
                text, result['actions'], payload.get('语音候选', {})):
            return ask('uncertain')
        return result

    # 先看整句，避免把假设中的子句当作要求。再看最后的明确改口，不能截掉否定词。
    if any(word in text for word in ('怎么', '如何')):
        return ask('action')
    directive = text.replace('能不能', '能').replace('可不可以', '可以')
    last = directive.replace('。', ',').rsplit(',', 1)[-1]
    # 后半句只有代词时，方向与否定仍需从整句复核。只有明确改指另一边才截取末句。
    if (any(word in last for word in ('买', '选', '要', '改成', '换成'))
            and any(cue in last for cues in SIDES.values() for cue in cues)):
        directive = last
    if (any(word in directive for word in ('不', '别', '没', '值吗', '多少钱', '什么意思'))
            or directive.endswith(('吗', '么', '呢', '多少', '为啥'))):
        return ask('action')
    if command in ACTION_TERMS and not any(word in directive for word in ACTION_TERMS[command]):
        return ask('action')
    target = result.get('target')
    page = payload['页面上下文']
    if target and evidence:
        sides = {side for side, cues in SIDES.items() if any(word in directive for word in cues)}
        if target in SIDES and sides != {target}:
            return ask('target')
        if (target == 'selected' and sides) or (target == 'both' and len(sides) == 1):
            return ask('target')
    if target == 'selected' and not page['selected']:
        return ask('target')
    if target == 'both' and page['visible'] != 2:
        return ask('target')
    # visible 只有数量。仅剩一列时不能据此推断左右，交页面按槽位复核。
    if target in SIDES and not page['visible']:
        return ask('target')
    return result

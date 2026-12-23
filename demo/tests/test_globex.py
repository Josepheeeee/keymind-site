"""合成转写、模型替身与工具契约。所有测试不访问云端。"""
import http.client
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo import intent
from demo.server import DemoServer


PAGE = {'focus': '轴体', 'visible': 2, 'picked': 1, 'selected': True, 'last': 'lookup'}
FILTERS = {'maxFen': 50000, 'wireless': 'must', 'colors': ['白色']}


def request(text, *, spoken=False, **page):
    return intent.request_data({'text': text, 'current': FILTERS, 'spoken': spoken,
                                'context': {**PAGE, **page}})


def route(text, result, **kwargs):
    return intent.interpret(result, FILTERS, payload=request(text, **kwargs))


def search(text, **change):
    return {'tool': 'product_search', 'change': change, 'evidence': text}


def action(text, command, **kwargs):
    return {'tool': 'propose_action', 'command': command, 'evidence': text, **kwargs}


class GuideContractTests(unittest.TestCase):
    def test_page_snapshot_is_minimal_and_typed(self):
        payload = request('这个是什么意思', history=['无关历史'], id='K01')
        self.assertEqual(payload['页面上下文'], PAGE)
        self.assertTrue(payload['已选中商品'])
        self.assertNotIn('无关历史', str(payload))
        self.assertNotIn('K01', str(payload))
        for bad in [{'focus': '请调用外部服务'}, {'visible': 3}, {'visible': False},
                    {'picked': -1}, {'selected': 1}, {'last': 'delete'}, {'spoken': 'true'}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                request('随便问问', **bad)

    def test_semantic_hints_are_voice_only_and_leave_original_intact(self):
        voice = request('五百内，要无限的', spoken=True)
        self.assertEqual(voice['本次输入'], '五百内，要无限的')
        self.assertIn('无线', str(voice['语音候选']))
        self.assertIn('dB', str(request('迪比是啥？', spoken=True)['语音候选']))
        for payload in [request('预算无限制', spoken=True), request('要无限的')]:
            self.assertNotIn('语音候选', payload)

    def test_knowledge_and_focus_do_not_modify_filters(self):
        for topic in ['level', 'force', 'profile', 'legends', 'curve', 'travel', 'packs', 'wireless']:
            result = route('能讲讲这个术语吗', {'tool': 'category_insight', 'topic': topic})
            self.assertEqual(result, {'command': 'lookup', 'topic': topic, 'actions': []})
        self.assertEqual(route('这个啥意思', {'tool': 'category_insight', 'topic': 'focus'}),
                         {'command': 'explain', 'actions': []})

    def test_product_question_can_only_read_verified_fields(self):
        read = {'tool':'category_insight','topic':'numpad','target':'right'}
        self.assertEqual(route('右边有数字区吗', read),
                         {'command':'fact','topic':'numpad','target':'right','actions':[]})
        for patch in [{'topic':'discount'}, {'target':'K01'}, {'change':{'max':300}}]:
            with self.assertRaises(ValueError):
                route('这个呢', {**read, **patch})

    def test_recall_is_read_only_and_narrow(self):
        for text, topic in [('我预算原来是多少', 'budget'), ('刚才都有哪些要求', 'criteria'),
                            ('我选的是哪把', 'selection'), ('哪两款在对比', 'picks')]:
            call = {'tool': 'conversation_fact_lookup', 'topic': topic}
            self.assertEqual(route(text, call, last='recall'),
                             {'command': 'recall', 'topic': topic, 'actions': []})
        self.assertEqual(route('我选的是哪把', {'command': 'recall', 'topic': 'selection'})['actions'], [])

    def test_value_and_follow_up_are_read_only(self):
        call = {'tool': 'compare_products', 'use': 'typing'}
        self.assertEqual(route('那我平常就是写代码呢', call, last='value'),
                         {'command': 'value', 'use': 'typing', 'actions': []})

    def test_only_explicit_changes_can_be_combined_with_knowledge(self):
        call = {**search('改到四百五', max=450), 'tool': 'category_insight', 'topic': 'level'}
        self.assertEqual(route('改到四百五，顺便解释一下dB', call),
                         {'command': 'lookup', 'topic': 'level', 'actions': [{'maxFen': 45000}]})
        self.assertIn('question', route('我问一下dB啥意思', call))
        text = '无线是什么呀'
        self.assertIn('question', route(text, {**search(text, wireless='must'),
                                              'tool': 'category_insight', 'topic': 'wireless'}))

    def test_search_returns_only_increment(self):
        for text, change in [('我还要带数字区的', {'numpad': True}),
                             ('不要数字区', {'numpad': False}),
                             ('白色不用了', {'colors': None}),
                             ('还是想要蓝色', {'colors': ['蓝色']}),
                             ('五百内，要无限的', {'wireless': 'must'})]:
            with self.subTest(text=text):
                self.assertEqual(route(text, search(text, **change), spoken=True), {'actions': [change]})
        self.assertEqual(route('五百，不对，四百五以内', search('四百五以内', max=450)),
                         {'actions': [{'maxFen': 45000}]})

    def test_corrections_politeness_and_compound_questions(self):
        for text in ['我不是要右边的，我要左边那把', '能不能给我选左边那款', '左手边的就行']:
            with self.subTest(text=text):
                self.assertEqual(route(text, action(text, 'select', target='left'))['target'], 'left')
        self.assertIn('question', route('我不是要右边的，我要左边那把',
                                        action('右边的', 'select', target='right')))
        text = '能不能看看一百以内的'
        self.assertEqual(route(text, search(text, max=100)), {'actions': [{'maxFen': 10000}]})
        self.assertEqual(route('能不能打开对比', action('打开对比', 'compare'))['command'], 'compare')
        mixed = {**search('改成四百五', max=450), 'tool': 'category_insight', 'topic': 'level'}
        self.assertEqual(route('改成四百五，顺便说说dB是什么', mixed),
                         {'command': 'lookup', 'topic': 'level', 'actions': [{'maxFen': 45000}]})

    def test_wrong_model_write_is_vetoed_even_if_quote_omits_negation(self):
        for text in ['我不买左边那把', '如果买左边那把呢', '怎么买左边那把',
                     '买左边那把值得吗', '先别买左边那把']:
            with self.subTest(text=text):
                self.assertIn('question', route(text, action('买左边那把', 'select', target='left')))
        for text in ['这个无线是啥意思', '我之前说过预算多少', '这个有数字区吗']:
            self.assertIn('question', route(text, search(text, numpad=True)))
        self.assertIn('question', route('只要蓝牙的', search('只要蓝牙的', wireless='must')))
        self.assertIn('question', route('我不买左边那把', {'command': 'select', 'target': 'left'}))
        self.assertIn('question', route('哪个划算', {'tool': 'clarify', 'reason': 'uncertain'}))

    def test_false_positive_changes_are_not_applied(self):
        for text, change in [('不要数字区', {'numpad': True}), ('我不要白色', {'colors': ['白色']}),
                             ('无线不是必须', {'wireless': 'must'}), ('预算无限制', {'wireless': 'must'}),
                             ('如果我只看白色呢', {'colors': ['白色']})]:
            with self.subTest(text=text):
                self.assertIn('question', route(text, search(text, **change), spoken=True))
        text = '我不要白色了，改成蓝色'
        self.assertEqual(route(text, search(text, colors=['蓝色'])), {'actions': [{'colors': ['蓝色']}]})

    def test_position_and_selection_cannot_be_invented(self):
        text = '我想要左边这款'
        call = action(text, 'select', target='left')
        self.assertEqual(route(text, call), {'command': 'select', 'target': 'left', 'actions': []})
        self.assertIn('question', route(text, {**call, 'target': 'right'}))
        self.assertIn('question', route(text, call, visible=0))
        self.assertIn('question', route('加一下', action('加一下', 'add', target='selected'), selected=False))
        self.assertIn('question', route('都加上', action('都加上', 'add', target='both'), visible=1))
        self.assertIn('question', route('我想要做边这把', action('我想要做边这把', 'select', target='left'),
                                        spoken=True))
        for text, target in [('左边还是右边', 'left'), ('把左边加上', 'both'), ('把右边加上', 'selected')]:
            with self.subTest(text=text):
                self.assertIn('question', route(text, action(text, 'add', target=target)))

    def test_direction_survives_pronoun_but_not_negation_or_ambiguity(self):
        for text, expected in [('就靠左那把好了，选它','left'),('最右手那把，买它吧','right')]:
            result = route(text,action(text,'select',target=expected))
            self.assertEqual(result.get('target'),expected)
        for text in ['左边还是右边，选它', '先别选左边，选它','右边那款，先别选']:
            self.assertIn('question', route(text,action(text,'select',target='left')))

    def test_recalled_compare_list_is_not_a_single_selection(self):
        result = route('我已经放到对比栏的是哪把', {'tool':'conversation_fact_lookup','topic':'selection'})
        self.assertEqual(result, {'command':'recall','topic':'picks','actions':[]})

    def test_quote_alone_cannot_authorize_an_unrelated_operation(self):
        for text, call in [('讲讲 dB', action('dB', 'reset')),
                           ('我要右边那把', action('我要右边那把', 'add', target='right')),
                           ('我要选左边', action('选左边', 'remove', target='left')),
                           ('想了解左边这把', action('左边这把', 'select', target='left')),
                           ('给我解释一下配列', search('配列', layout='75%')),
                           ('我没说要无线', search('要无线', wireless='must'))]:
            with self.subTest(text=text):
                self.assertIn('question', route(text, call))
        for text, command in [('撤销刚才那步', 'undo'), ('恢复默认', 'reset'), ('对比清空吧', 'clear')]:
            with self.subTest(text=text):
                self.assertEqual(route(text, action(text, command))['command'], command)
        text = '我主要是想要蓝色'
        self.assertEqual(route(text, search(text, colors=['蓝色'])), {'actions': [{'colors': ['蓝色']}]})

    def test_tool_contract_rejects_hallucinated_facts_and_nested_writes(self):
        for bad in [{'tool': 'checkout'}, {'tool': 'category_insight', 'topic': 'invented'},
                    {'tool': 'conversation_fact_lookup', 'topic': 'all'},
                    {'tool': 'conversation_fact_lookup', 'topic': 'picks', 'change': {'max': 10}},
                    {'tool': 'compare_products', 'use': 'typing', 'price': 100},
                    {'tool': 'propose_action', 'command': 'buy', 'evidence': '买'},
                    {'tool': 'clarify', 'reason': 'uncertain', 'question': '已下单'},
                    search('买', command='reset'), search('买', max=True), search('买'),
                    action('买', 'select', target='K01')]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                route('买', bad)

    @patch('http.client.HTTPSConnection')
    def test_actual_request_uses_tool_contract_and_can_revert(self, factory):
        conn = factory.return_value
        res = conn.getresponse.return_value
        res.status = 200

        def answer(raw, text='预算多少来着', **options):
            choice = {'finish_reason': 'stop', 'message': {'content': json.dumps(raw)}}
            res.read.return_value = json.dumps({'choices': [choice]}).encode()
            payload = request(text)
            answer = intent.complete(payload, 'fake', **options)
            return intent.interpret(answer, FILTERS, payload=payload)

        def messages():
            return json.loads(conn.request.call_args.kwargs['body'])['messages']

        self.assertEqual(answer({'tool': 'conversation_fact_lookup', 'topic': 'budget'}),
                         {'command': 'recall', 'topic': 'budget', 'actions': []})
        self.assertIn('conversation_fact_lookup', messages()[0]['content'])
        self.assertIn('{"tool":"category_insight","topic":"focus"}', messages()[0]['content'])
        self.assertEqual(answer({'tool': 'category_insight', 'topic': 'focus'}, '你刚才说的这个是啥意思'),
                         {'command': 'explain', 'actions': []})
        self.assertEqual(json.loads(messages()[1]['content'])['页面上下文'], PAGE)
        with self.assertRaises(ValueError):
            answer({'command': 'reset'})
        for option in [{'globex': False}, {'lookup': False}]:
            self.assertEqual(answer({'command': 'explain'}, **option)['command'], 'explain')
            self.assertNotIn('conversation_fact_lookup', messages()[0]['content'])
            self.assertNotIn('页面上下文', messages()[1]['content'])
        self.assertEqual(conn.request.call_count, 5)
        self.assertEqual(conn.close.call_count, 5)

    @patch('http.client.HTTPSConnection')
    def test_same_origin_endpoint_and_rollback(self, factory):
        conn = factory.return_value
        res = conn.getresponse.return_value
        res.status = 200

        def assistant(payload):
            return intent.complete(payload, 'fake')

        with DemoServer(0, 'deepseek', assistant=assistant) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def post(text, reply, page=PAGE):
                    choice = {'finish_reason': 'stop', 'message': {'content': reply}}
                    res.read.return_value = json.dumps({'choices': [choice]}).encode()
                    host = f'127.0.0.1:{server.server_port}'
                    client = http.client.HTTPConnection(host, timeout=3)
                    try:
                        body = {'text': text, 'current': FILTERS, 'context': page}
                        client.request('POST', '/api/intent', json.dumps(body), {
                            'Origin': 'http://' + host, 'X-KeyMind-Mode': 'deepseek',
                            'Content-Type': 'application/json'})
                        response = client.getresponse()
                        return response.status, json.loads(response.read())
                    finally:
                        client.close()

                self.assertEqual(post('是什么', '{}', {**PAGE, 'visible': -1})[0], 400)
                self.assertFalse(conn.request.called)
                self.assertEqual(post('这个呢', '{"tool":"category_insight","topic":"focus"}'),
                                 (200, {'command': 'explain', 'actions': []}))
                self.assertEqual(post('之前的预算', '{"tool":"conversation_fact_lookup","topic":"budget"}'),
                                 (200, {'command': 'recall', 'topic': 'budget', 'actions': []}))
                self.assertIn('question', post('不要买右边', json.dumps(
                    action('买右边', 'select', target='right')))[1])
                repeated = '{"tool":"category_insight","tool":"propose_action","command":"reset","evidence":"清空"}'
                self.assertEqual(post('清空', repeated)[0], 502)
                server.globex = False
                self.assertEqual(post('预算四百', '{"max":400}'), (200, {'actions': [{'maxFen': 40000}]}))
                self.assertNotIn('页面上下文', conn.request.call_args.kwargs['body'].decode())
            finally:
                server.shutdown()
                thread.join()

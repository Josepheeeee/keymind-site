"""不联网的条件契约和同源接口测试。"""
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


class IntentTests(unittest.TestCase):
    def test_conversation_and_price_unit(self):
        payload = intent.request_data({'text': '再便宜五十，有线的也行',
                                       'current': {'maxFen': 50000, 'wireless': 'must', 'picks': ['K01']}})
        self.assertEqual(payload['当前条件']['max'], 500)
        self.assertNotIn('picks', payload['当前条件'])
        self.assertEqual(intent.interpret({'max': 450, 'wireless': None}, {})['actions'],
                         [{'maxFen': 45000}, {'wireless': None}])
        self.assertEqual(intent.interpret({'max': 399.99}, {})['actions'], [{'maxFen': 39999}])
        self.assertIn('question', intent.interpret({'max': 300}, {'minFen': 50000}))

    def test_controls_and_color(self):
        for cmd, target in [('select', 'left'), ('add', 'selected'), ('remove', 'both')]:
            value = {'command': cmd, 'target': target}
            self.assertEqual(intent.interpret(value, {}), {**value, 'actions': []})
        self.assertEqual(intent.interpret({'command': 'compare'}, {})['actions'], [])
        colors = {'colors': ['白色', '蓝色']}
        self.assertEqual(intent.interpret(colors, {})['actions'], [colors])
        payload = intent.request_data({'current': colors, 'text': '加', 'hasSelected': True})
        self.assertTrue(payload['已选中商品'])
        self.assertEqual(payload['当前条件']['colors'], colors['colors'])
        for bad in [{'command': 'add'}, {'command': 'select', 'target': 'K01'},
                    {'command': 'remove', 'target': 'right', 'max': 200},
                    {'command': 'compare', 'target': 'left'}, {'command': 'buy'},
                    {'colors': ['银色']}, {'colors': ['白色', '白色']}, {'colors': []}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                intent.interpret(bad, {})

    def test_lookup_and_explicit_filter(self):
        lookup = {'command': 'lookup', 'topic': 'level'}
        self.assertEqual(intent.interpret(lookup, {}), {**lookup, 'actions': []})
        self.assertEqual(intent.interpret({**lookup, 'max': 450}, {})['actions'], [{'maxFen': 45000}])
        for bad in [{**lookup, 'topic': 'arbitrary'}, {**lookup, 'target': 'left'},
                    {**lookup, 'buy': True}, {'command': 'value', 'use': 'buy'}]:
            with self.assertRaises(ValueError):
                intent.interpret(bad, {})

    def test_no_unchecked_actions(self):
        for invalid in [{}, {'choose': 'K01'}, {'max': True}, {'min': -1}, {'max': 10.001},
                        {'wireless': '蓝牙'}, {'quiet': 1}, {'layout': '80%'}, {'numpad': 'false'},
                        {'preferences': ['quiet', 'quiet']}, {'equal': True}, {'preferences': ['db']}]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                intent.interpret(invalid, {})
        self.assertEqual(intent.interpret({'question': '能改成只要求无线吗？', 'max': 50}, {}),
                         {'question': '能改成只要求无线吗？'})

    @patch('http.client.HTTPSConnection')
    def test_response_contract(self, factory):
        conn = factory.return_value
        res = conn.getresponse.return_value
        res.status = 200
        choice = {'finish_reason': 'stop', 'message': {'content': '{"numpad":false}'}}
        res.read.return_value = json.dumps({'choices': [choice]}).encode()
        self.assertEqual(intent.complete({'本次输入': '右边数字区不要了'}, 'fake'), {'numpad': False})
        self.assertEqual(factory.call_args.args[0], 'api.deepseek.com')
        self.assertEqual(conn.request.call_args.args, ('POST', '/chat/completions'))
        self.assertEqual(json.loads(conn.request.call_args.kwargs['body'])['model'], 'deepseek-flash')
        res.status = 429
        with self.assertRaises(RuntimeError):
            intent.complete({}, 'fake')
        self.assertEqual(conn.request.call_count, 2)
        self.assertEqual(conn.close.call_count, 2)

    def test_endpoint(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return {'max': 500, 'quiet': True}
        with DemoServer(0, 'deepseek', assistant=fake) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                host = f'127.0.0.1:{server.server_port}'
                headers = {'Origin': 'http://' + host, 'X-KeyMind-Mode': 'deepseek',
                           'Content-Type': 'application/json'}
                def post(text, **overrides):
                    conn = http.client.HTTPConnection(host, timeout=3)
                    try:
                        conn.request('POST', '/api/intent', json.dumps({'text': text, 'current': {}}),
                                     {**headers, **overrides})
                        res = conn.getresponse()
                        return res.status, json.loads(res.read())
                    finally:
                        conn.close()
                self.assertEqual(post('500', Origin='http://example.invalid')[0], 403)
                self.assertEqual(post(' ')[0], 400)
                self.assertEqual(post('a' * 801)[0], 400)
                self.assertFalse(calls)
                self.assertEqual(post('预算五百，只要静音轴'), (200, {'actions': [{'maxFen': 50000}, {'quiet': True}]}))
                server.assistant = lambda _: {'choose': 'K01'}
                self.assertEqual(post('预算五百')[0], 502)
                server.assistant = None
                self.assertEqual(post('预算五百')[0], 404)
            finally:
                server.shutdown()
                thread.join()

"""离线测试。传 --asr-fixtures 时额外回放受控的 14M 模型和合成 WAV。"""
import hashlib
import http.client
import io
import json
import sys
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.asr import BLOCK, MAX_BYTES, RATE, Utterance, Zipformer, deepseek_transcribe
from demo.server import DemoServer
from demo.start_local import MODEL, cache_base

FIXTURES = None
SILENCE = bytes(BLOCK)
TONE = b'\x00\x04' * (BLOCK // 2)


class AudioTests(unittest.TestCase):
    def test_wireless_hint_needs_acoustic_support(self):
        from demo.asr import contextual_token
        tokens = (21, 22)  # 线、限
        for suffix in tokens:
            self.assertEqual(contextual_token('五百元必须无', 0, suffix, 0.1, tokens), 21)
            self.assertEqual(contextual_token('必须无', suffix, suffix, 0, tokens), 21)
        for prefix, best, alternative, gap in [
                ('预算无', 0, 21, 0.2), ('必须无', 0, 21, 1.5),
                ('必须无', 0, 23, 0.1), ('必须无', 23, 21, 0.1)]:
            self.assertEqual(contextual_token(prefix, best, alternative, gap, tokens), best)

    def test_pause_and_tail(self):
        clips = []
        voice = Utterance(remote=lambda pcm: clips.append(pcm) or '语音', pause_blocks=4)
        for block in [SILENCE] * 8 + [TONE] * 3 + [SILENCE] * 3:
            self.assertEqual(voice.accept(block), [])
        self.assertEqual(voice.accept(SILENCE), [{'id': 0, 'text': '语音', 'final': True, 'audioBytes': 9 * BLOCK}])
        self.assertEqual(len(clips[0]), 9 * BLOCK)
        voice.accept(TONE)
        self.assertEqual(voice.accept(TONE[:400], True)[0]['id'], 1)
        self.assertEqual(len(clips[1]), BLOCK + 400)

    def test_pause_in_middle_of_command(self):
        clips = []
        voice = Utterance(remote=lambda pcm: clips.append(pcm) or '我想买左边那把')
        for block in [TONE]*2 + [SILENCE]*5 + [TONE]*3 + [SILENCE]*6:
            self.assertEqual(voice.accept(block), [])
        self.assertEqual(voice.accept(SILENCE)[0]['text'], '我想买左边那把')
        self.assertEqual(len(clips), 1)

    def test_silence_and_invalid_size(self):
        voice = Utterance(remote=lambda _: self.fail('静音不应发送'))
        self.assertEqual(voice.accept(SILENCE, True), [])
        for invalid in (bytes(1), bytes(BLOCK + 2)):
            with self.assertRaises(ValueError):
                voice.accept(invalid)
        voice.size = MAX_BYTES
        with self.assertRaises(ValueError):
            voice.accept(TONE)
        with self.assertRaises(RuntimeError):
            Utterance(remote=lambda _: '').accept(TONE, final=True)

    @patch('http.client.HTTPSConnection')
    def test_wav_and_no_paid_retry(self, https):
        client = https.return_value
        res = client.getresponse.return_value
        res.status = 200
        res.read.return_value = json.dumps({'text': '安静便宜都要'}).encode()
        self.assertEqual(deepseek_transcribe(TONE, 'fake'), '安静便宜都要')
        body = client.request.call_args.kwargs['body']
        self.assertIn(b'name="file"', body)
        with wave.open(io.BytesIO(body[body.index(b'RIFF'):])) as audio:
            self.assertEqual(audio.getparams()[:3], (1, 2, RATE))
            self.assertEqual(audio.readframes(BLOCK), TONE)
        res.status = 503
        with self.assertRaises(RuntimeError):
            deepseek_transcribe(TONE, 'fake')
        self.assertEqual(client.request.call_count, 2)
        self.assertEqual(client.close.call_count, 2)


class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = DemoServer(0, 'deepseek', lambda: Utterance(remote=lambda _: '五百元'))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.host = f'127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def request(self, method, path, body=b'', **headers):
        conn = http.client.HTTPConnection(self.host, timeout=5)
        try:
            conn.request(method, path, body, headers)
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()

    def post(self, action, key='', seq=0, data=b'', expected=200, **overrides):
        headers = {'Origin': f'http://{self.host}', 'X-KeyMind-Mode': self.server.mode,
                   'X-KeyMind-Session': key, 'X-KeyMind-Sequence': str(seq),
                   'Content-Type': 'application/octet-stream', **overrides}
        status, body = self.request('POST', '/api/speech/' + action, data, **headers)
        self.assertEqual(status, expected)
        return json.loads(body)

    def test_allowlist(self):
        for path in ('/speech.js', '/api/speech/info'):
            self.assertEqual(self.request('GET', path)[0], 200)
        for path in ('/.git/config', '/server.py', '/tests/', '/../README.md', '/%2e%2e/index.html'):
            self.assertEqual(self.request('GET', path)[0], 404)
        self.post('open', expected=403, Origin='https://example.invalid')
        self.post('open', expected=403, Host='example.invalid')
        self.post('open', expected=403, **{'X-KeyMind-Mode': 'local'})

    def test_finish_duplicate_cancel(self):
        token = self.post('open')['session']
        self.post('audio', token, 0, TONE)
        self.post('audio', token, 0, TONE, expected=409)
        self.post('audio', token, 1, bytes(11), expected=400)
        end = self.post('finish', token, 1)
        self.assertEqual(end['results'], [{'id': 0, 'text': '五百元', 'final': True, 'audioBytes': BLOCK}])
        self.post('finish', token, 1, expected=410)
        token = self.post('open')['session']
        self.post('cancel', token)
        self.post('audio', token, 0, TONE, expected=410)

    def test_isolation_and_expiry(self):
        a, b = self.post('open')['session'], self.post('open')['session']
        self.assertNotEqual(a, b)
        self.post('audio', a, 0, TONE)
        self.assertEqual(self.post('finish', b)['results'], [])
        with self.server.lock:
            self.server.recordings[a].updated -= 60
        self.server.service_actions()
        self.post('finish', a, 1, expected=410)

    def test_synthetic_zipformer(self):
        if not FIXTURES:
            self.skipTest('需显式指定 --asr-fixtures 合成样本目录')
        directory = FIXTURES / MODEL
        model = Zipformer(directory if directory.is_dir() else cache_base() / MODEL)
        self.server.mode = 'local'
        self.server.factory = lambda: Utterance(model=model)
        try:
            data = (FIXTURES / 'Huihui0.wav').read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(),
                             '0a09c154cc64000c1c5d6fe37e36c415bc7dee400a0a98475a908a18b6ed1eb2')
            with wave.open(io.BytesIO(data)) as wav:
                pcm = wav.readframes(wav.getnframes())
            token = self.post('open')['session']
            events = []
            seq = 0
            while len(pcm) >= BLOCK:
                events += self.post('audio', token, seq, pcm[:BLOCK])['results']
                pcm = pcm[BLOCK:]
                seq += 1
            self.assertTrue(any('五百元' in e['text'] and not e['final'] for e in events))
            events += self.post('finish', token, seq, pcm)['results']
            self.assertTrue(events[-1]['final'])
            transcript = ''.join(e['text'] for e in events if e['final'])
            for term in ('五百元以内', '四百五十元以内', '取消无线要求'):
                self.assertIn(term, transcript)
        finally:
            self.server.mode = 'deepseek'
            self.server.factory = lambda: Utterance(remote=lambda _: '五百元')


if __name__ == '__main__':
    if '--asr-fixtures' in sys.argv:
        pos = sys.argv.index('--asr-fixtures')
        FIXTURES = Path(sys.argv.pop(pos + 1))
        sys.argv.pop(pos)
    unittest.main()

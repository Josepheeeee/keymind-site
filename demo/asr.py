"""单轮语音识别。音频只放在内存里，绝不自动切换接收方。"""
import http.client
import io
import json
import math
import secrets
import struct
import wave
from pathlib import Path

RATE = 16000
BLOCK = RATE // 10 * 2  # 100 ms，单声道小端 PCM16
MAX_BYTES = 90 * RATE * 2


def deepseek_transcribe(pcm, key):
    """每份完整 WAV 只请求一次。错误交给页面处理，避免重复收费。"""
    audio = io.BytesIO()
    with wave.open(audio, 'wb') as out:
        out.setparams((1, 2, RATE, 0, 'NONE', ''))
        out.writeframes(pcm)
    boundary = secrets.token_hex(16)
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="speech.wav"\r\n'
            'Content-Type: audio/wav\r\n\r\n').encode() + audio.getvalue() + f'\r\n--{boundary}--\r\n'.encode()
    conn = http.client.HTTPSConnection('api.deepseek.com', timeout=15)
    try:
        conn.request('POST', '/v1/tools/asr', body=body, headers={
            'Authorization': 'Bearer ' + key,
            'Content-Type': 'multipart/form-data; boundary=' + boundary,
        })
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError('语音服务请求失败')
        result = json.loads(response.read(65536))
        if not isinstance(result.get('text'), str):
            raise ValueError('语音服务响应不完整')
        return result['text'].strip()
    finally:
        conn.close()


def contextual_token(prefix, best, nonblank, gap, wireless):
    """局部热词实验。只有声学候选支持“线/限”时才消歧，不从半句补全条件。"""
    if prefix.endswith('必须无') and nonblank in wireless:
        if best in wireless or (best == 0 and gap < 1.5):
            return wireless[0]
    return best


class Zipformer:
    """共享只读 ONNX 模型。每个录音有独立的特征、解码器与编码器状态。"""
    def __init__(self, directory):
        import numpy as np
        import onnxruntime as ort

        self.np = np
        root = Path(directory)
        self.words = {int(k): t for t, k in (line.rsplit(maxsplit=1)
                      for line in (root / 'tokens.txt').read_text(encoding='utf8').splitlines())}
        indices = {word: i for i, word in self.words.items()}
        self.wireless = (indices['线'], indices['限'])
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = opts.intra_op_num_threads = 1
        self.encoder, self.decoder, self.joiner = [
            ort.InferenceSession(str(root / f'{part}-epoch-99-avg-1.int8.onnx'),
                                 opts, providers=['CPUExecutionProvider'])
            for part in ('encoder', 'decoder', 'joiner')
        ]
        meta = self.encoder.get_modelmeta().custom_metadata_map
        self.window = int(meta['T'])
        self.shift = int(meta['decode_chunk_len'])
        # 与 docs/technical/examples/asr/ort-bench.py 使用相同的 80 维对数梅尔特征。
        self.povey = (np.hanning(400) ** 0.85).astype(np.float32)

        def mel(freq):
            return 1127 * np.log1p(freq / 700)

        bins = np.linspace(mel(20), mel(7600), 82)
        freq = mel(np.fft.rfftfreq(512, 1 / RATE))[:, None]
        self.bank = np.maximum(0., np.minimum(freq - bins[:-2], bins[2:] - freq)
                               / (bins[1] - bins[0])).astype(np.float32)

    def features(self, samples):
        np = self.np
        frames = np.lib.stride_tricks.sliding_window_view(samples, 400)[::160].copy()
        frames -= frames.mean(axis=1, keepdims=True)
        frames[:, 1:] -= 0.97 * frames[:, :-1]
        frames[:, 0] *= 0.03
        power = abs(np.fft.rfft(frames * self.povey, n=512, axis=1)) ** 2
        return np.log(np.maximum(np.finfo(np.float32).eps, power @ self.bank)).astype(np.float32)


class OnlineDecoder:
    def __init__(self, model):
        self.model = model
        np = model.np
        self.cache = {
            i.name: np.zeros([d if isinstance(d, int) else 1 for d in i.shape],
                             np.int64 if i.type == 'tensor(int64)' else np.float32)
            for i in model.encoder.get_inputs()[1:]
        }
        self.frames = np.empty((0, 80), dtype=np.float32)
        self.samples = None
        self.history = [-1, 0]
        self.pred = self._predict()
        self.text = ''

    def _predict(self):
        np = self.model.np
        return self.model.decoder.run(None, {'y': np.array([self.history], dtype=np.int64)})[0]

    def accept(self, pcm, final=False):
        m = self.model
        np = m.np
        x = np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768
        if final:
            x = np.pad(x, (0, RATE))
        self.samples = (np.pad(x, (120, 0), mode='symmetric') if self.samples is None
                        else np.concatenate((self.samples, x)))
        if len(self.samples) >= 400:
            new = m.features(self.samples)
            self.samples = self.samples[len(new) * 160:].copy()
            self.frames = np.concatenate((self.frames, new))
        while len(self.frames) >= m.window:
            encoded, *states = m.encoder.run(None, {'x': self.frames[:m.window][None, :, :], **self.cache})
            self.cache = dict(zip(self.cache, states, strict=True))
            self.frames = self.frames[m.shift:]
            for vec in encoded[0]:
                scores = m.joiner.run(None, {'encoder_out': vec[None, :], 'decoder_out': self.pred})[0]
                k = int(np.argmax(scores))
                if self.text.endswith('必须无'):
                    row = scores.ravel()
                    alt = k or (int(row[1:].argmax()) + 1)
                    k = contextual_token(self.text, k, alt, row[k] - row[alt], m.wireless)
                if k not in (0, 2):
                    self.history = [self.history[-1], k]
                    self.pred = self._predict()
                    self.text += m.words[k]
        return self.text


class Utterance:
    """本地模式实时递推。外部路径按停顿发送独立短句，不上传纯静音。"""
    def __init__(self, model=None, remote=None, pause_blocks=7, max_seconds=15):
        if (model is None) == (remote is None):
            raise ValueError('须选择唯一识别路径')
        self.model = model
        self.local = None
        self.remote = remote
        self.pause_blocks = pause_blocks
        self.max_audio_bytes = max_seconds * RATE * 2
        self.previous = ''
        self.audio = bytearray()
        self.trailing = self.voiced = self.segment = 0
        self.size = 0

    def accept(self, pcm, final=False):
        self.size += len(pcm)
        if len(pcm) % 2 or len(pcm) > BLOCK or self.size > MAX_BYTES:
            raise ValueError('音频片段大小错误')
        # 仅按能量估计停顿。局部断句帮助用户在一轮里交替说话、点按和撤销。
        if pcm:
            rms = math.sqrt(sum(n * n for (n,) in struct.iter_unpack('<h', pcm)) / (len(pcm) / 2))
            if rms >= 160:
                self.voiced += len(pcm)
                self.trailing = 0
            elif self.voiced:
                self.trailing += len(pcm)
        if self.model is not None:
            if self.local is None:
                if not pcm:
                    return []
                self.local = OnlineDecoder(self.model)
            end = final or self.trailing >= 7 * BLOCK
            text = self.local.accept(pcm, end)
            changed = text != self.previous
            self.previous = text
            segment = self.segment
            if end:
                self.local = None
                self.previous = ''
                self.voiced = self.trailing = 0
                self.segment += bool(text)
            if not text or not (changed or end):
                return []
            return [{'id': segment, 'text': text, 'final': end}]

        self.audio.extend(pcm)
        if not self.voiced:
            del self.audio[:-2 * BLOCK]  # 保留起音前的 200 ms
        # 短暂停顿结束一份 WAV，不等于正式提交这一轮。
        if not final and self.trailing < self.pause_blocks * BLOCK and len(self.audio) < self.max_audio_bytes:
            return []
        audio, voiced = self.audio, self.voiced
        self.audio = bytearray()
        self.trailing = self.voiced = 0
        if voiced < BLOCK:
            return []
        text = self.remote(bytes(audio))
        if not text:
            raise RuntimeError('语音片段未能确认，请核对已识别文字')
        self.segment += 1
        return [{'id': self.segment - 1, 'text': text, 'final': True, 'audioBytes': len(audio)}]

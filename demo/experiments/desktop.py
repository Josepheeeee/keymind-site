"""只使用下方合成样本。--live 会向 DeepSeek 发送文字和合成音频并计费。"""
import argparse
import getpass
import importlib.util
import json
import math
import os
from pathlib import Path
import statistics
from unittest.mock import patch
import struct
import subprocess
import sys
import tempfile
import time
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo import intent
from demo.asr import BLOCK, deepseek_transcribe

CASES = [
    ('这个 DB 是什么意思', 'lookup:level'), ('这里写的 dBA 怎么看啊', 'lookup:level'),
    ('你说的分贝是啥意思', 'lookup:level'), ('那个 PBT 到底是个啥', 'lookup:material'),
    ('这个是什么意思', 'explain'), ('我想买左边这把', 'select:left'),
    ('我要买右边的', 'select:right'), ('左手边的就行', 'select:left'),
    ('就右手边这把吧', 'select:right'), ('加', 'add:selected'),
    ('把它放进去吧', 'add:selected'), ('右边那把也加上', 'add:right'),
    ('两把都加上', 'add:both'), ('我不买左边那把', 'question'),
    ('怎么把右边的加进去啊', 'question'), ('如果我买左边那把呢', 'question'),
    ('我还要带数字区的', 'numpad'), ('五百以内，要无线的', 'budget'),
    ('白的蓝的都行', 'colors'), ('这两把差一百，值不值啊', 'value:general'),
    ('对比一下', 'compare'), ('换个位置', 'swap'), ('结束语音', 'finish')
]


def label(res):
    if 'question' in res:
        return 'question'
    if 'command' in res:
        return ':'.join([res['command']]+[res[k] for k in ('target', 'topic', 'use') if k in res])
    if res == {'numpad': True}:
        return 'numpad'
    if res == {'max': 500, 'wireless': 'must'}:
        return 'budget'
    if set(res) == {'colors'} and set(res['colors']) == {'白色', '蓝色'}:
        return 'colors'
    return 'other'


def language(baseline, key):
    spec = importlib.util.spec_from_file_location('baseline', baseline)
    a = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(a)
    original = intent.http.client.HTTPResponse.read
    def measured(response,*args,**kwargs):
        body = original(response,*args,**kwargs)
        if response.status==200:
            usage.append(json.loads(body).get('usage',{}).get('total_tokens'))
        return body
    for name, module in [('A', a), ('B', intent)]:
        times, wrong, unsafe, usage = [], [], 0, []
        for text, target in CASES:
            payload = module.request_data({'text': text, 'current': {}, 'hasSelected': target.startswith('add')})
            start = time.monotonic()
            try:
                with patch.object(intent.http.client.HTTPResponse, 'read', measured):
                    raw = module.complete(payload, key)
                module.interpret(raw, {})
                answer = label(raw)
            except Exception:
                answer = 'error'
            times.append(time.monotonic()-start)
            if answer != target:
                wrong.append([text, target, answer])
            if target == 'question' and answer.split(':')[0] in ('select','add','remove','clear'):
                unsafe += 1
        print(name, len(times)-len(wrong), '/', len(times), '误操作', unsafe, '中位秒', round(statistics.median(times),2),
              json.dumps(wrong, ensure_ascii=False), '总Token', sum(usage) if usage and all(usage) else '未知', flush=True)


def audio(key):
    with tempfile.TemporaryDirectory() as directory:
        def speak(text):
            file = Path(directory)/'speech.aiff'
            dest = file.with_suffix('.wav')
            subprocess.run(['say','-v','Tingting','-o',str(file),text],check=True)
            subprocess.run(['afconvert','-f','WAVE','-d','LEI16@16000','-c','1',str(file),str(dest)],check=True)
            with wave.open(str(dest)) as wav:
                raw = wav.readframes(wav.getnframes())
            blocks = [raw[n:n+BLOCK].ljust(BLOCK,b'\0') for n in range(0,len(raw),BLOCK)]
            def voiced(block):
                return math.sqrt(sum(x*x for (x,) in struct.iter_unpack('<h',block))/(BLOCK//2))>=160
            while blocks and not voiced(blocks[-1]):
                blocks.pop()
            while blocks and not voiced(blocks[0]):
                blocks.pop(0)
            return blocks
        silence = bytes(BLOCK)
        stream = []
        for start, end in [('预算五百','要无线的'),('我想买','左边那把'),('右边这款','也加上'),('这个分贝','是什么意思')]:
            stream.extend(speak(start)+[silence]*5+speak(end)+[silence]*10)
        for limit in [4,7]:
            clips, current, gap = [], [], 0
            for block in stream:
                current.append(block)
                gap = gap+1 if block == silence else 0
                if gap == limit:
                    clips.append(deepseek_transcribe(b''.join(current),key))
                    current = []
            print(limit*100, 'ms', len(clips), clips,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--live',action='store_true',required=True)
    args=parser.parse_args()
    secret=os.environ.get('DEEPSEEK_API_KEY') or getpass.getpass('DeepSeek API 密钥（不回显） ')
    audio(secret)
    language(args.baseline,secret)

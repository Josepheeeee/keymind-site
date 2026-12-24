"""E04 补充。默认离线合成，显式 --live-port 8766 会请求付费 DeepSeek。"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import tempfile
import urllib.request
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.tests import check_condition_live as replay
from demo.experiments.phrase_replay import synth
from playwright.sync_api import sync_playwright

# 第一段相同。A、B、C 只改两段之间的静音。D、E 复用 B 的插话间隔。
FIRST = '帮我找五百元以内的无线键盘'
CHANGE = '不对预算改成四百五十元以内'
CASES = [
    ('A', 5000, CHANGE, 241, 2),
    ('B', 1150, CHANGE, 241, 2),
    ('C', 350, CHANGE, 241, 1),
    ('D', 1150, '我没说要选左边那款', 310, 2),
    ('E', 1150, '取消无线要求预算不变', 620, 2),
]


def clip(folder, text):
    raw = synth(folder, text)
    blocks = [raw[i:i + 320] for i in range(0, len(raw), 320)]
    voiced = [i for i, b in enumerate(blocks)
              if sum(n*n for n, in struct.iter_unpack('<h', b)) >= 160**2 * len(b)/2]
    return b''.join(blocks[voiced[0]:voiced[-1]+1])


def prepare(folder):
    first = clip(folder, FIRST)
    bank = {}
    for name, gap, phrase, target, expected in CASES:
        if phrase not in bank:
            bank[phrase] = clip(folder, phrase)
        path = Path(folder) / (name + '.wav')
        pcm = bytes(32000) + first + bytes(32*gap) + bank[phrase] + bytes(32000*5)
        with wave.open(str(path), 'wb') as f:
            f.setparams((1, 2, 16000, 0, 'NONE', ''))
            f.writeframes(pcm)
        print(name, 'ms', len(first)//32, gap, len(bank[phrase])//32,
              'sha256', hashlib.sha256(pcm).hexdigest()[:12], flush=True)
        yield name, path, len(pcm)//32, target, expected


def matches(row, target):
    c = row['criteria']
    return (row['count'] == target and f'共 {target} 款' in row['list']
            and c['maxFen'] == (45000 if target == 241 else 50000)
            and c['wireless'] == (None if target == 620 else 'must')
            and not any(c.get(k) for k in ('minFen','colors','numpad','quiet','layout','preferences'))
            and not row['selected'] and not row['picks'] and bool(row['ids']))


def score(name, data, target, expected):
    groups = []
    for t in data['times']:
        if not groups or t - groups[-1][1] > 260:
            groups.append([t-10, t])
        else:
            groups[-1][1] = t
    rows = [r for r in data['screen'] if 'paint' in r]
    finals = [r for r in data['api'] if r.get('text')]
    intents = [r for r in data['api'] if r['path'] == '/api/intent']
    errors = [r['status'] for r in data['api'] if r['status'] != 200] + data['errors']
    finished = [r for r in rows if r['committed'] == expected]
    before = [r for r in rows if r['committed'] == 1 and matches(r,310)]
    aligned = len(finals) == len(data['history']) == expected and len(groups)==2
    valid = aligned and not errors and (expected==1 or before)
    valid = valid and not any(r['selected'] or r['picks'] for r in rows)
    result = next((r for r in finished if matches(r,target) and r['answer']
                   and finals and finals[-1]['text'] in r['text']),None)
    valid = bool(valid and result and matches(rows[-1],target)
                 and result['dom'] >= finals[-1]['end']
                 and data['history'][-1]['text']==finals[-1]['text'])
    out = dict(name=name, target=target, groups=len(groups), asr=len(finals),
               intent=len(intents), submitted=len(data['history']), errors=errors,
               audio=sum(r['ms'] for r in finals), correct=valid,
               observed=[(r['count'],r['criteria']['maxFen'],r['criteria']['wireless'],
                          r['stage'],r['answer']) for r in finished[:2]])
    if len(groups)==2:
        start,end = groups[1]
        delta = lambda t: round(t-end)
        out['gap'] = round(start-groups[0][1])
        out['priorAfterStart'] = round(before[0]['paint']-start) if before else None
        if finals:
            out.update(request=delta(finals[-1]['start']),transcript=delta(finals[-1]['end']))
        if valid:
            out.update(dom=delta(result['dom']),draw=delta(result['paint']),
                       fromStart=round(result['paint']-start))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port',type=int,choices=[8766])
    port = parser.parse_args().live_port
    with tempfile.TemporaryDirectory() as tmp:
        tracks = list(prepare(tmp))
        if not port:
            return
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/speech/info',timeout=3) as response:
            info = json.load(response)
        if info.get('mode')!='deepseek' or info.get('assistant')!='deepseek-flash':
            raise SystemExit('服务模式不符，未发送')
        results = []
        with sync_playwright() as pw:
            for name,path,duration,target,expected in tracks:
                if sum(r['asr'] for r in results) + expected > 14:
                    break
                data = replay.measure(pw,port,path,duration,None,False)
                row = score(name,data,target,expected)
                print(json.dumps(row,ensure_ascii=False),flush=True)
                results.append(row)
                if row['asr'] > expected or 429 in row['errors']:
                    break
        times = sorted(r['draw'] for r in results if r['correct'])
        for q in (.50,.95):
            rank = math.ceil(len(CASES)*q)
            print(q,times[rank-1] if len(times)>=rank else '未达')


if __name__ == '__main__':
    main()

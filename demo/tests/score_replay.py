"""用固定音色集离线复核识别结果。单独记录过程、终态和失败，不对真实用户准确率外推。"""
import hashlib
import json
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from demo.asr import Utterance, Zipformer
from demo.start_local import MODEL, cache_base

HASHES = {
    'Huihui0': '0a09c154cc64000c1c5d6fe37e36c415bc7dee400a0a98475a908a18b6ed1eb2',
    'Huihui1': '935616eada1680a6bdfcc5796e0dae0c47093ddc4345be9adfa0e79c5335bbe9',
    'Kangkang0': 'c142524d0359f5eab95e29014ef1e45ef2085a33b23794b3e5208b831ba2076b',
    'Kangkang1': '7d8f381cab6b65da13f4de2aaac2ee4e1958a04b03da4bafb60acacdd7cda9db',
}

SENTENCES = {
    'Huihui0': '78fdb3eb59e52b5c5814ae3c7ff18156cb667c53dfa3437ad9e44c1ecd3a398c',
    'Huihui1': '21403a62ba120a0771d7a02c2be1819fc38cef900c15ea0b2fe843abab789377',
    'Kangkang0': '8641f7b0ac5ad1560430f9d3583f182009177b1bc90a01fc413b506fc3feb45e',
    'Kangkang1': '115da7a07003458750c43393f831b3296add726ff9b131be2491be6378909d81',
}

REPLAY = """
const Session=require('./demo/session');
const catalog=require('./demo/directory');
const s=new Session(catalog), r=s.begin(), trace=[];
const known=[ [Infinity,false], [500,false], [500,true], [450,true], [450,false] ];
const ids=rows=>rows.map(p=>p.id).sort().join(',');
const oracle=known.map(([budget,wireless])=>
  ids(catalog.filter(p=>p.price<=budget && (!wireless || p.wireless===true))));
for (const item of JSON.parse(require('fs').readFileSync(0,'utf8'))) {
  s.segment(r,item);
  const set=ids(s.matches);
  if(trace.at(-1)!==set) trace.push(set);
}
const committed=s.finish(r);
console.log(JSON.stringify({trace:trace.map(set=>set ? set.split(',').length : 0),
  exact:JSON.stringify(trace)===JSON.stringify(oracle), final:trace.at(-1)===oracle.at(-1),
  committed, criteria:s.current}));
"""


def evaluate(folder):
    model = Zipformer(cache_base() / MODEL)
    correct_paths = correct_ends = 0
    first = hashlib.sha256((folder / 'Huihui0.wav').read_bytes()).hexdigest()
    hashes = SENTENCES if first == SENTENCES['Huihui0'] else HASHES
    print('句号组' if hashes is SENTENCES else '逗号组')
    duration = 0
    for name, expected in hashes.items():
        path = folder / (name + '.wav')
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(name + ' 样本与固定版本不符，不能混用两批分数。')
        speech = Utterance(model=model)
        events = []
        with wave.open(str(path)) as audio:
            duration += audio.getnframes() / audio.getframerate()
            while pcm := audio.readframes(1600):
                events.extend(speech.accept(pcm))
        events.extend(speech.accept(b'', final=True))
        result = json.loads(subprocess.check_output(
            ['node', '-e', REPLAY], input=json.dumps(events).encode(), cwd=ROOT))
        trace = result['trace']
        state = result['criteria']
        end = result['committed'] and result['final'] and state['maxFen'] == 45000 and (
            state['minFen'] is None and state['wireless'] is None and state['numpad'] is None
            and not state['preferences'])
        correct_ends += int(end)
        correct_paths += int(end and result['exact'])
        print(name, ''.join(e['text'] for e in events if e['final']), ' → '.join(map(str, trace)))
    print(f'时长 {duration:.3f} 秒，候选序列完全匹配 {correct_paths}/{len(hashes)}，'
          f'最终条件和候选正确 {correct_ends}/{len(hashes)}')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('用法  python -B demo/tests/score_replay.py <固定合成语音目录>')
    evaluate(Path(sys.argv[1]))

"""E01 和 E02 合成音轨。默认只预演切段，显式 --live-port 才会调用已启动的付费 DeepSeek 服务。"""
import argparse
import hashlib
import http.client
import json
import math
from pathlib import Path
import random
import struct
import sys
import tempfile
import time
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.asr import BLOCK, Utterance
from demo.experiments.phrase_replay import synth

ZERO = bytes(BLOCK)
LEFT = '我想要一把纯有线的白色键盘'
RIGHT = '配列选七五还要静音轴'
KEYS = ('有线','白色','七五','静音轴')
# 编号、前半句、插入停顿（100ms）、后半句、按顺序核对的关键字。
CASES = (
    ('A', LEFT, 0, RIGHT, KEYS),
    ('B', LEFT, 4, RIGHT, KEYS),
    ('C', LEFT, 9, RIGHT, KEYS),
    ('D', '麻烦帮我把左边的加入对比', 4, '等等先别加了', ('左边','加入','别加')),
    ('E', '预算五百', 1, '不对改成四百五十元', ('五百','不对','四百五十')),
    ('F', '别', 0, '', ('别',)),
    ('G', '加', 0, '', ('加',)),
    ('H', '对是静音轴', 0, '', ('对是','静音轴')),
    ('I', '说的是金银轴', 0, '', ('金银轴',)),
    ('J', '必须无线的', 0, '', ('无线',)),
    ('K', '预算无限', 0, '', ('无限',)),
    ('L', LEFT, 0, RIGHT, KEYS),
)
LIMIT, OVERLAP = 30, 3


def make_tracks(folder):
    bank = {'':[]}
    for name,left,gap,right,keys in CASES:
        for part in (left,right):
            if part in bank:
                continue
            raw = synth(folder,part)
            blocks = [raw[i:i+BLOCK].ljust(BLOCK,b'\x00') for i in range(0,len(raw),BLOCK)]
            loud = [i for i,b in enumerate(blocks)
                    if sum(x*x for x, in struct.iter_unpack('<h',b)) >= (BLOCK//2)*160**2]
            bank[part] = blocks[loud[0]:loud[-1]+1]
        frames = bank[left]+[ZERO]*gap+bank[right]
        if name=='L':
            rng = random.Random(704)
            samples = [x for x, in struct.iter_unpack('<h',b''.join(frames))]
            sigma = math.sqrt(sum(x*x for x in samples)/len(samples))*10**(-12/20)
            noisy = [max(-32768,min(32767,round(x+rng.gauss(0,sigma)))) for x in samples]
            raw = struct.pack('<%dh'%len(noisy),*noisy)
            frames = [raw[i:i+BLOCK] for i in range(0,len(raw),BLOCK)]
        yield name,frames,left+right,keys


def slices(frames):
    # 本机同一份切段代码，只预演真正送云端的 PCM，不调用识别器。
    audio = []
    def capture(pcm):
        audio.append(pcm)
        return '模拟'
    recognizer = Utterance(remote=capture, pause_blocks=7, max_seconds=15)
    for frame in frames:
        recognizer.accept(frame)
    recognizer.accept(b'',final=True)
    return audio


def split_windows(frames, overlap):
    windows = []
    while len(frames)>LIMIT:
        windows.append(frames[:LIMIT])
        frames = frames[LIMIT-overlap:]
    windows.append(frames+[ZERO]*7)
    return windows


def variants(frames, overlap_test=False):
    if overlap_test:
        yield 'D2-0', split_windows(frames, 0)
    else:
        # 大于等于 700 ms 的内停顿不能原样送入单一 WAV，不做静音压缩替代。
        if slices(frames)==[b''.join(frames)]:
            yield 'D0',[frames]
        yield 'D1',[frames+[ZERO]*7]
    yield 'D2', split_windows(frames, OVERLAP)


def normalized(text):
    compact = ''.join(c for c in unicodedata.normalize('NFKC',text).lower() if c.isalnum())
    for a,b in [('450','四百五十'),('500','五百'),('75','七五')]:
        compact=compact.replace(a,b)
    return compact


def stitch(previous,new):
    for length in range(min(6,len(previous),len(new)),1,-1):
        if previous[-length:]==new[:length]:
            return previous+new[length:]
    return previous+new


def edits(truth,actual):
    costs=list(range(len(actual)+1))
    for i,a in enumerate(truth,1):
        row=[i]
        for j,b in enumerate(actual,1):
            row.append(min(costs[j]+1,row[-1]+1,costs[j-1]+(a!=b)))
        costs=row
    return costs[-1]


def score(text,keys):
    pos=0
    missing=[]
    for key in keys:
        start=text.find(key,pos)
        if start<0:
            missing.append(key)
        else:
            pos=start+len(key)
    return missing


def summarize(rows):
    """只在完成句上累计字符和耗时。分位数取向上整秩，不插值。"""
    lengths = [ms for _, _, _, parts in rows for ms, _ in parts]
    times = sorted(t for _, _, _, parts in rows for _, t in parts)
    if not times:
        return {'完成': 0}
    errors = sum(e for e, _, _, _ in rows)
    chars = sum(n for _, n, _, _ in rows)
    return {
        '完成': len(rows),
        'CER': f'{errors}/{chars} ({errors / chars:.2%})',
        '关键词全中': sum(not missing for _, _, missing, _ in rows),
        '全句一致': sum(e == 0 for e, _, _, _ in rows),
        '分段': len(times),
        '音频ms': sum(lengths),
        '进位秒': sum(math.ceil(ms / 1000) for ms in lengths),
        '逐段往返P50/P95ms': [times[math.ceil(len(times) * p) - 1] for p in (.50, .95)],
    }


def report(plans, cache):
    rows = {}
    for (name, mode), (refs, truth, keys) in plans.items():
        if any(not cache.get(k) for k in refs):
            print(name, mode, '未完成')
            continue
        output = ''
        parts = []
        for ref in refs:
            window = cache[ref]
            parts.extend((ms, t) for _, ms, t in window)
            output = stitch(output, normalized(''.join(text for text, _, _ in window)))
        errors = edits(truth, output)
        missing = score(output, keys)
        rows[name, mode] = errors, len(truth), missing, parts
        print(name, mode, '字符编辑数', errors, '/', len(truth), '缺词', missing,
              '分段(音频ms,往返ms)', parts)
    modes = sorted({mode for _, mode in plans})
    common = {name for name, _ in plans if all((name, m) in rows for m in modes)}
    for mode in modes:
        done = {n: row for (n, m), row in rows.items() if m == mode}
        print(mode, '计划', sum(m == mode for _, m in plans), '全部', summarize(list(done.values())))
        print(mode, '共同完成', summarize([done[n] for n in common]))


class Service:
    def __init__(self,port):
        self.port=port
        self.session=None
        if self.request('info').get('mode')!='deepseek':
            raise RuntimeError('当前未启用 DeepSeek')

    def request(self,action,pcm=b'',seq=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.port,timeout=20)
        headers={'Origin':f'http://127.0.0.1:{self.port}', 'Content-Type':'application/octet-stream',
                 'X-KeyMind-Mode':'deepseek'}
        if self.session:
            headers['X-KeyMind-Session']=self.session
        if seq is not None:
            headers['X-KeyMind-Sequence']=str(seq)
        try:
            conn.request('GET' if action=='info' else 'POST','/api/speech/'+action,pcm,headers)
            res=conn.getresponse()
            if res.status!=200:
                raise RuntimeError(f'HTTP{res.status}')
            return json.loads(res.read())
        finally:
            conn.close()

    def recognize(self,frames):
        results=[]
        self.session=self.request('open')['session']
        try:
            for index,pcm in enumerate(frames+[b'']):
                action='audio' if pcm else 'finish'
                start=time.perf_counter()
                data=self.request(action,pcm,index)
                elapsed=round((time.perf_counter()-start)*1000)
                if action=='finish':
                    self.session=None
                for item in data['results']:
                    if item['final']:
                        results.append((item['text'],item['audioBytes']//32,elapsed))
            return results
        finally:
            if self.session:
                try:
                    self.request('cancel')
                except (OSError,RuntimeError,http.client.HTTPException,ValueError):
                    pass
                self.session=None


def run(tracks, port, overlap_test=False, reuse=None):
    plans={}
    unique={}
    cache = dict(reuse or {})
    if overlap_test:
        # 仅纳入 E01 已完成且发生三秒强切的样本。失败的 C 不重试。
        tracks = [row for row in tracks if row[0] in 'ABDEL']
    for name,frames,truth,keys in tracks:
        for mode,windows in variants(frames, overlap_test):
            refs=[]
            for window in windows:
                digest=hashlib.sha256(b''.join(window)).digest()
                refs.append(digest)
                if digest not in cache:
                    unique[digest]=window
            plans[name,mode]=(refs,normalized(truth),keys)
    upper=sum(len(window)*100 for window in unique.values())
    billing_bound=sum(math.ceil(len(pcm)/32000) for w in unique.values() for pcm in slices(w))
    print('预演',len(plans),'组合',len(unique),'唯一会话',upper,'ms PCM',billing_bound,'秒逐段向上取整')
    limit = 30 if reuse else 180
    if upper > limit * 1000 or billing_bound > limit:
        raise SystemExit('超出本次实验上限，未发送')
    for name,frames,truth,keys in tracks:
        print(name,len(frames)*100,'ms',hashlib.sha256(b''.join(frames)).hexdigest()[:12],
              [key for n,key in plans if n==name])
    if not port:
        return
    service=Service(port)
    for digest,window in unique.items():
        try:
            output=service.recognize(window)
            if [ms for _,ms,_ in output]!=[len(a)//32 for a in slices(window)]:
                raise RuntimeError('实际切段与预演不同')
            cache[digest]=output
        except (OSError,http.client.HTTPException,RuntimeError,KeyError,ValueError) as exc:
            cache[digest]=None
            print('请求失败',digest.hex()[:12],str(exc) if type(exc)==RuntimeError else type(exc).__name__,flush=True)
            if isinstance(exc,OSError) or str(exc)=='HTTP429':
                break
    report(plans, cache)
    all_parts=[item for k in unique for item in cache.get(k) or []]
    print('新增回包',len(all_parts),'已知音频ms',sum(ms for _,ms,_ in all_parts),
          '逐段进位估计秒',sum(math.ceil(ms/1000) for _,ms,_ in all_parts))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port',type=int)
    parser.add_argument('--overlap-test', action='store_true', help='E02，配对比较无重叠和 300 毫秒重叠')
    args=parser.parse_args()
    if args.live_port is not None and not 1<=args.live_port<=65535:
        parser.error('端口无效')
    with tempfile.TemporaryDirectory() as folder:
        run(list(make_tracks(folder)),args.live_port,args.overlap_test)


if __name__=='__main__':
    main()

"""E01/E02。固定合成样本，不开麦、不访问云端识别，不改产品实现。"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
import tempfile
import wave

import numpy as np
import onnxruntime as ort


class Synth:
    """固定音色和噪声参数，单字读音取随包词典，8 kHz 输出插值到 16 kHz。"""
    def __init__(self, folder):
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = opts.intra_op_num_threads = 1
        self.net = ort.InferenceSession(str(folder/'model.onnx'), opts, providers=['CPUExecutionProvider'])
        self.words = {w: p for w, *p in (r.split() for r in (folder/'lexicon.txt').read_text('utf8').splitlines() if r.strip())}
        self.ids = {t: int(i) for t, i in (r.split() for r in (folder/'tokens.txt').read_text('utf8').splitlines())}

    def say(self, text, sid):
        seq = ['sil'] + [p for c in text for p in self.words[c]][:-1] + ['#3','eos']
        feed = {'tokens': np.array([[self.ids[p] for p in seq]], np.int64),
                'tokens_lens': np.array([len(seq)], np.int64), 'speaker': np.array([sid], np.int64),
                'noise_scale': np.array([0.667],np.float32), 'alpha': np.array([1.0],np.float32),
                'noise_scale_dur': np.array([0.0],np.float32)}
        audio = self.net.run(None, feed)[0].ravel()
        signal = np.interp(np.arange(len(audio)*2)/2, np.arange(len(audio)), audio)
        return signal / max(abs(signal).max(), 1e-6) * .7


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from demo import asr
from demo.start_local import MODEL, cache_base, valid_cache

VOICES = [10, 33, 59, 99, 140]
CASES = [
    ['五百元以内','必须无线','改到四百五十元以内'],
    ['取消无线要求','撤销上一步'],
    ['取消那个','无线不是必须最好有'],
    ['必须无线'],
    ['取消预算','取消本轮'],
    ['改到四百五']  # 故意停在含糊金额，预期不自动应用。
]
VITS = 'vits-icefall-zh-aishell3'
VOSK = 'vosk-model-small-cn-0.22'
ARCHIVES = {
    VITS: ('https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/'+VITS+'.tar.bz2',
           'ab468db3a3308cdd861495e0db2f25d79418a0c00639f74944c7cdf5dd8c6ec1',31559701),
    VOSK: ('https://alphacephei.com/vosk/models/'+VOSK+'.zip',
           '3af8b0e7e0f835ae9d414ce5df580237a3cfb08d586c9fbbb0f7ff29ad5b14ba',43898754)
}


def install(where, name):
    url, sha, size = ARCHIVES[name]
    file = where / url.rsplit('/', 1)[-1]
    if not file.exists():
        with urllib.request.urlopen(url, timeout=90) as inp:
            payload = inp.read(size+1)
        if len(payload)!=size or hashlib.sha256(payload).hexdigest()!=sha:
            raise ValueError(name+' 下载校验失败')
        file.write_bytes(payload)
    with file.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=sha:
            raise ValueError(name+' 文件校验失败')
    if name==VITS:
        with tarfile.open(file) as ar:
            for path in ('model.onnx','tokens.txt','lexicon.txt'):
                dst=where/name/path
                dst.parent.mkdir(exist_ok=True)
                dst.write_bytes(ar.extractfile(name+'/'+path).read())
    else:
        with zipfile.ZipFile(file) as z:
            for part in z.infolist():
                dest=(where/part.filename).resolve()
                if not dest.is_relative_to((where/name).resolve()):
                    raise ValueError('压缩包路径异常')
                if not part.is_dir():
                    dest.parent.mkdir(exist_ok=True,parents=True)
                    dest.write_bytes(z.read(part))
    return where/name


def make_samples(where, system=None):
    ort.set_seed(20261223)
    if system:
        subprocess.run(['pwsh','-NoProfile','-File',str(ROOT/'demo/tests/speech_control.ps1'),system], check=True)
    else:
        v=Synth(install(where, VITS))
    buf=subprocess.check_output(['node','-e',
        "const a=require('./demo/key-sound').synthesize(require('./demo/directory')[8],16000);"
        "process.stdout.write(Buffer.from(a.buffer))"],cwd=ROOT)
    keys=np.frombuffer(buf,dtype='<f4').astype(float)
    rms=lambda x: np.sqrt(np.mean(x*x))
    out=[]
    for sid in (['Huihui','Kangkang'] if system else VOICES):
        if system:
            speech={}
            for i,lines in enumerate(CASES):
                for j,t in enumerate(lines):
                    p=Path(system)/f"{int(sid=='Kangkang')}-{i}-{j}.wav"
                    with wave.open(str(p)) as f:
                        x=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2').astype(float)
                    speech[t]=x/max(np.max(abs(x)),1)*.7
        else:
            speech={text:v.say(text,sid) for text in dict.fromkeys(t for row in CASES for t in row)}
        for task,lines in enumerate(CASES):
            chunks=[np.zeros(3200)]
            ends=[]
            for line in lines:
                x=speech[line]
                chunks.extend([x,np.zeros(16000)])
                ends.append(sum(map(len,chunks))*1000//16000)
            clean=np.concatenate(chunks)
            noise=np.resize(keys,len(clean))
            noisy=clean+noise*rms(clean)/rms(noise)/10**(12/20)
            for cond,data in [('quiet',clean),('keys',noisy)]:
                pcm=(np.clip(data,-1,1)*32767).astype('<i2').tobytes()
                out.append((dict(task=task,sid=sid,condition=cond,ends=ends,
                                 sha=hashlib.sha256(pcm).hexdigest()),pcm))
    return out


def zip_events(model,pcm,mode):
    u=asr.Utterance(model=model)
    events=[]
    for i in range(0,len(pcm),asr.BLOCK):
        frame=pcm[i:i+asr.BLOCK]
        if mode=='whole':
            # 只在录音结束时定稿，保持底层连续解码和中途更新。
            u.trailing=0
        for event in u.accept(frame):
            events.append(dict(event,at=(i+len(frame))//32))
    for e in u.accept(b'',True):
        events.append(dict(e,at=len(pcm)//32-1))
    return events


def vosk_events(model,pcm):
    import vosk
    rec=vosk.KaldiRecognizer(model,16000)
    events=[]
    idx=0
    prev=''
    for i in range(0,len(pcm),asr.BLOCK):
        frame=pcm[i:i+asr.BLOCK]
        done=bool(rec.AcceptWaveform(frame))
        text=json.loads(rec.Result() if done else rec.PartialResult())['text' if done else 'partial']
        if text!=prev or (done and text):
            events.append(dict(id=idx,text=text,at=(i+len(frame))//32,final=done))
        idx+=int(done)
        prev='' if done else text
    text=json.loads(rec.FinalResult())['text']
    if text:
        events.append(dict(id=idx,text=text,at=len(pcm)//32-1,final=True))
    return events


def run(mode, samples, where, model, tokens):
    if mode=='vosk':
        import vosk
        vosk.SetLogLevel(-1)
        path=install(where,VOSK)
        start=time.perf_counter()
        v=vosk.Model(str(path))
        print('Vosk init',round((time.perf_counter()-start)*1000,1),'ms')
    model.wireless=() if mode=='plain' else tokens
    batch=[]
    for meta,pcm in samples:
        start=time.perf_counter()
        if mode=='text':
            events=[dict(id=i,at=end-950,text=t,final=True)
                    for i,(end,t) in enumerate(zip(meta['ends'],CASES[meta['task']]))]
        elif mode=='vosk':
            events=vosk_events(v,pcm)
        else:
            events=zip_events(model,pcm,mode)
        batch.append(dict(meta,events=events,ms=round(1000*(time.perf_counter()-start),2)))
    scores=json.loads(subprocess.check_output(['node','demo/tests/voice_oracle.js'],
                       input=json.dumps(batch).encode(),cwd=ROOT))
    result=[]
    for item,scored in zip(batch,scores,strict=True):
        evs=item.pop('events')
        result.append(dict(item,**scored,final='，'.join(e['text'] for e in evs if e['final'])))
    for cond in ['quiet','keys']:
        group=[r for r in result if r['condition']==cond]
        print(mode,cond,sum(all(r['trace']) for r in group),'/',len(group),
              '动作',sum(sum(r['trace']) for r in group),'/',sum(len(r['trace']) for r in group),
              '处理毫秒',round(sum(r['ms'] for r in group)),flush=True)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',type=Path,default=cache_base().parent/'experiments')
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--system',action='store_true',help='用 Windows 两音色做音源复核')
    args=parser.parse_args()
    args.cache.mkdir(parents=True,exist_ok=True)
    if not valid_cache(cache_base()/MODEL):
        parser.error('请先运行 demo/start_local.py --prepare-only')
    with tempfile.TemporaryDirectory(prefix='keymind-speech-') as temp:
        samples=make_samples(args.cache,temp if args.system else None)
    t=time.perf_counter()
    model=asr.Zipformer(cache_base()/MODEL)
    tokens=model.wireless
    data={'zipInitMs':round(1000*(time.perf_counter()-t),2),'python':platform.python_version(),
          'ort':ort.__version__,'numpy':np.__version__,'cases':CASES,
          'seconds':round(sum(len(x) for _,x in samples)/32000,3),'runs':{}}
    for mode in (['text','zip','vosk'] if args.system else ['text','zip','plain','whole','vosk']):
        data['runs'][mode]=run(mode,samples,args.cache,model,tokens)
        args.out.parent.mkdir(exist_ok=True,parents=True)
        args.out.write_text(json.dumps(data,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf8')


if __name__=='__main__':
    main()

"""独立 CPU 分块试验。只用 onnxruntime 与 numpy，未加载 sherpa-onnx 组件。"""
import json, wave, sys
from pathlib import Path
from time import perf_counter as clock
import numpy as np
import onnxruntime as ort
SAMPLE_RATE = 16000
BLOCK = 1600
ROOT=Path('sherpa-onnx-streaming-zipformer-zh-14M-2023-02-23')
WORDS = {int(k):t for t,k in (row.rsplit(maxsplit=1) for row in (ROOT/'tokens.txt').read_text(encoding='utf8').splitlines())}
POVEY = (np.hanning(400)**0.85).astype(np.float32)
def mel(f):
    return 1127*np.log1p(np.asarray(f)/700)
def bank(low=20,high=7600):
    bins = np.linspace(mel(low),mel(high),82)
    y=mel(np.fft.rfftfreq(512,1/16000))[:,None]
    return np.maximum(0., np.minimum(y-bins[:-2],bins[2:]-y)/(bins[1]-bins[0])).astype(np.float32)
MEL=bank()
def log_mel(pcm):
    frames=np.lib.stride_tricks.sliding_window_view(pcm,400)[::160].copy()
    frames-=frames.mean(axis=1,keepdims=True)
    frames[:,1:]-=0.97*frames[:,:-1]
    frames[:,0]*=0.03
    power=abs(np.fft.rfft(frames*POVEY,n=512,axis=1))**2
    return np.log(np.maximum(np.finfo(np.float32).eps,power@MEL)).astype(np.float32)
def sessions(precision):
    opts=ort.SessionOptions()
    opts.inter_op_num_threads=opts.intra_op_num_threads=1
    files=[ROOT/(x+'-epoch-99-avg-1'+('.int8' if precision=='int8' else '')+'.onnx') for x in ['encoder','decoder','joiner']]
    sessions=[ort.InferenceSession(str(f),opts,providers=['CPUExecutionProvider']) for f in files]
    return sessions
def run(models, name):
    enc,dec,join=models
    with wave.open(name+'.wav','rb') as f:
        assert (f.getframerate(),f.getsampwidth(),f.getnchannels())==(SAMPLE_RATE,2,1)
        samples=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2').astype(np.float32)/32768.
    seconds=len(samples)/SAMPLE_RATE
    audio = np.pad(samples,(0,SAMPLE_RATE))
    meta=enc.get_modelmeta().custom_metadata_map
    right=int(meta['T'])
    shift=int(meta['decode_chunk_len'])
    t0=clock()
    states={i.name:np.zeros([d if type(d)==int else 1 for d in i.shape],np.int64 if i.type=='tensor(int64)' else np.float32) for i in enc.get_inputs()[1:]}
    def decoder(history):
        return dec.run(None,{'y':np.array([history[-2:]],dtype=np.int64)})[0]
    ids=[-1,0]
    pred=decoder(ids)
    frames=np.zeros((0,80),np.float32)
    previous=''
    offset=0
    output=[]
    for begin in range(0,len(audio),BLOCK):
        end=min(begin+BLOCK,len(audio))
        chunk=audio[offset:end]
        if offset==0:
            chunk=np.pad(chunk,(120,0),mode='symmetric')
            offset=-120
        if len(chunk)>=400:
            new=log_mel(chunk)
            offset+=len(new)*160
            frames=np.concatenate((frames,new))
        while len(frames)>=right:
            encoded,*cache=enc.run(None,{'x':frames[:right][None,:,:],**states})
            states=dict(zip(states.keys(),cache,strict=True))
            frames=frames[shift:]
            for vec in encoded[0]:
                logits=join.run(None,{'encoder_out':vec[None,:],'decoder_out':pred})[0]
                k=int(np.argmax(logits))
                if k not in (0,2):
                    ids.append(k)
                    pred=decoder(ids)
        partial=''.join(WORDS[x] for x in ids[2:])
        if partial!=previous:
            output.append({'audio_s':round(end/SAMPLE_RATE,4),'text':partial})
            previous=partial
    elapsed=clock()-t0
    return dict(sample=name,duration_s=seconds,elapsed_ms=round(elapsed*1000,1),rtf=round(elapsed/seconds,4),first_s=output[0]['audio_s'] if output else None,final=previous,events=output)
data={}
print(sys.version.split()[0],np.__version__,ort.__version__)
for precision in ('int8','fp32'):
    start=clock()
    model=sessions(precision)
    init=round(1000*(clock()-start),1)
    print(precision, init, 'ms')
    results=[]
    for name in ('Huihui0','Huihui1','Kangkang0','Kangkang1'):
        result=run(model,name)
        print({k:v for k,v in result.items() if k!='events'})
        results.append(result)
    del model
    duration=sum(r['duration_s'] for r in results)
    elapsed=sum(r['elapsed_ms'] for r in results)
    print('aggregate', duration,elapsed,elapsed/duration/1000)
    data[precision]=dict(init_ms=init,source_s=duration,elapsed_ms=elapsed,rtf=elapsed/duration/1000,results=results)
Path('ort-results.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')

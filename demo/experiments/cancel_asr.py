"""E09 合成音轨取消对照，指定 --live-port 才调用本机 DeepSeek 语音服务。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
import tempfile
import time

if __package__:
    from .term_asr import Service, make_tracks, slices, normalized
else:
    from term_asr import Service, make_tracks, slices, normalized


def measure(service, frames, truth, mode):
    def send(action, pcm=b'', index=None):
        start=time.monotonic()
        try:
            response=service.request(action,pcm,index)
            status=200
        except RuntimeError as exc:
            if str(exc) not in ('HTTP409','HTTP410'):
                raise
            status=int(str(exc)[4:])
            response={}
        return status,round((time.monotonic()-start)*1000,1),response.get('results',[])

    service.session=service.request('open')['session']
    try:
        for i,pcm in enumerate(frames):
            status,_,results=send('audio',pcm,i)
            if status!=200 or results:
                raise ValueError('意外分段')
            if i==0:
                duplicate=send('audio',pcm,i)[0]
                if duplicate!=409:
                    raise ValueError('重复块意外接收')
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(send,'finish',b'',len(frames))
            cancellation=None
            if mode=='cancel':
                time.sleep(.15)
                cancellation=send('cancel')[:2]
            status,ms,results=future.result()
        stale=send('finish',b'',len(frames))[0]
        valid=(status==410 and not results and cancellation[0]==200 if mode=='cancel' else
               status==200 and len(results)==1 and results[0]['final'] and
               normalized(results[0]['text'])==normalized(truth))
        return dict(mode=mode,pcm_ms=100*len(frames),duplicate=duplicate,finish=status,ms=ms,
                    cancel=cancellation,repeat=stale,correct=valid and stale==410)
    finally:
        with contextlib.suppress(RuntimeError,OSError):
            service.request('cancel')
        service.session=None


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port',type=int)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        _,frames,truth,_=next(make_tracks(folder))
    if len(frames)>65 or slices(frames)!=[b''.join(frames)]:
        raise ValueError('音轨已变化')
    if args.live_port is None:
        print('预演',len(frames)*100,'毫秒 × 3')
    elif 1<=args.live_port<=65535:
        service=Service(args.live_port)
        for mode in ('normal','cancel','recover'):
            row=measure(service,frames,truth,mode)
            print(json.dumps(row),flush=True)
            if not row['correct']:
                raise SystemExit(1)
    else:
        parser.error('端口无效')

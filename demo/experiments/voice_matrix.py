"""冻结合成语音时钟。--capture 才向当前本机 DeepSeek 服务发音频。"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import wave
from urllib.request import urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from demo.experiments.revise_voice import FIRST, CHANGE, clip
from demo.tests import check_condition_live as live
from playwright.sync_api import sync_playwright

STEM=live.STEM
CASES={
    'long':([STEM+'静音轴'],[]),
    'price':([FIRST,CHANGE],[1150]),
    'ask':([FIRST,'这个分贝是什么意思','还要带独立数字区的'],[3100,2900]),
    'pick':(['我就要左边那把','把它加进对比栏','右边那款也加上'],[3100,3100]),
    'no':(['我没说要选左边那款'],[]),
    'term':([STEM+'金银轴','对是静音轴'],[5000]),
    'drop':([FIRST,'取消无线要求预算不变'],[1150])
}
ORIGIN='http://127.0.0.1:8766'
EVIDENCE=Path(__file__).resolve().parents[2]/'docs/experiments/evidence'


def check_service():
    with urlopen(ORIGIN+'/api/speech/info',timeout=4) as resp:
        info=json.load(resp)
    if (info.get('mode'),info.get('assistant'),info.get('globex'))!=('deepseek','deepseek-flash',True):
        raise RuntimeError('模式不匹配')


def build(folder,name):
    phrases,gaps=CASES[name]
    pcm=bytes(32000)
    for i,t in enumerate(phrases):
        pcm+=clip(folder,t)
        if i<len(gaps):
            pcm+=bytes(32*gaps[i])
    pcm+=bytes(32000*5)
    path=Path(folder)/(name+'.wav')
    with wave.open(str(path),'wb') as f:
        f.setparams((1,2,16000,0,'NONE',''))
        f.writeframes(pcm)
    return path,len(pcm)//32,hashlib.sha256(pcm).hexdigest()


def extract(name,sha,data):
    groups=[]
    for t in data['times']:
        if not groups or t-groups[-1][-1]>680:
            groups.append([t-10,t])
        else:
            groups[-1][-1]=t
    api=data['api']
    finals=[r for r in api if r.get('text') and r['path']=='/api/speech/audio']
    drafts=[r for r in api if r.get('text') and r['path']=='/api/speech/finish']
    errors=[r['status'] for r in api if r['status']!=200]+data['errors']
    if len(groups)!=len(finals) or len(groups)!=len(CASES[name][0]):
        raise ValueError((name,'采音与定稿无法配对',len(groups),len(finals),errors))
    offset=groups[0][0]
    ms=lambda t:round(t-offset)
    parts=[]
    for (start,end),r in zip(groups,finals):
        parts.append(dict(start=ms(start),end=ms(end),request=ms(r['start']),final=ms(r['end']),
                          text=r['text'],audio=r['ms'],drafts=[
                            [ms(q['end']),q['text'],q['ms']] for q in drafts if start<q['end']<end+700]))
    return dict(name=name,sha=sha,parts=parts,errors=errors,
                intents=sum(r['path']=='/api/intent' for r in api),
                prefixes=sum(r['path']=='/api/speech/finish' for r in api),
                observed=[[m['kind'],m['summary'].splitlines()[0] if m['summary'] else '']
                          for m in data['history']])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture',action='store_true')
    args=parser.parse_args()
    if args.capture:
        check_service()
    with tempfile.TemporaryDirectory() as folder,sync_playwright() as pw:
        for name in CASES:
            path,duration,sha=build(folder,name)
            if not args.capture:
                print(name,duration,sha)
                continue
            data=live.measure(pw,8766,path,duration,None,True)
            row=extract(name,sha,data)
            print(json.dumps(row,ensure_ascii=False),flush=True)
            if 429 in row['errors']:
                break

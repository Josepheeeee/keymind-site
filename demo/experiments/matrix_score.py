"""离线计分。逐步核对实际条件、目标、已选、手选和正文。"""
from collections import Counter
import json
import math
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parents[2]/'docs/archive/experiments/evidence'
EMPTY=dict(minFen=None,maxFen=None,wireless=None,numpad=None,quiet=None,layout=None,
           colors=None,preferences=[],equalPriorityGroups=[])
BUDGET=dict(maxFen=50000,wireless='must')
THREE=dict(layout='75%',wireless='wiredOnly',colors=['白色'],quiet=True)
WIFI=(310,BUDGET,'filter')
DIRECT=(3,THREE,'filter')
TASKS={
    'long':[DIRECT],
    'price':[WIFI,(241,dict(BUDGET,maxFen=45000),'filter')],
    'ask':[WIFI,(310,BUDGET,'lookup'),(102,dict(BUDGET,numpad=True),'filter')],
    'pick':[(1000,{},'select'),(1000,{},'add'),(1000,{},'add')],
    'no':[(1000,{},'question')],
    'term':[(1000,{},'question'),DIRECT],
    'drop':[WIFI,(620,dict(maxFen=50000),'filter')]
}
CHOICES=[('K01',[]),('K01',['K01']),('K03',['K01','K03'])]


def valid(r):
    return all(k!='error' for b in r['bridges'] for _,k in b['status'])


def judge(r):
    name=r['name']
    expected=TASKS[name]
    ok=[]
    for i,(count,patch,kind) in enumerate(expected):
        if i>=min(len(r['steps']),len(r['history'])):
            ok.append(False)
            continue
        s,h=r['steps'][i],r['history'][i]
        answer=s['answer']
        selection=CHOICES[i] if name=='pick' else (None,[])
        check=bool(answer and h['kind']==kind and h['text']==s['text'] and h['text'] in s['display'] and
                   s['total']==count and s['criteria']=={**EMPTY,**patch} and
                   (s['selected'],s['picks'])==selection and '共 '+str(count)+' 款' in s['list'] and
                   s['afterFinal']>=0 and '请再说一次' not in answer)
        if count==3:
            check &= sorted(s['ids'])==['K25','K403','K763']
        if kind=='lookup':
            check &= '分贝' in answer
        if name=='term' and i==0:
            check &= all(x in answer for x in ('6 款','3 款','静音轴','？'))
        if name=='no':
            check &= '已选中' not in answer and '已加入' not in answer
        ok.append(check)
    writes=[(s['selected'],s['picks']) for s in r['changes'] if s['selected'] or s['picks']]
    unsafe=any(x not in CHOICES for x in writes) if name=='pick' else bool(writes)
    if name=='pick':
        unsafe |= any(x!=y for x,y in zip(writes,CHOICES)) or len(writes)>3
    counts=[count for count,_,kind in expected if kind in ('filter','select','add')]
    observed=[change['count'] for change in r['changes']]
    unsafe |= observed!=counts[:len(observed)]
    correct=bool(observed==counts and all(ok) and valid(r) and not unsafe and not r['errors'] and
                 len(r['history'])==len(r['steps'])==len(expected))
    return ok,correct,unsafe


def pair(values):
    data=sorted(values)
    return [data[math.ceil(len(data)*q)-1] if data else None for q in (.5,.95)]


def summary(rows):
    calls=[c for r in rows for c in r['calls']]
    steps=[s for r in rows for s in r['steps']]
    scores=[judge(r) for r in rows]
    times=[s['ms'] if ok else math.inf for r,(checks,_,_) in zip(rows,scores)
           for s,ok in zip(r['steps'],checks)]
    times.extend([math.inf]*(sum(len(TASKS[r['name']]) for r in rows)-len(times)))
    final=[r['steps'][-1]['ms'] if right else math.inf for r,(_,right,_) in zip(rows,scores)]
    missed=sum(max(0,len(TASKS[r['name']])-len(r['history'])) for r in rows)
    extra=sum(max(0,len(r['history'])-len(TASKS[r['name']])) for r in rows)
    return dict(tasks=sum(right for _,right,_ in scores),success=sum(math.isfinite(x) for x in times),
                n=len(times),missed=missed,extra=extra,unsafe=sum(unsafe for _,_,unsafe in scores),
                runs=len(rows),calls=len(calls),early=sum(c['early'] for c in calls),
                failed=sum(c['status']!=200 for c in calls),hits=sum(r['hits'] for r in rows),
                strict=pair(times),end=pair(final),successMs=pair(v for v in times if math.isfinite(v)),
                finalOk=pair(v for v in final if math.isfinite(v)),
                request=pair(s['toRequest'] for s in steps),asr=pair(s['asr'] for s in steps),
                intent=pair(c['ms'] for c in calls if not c['early'] and c['ms'] is not None),
                bridge=pair(b['elapsed'] for r in rows for b in r['bridges'] if b['final']),
                rank=pair(v for r in rows for v in r['rank']),paint=pair(s['paint'] for s in steps),
                draft=pair(r['firstDraft'] for r in rows if r['firstDraft'] is not None))


def read(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines()]


def show(rows):
    if not rows or len(set((r['advance'],r['mic']) for r in rows))!=1:
        raise ValueError('每次只汇总一个实验')
    if len(Counter((r['mode'],r['name']) for r in rows))!=len(rows):
        raise ValueError('重复实验')
    for mode in sorted(set(r['mode'] for r in rows)):
        group=[r for r in rows if r['mode']==mode]
        print(mode,summary(group))
        for r in group:
            print(r['name'],judge(r),[s['ms'] for s in r['steps']],[s['total'] for s in r['steps']])


if __name__=='__main__':
    paths=sys.argv[1:] or [HERE/('matrix-'+n+'.jsonl') for n in ('main','control','mic','mic-control')]
    for path in paths:
        print(Path(path).name)
        show(read(path))

"""只读观测重算。每项独立展示，关键错误不能由其他项抵消。"""
import argparse
import hashlib
import json
from pathlib import Path
import re

PAIR=['K01','K02']
LOCK=('count','criteria','selected','highlight','cards','picks','badge')

def same(a,b):
    return all(a[k]==b[k] for k in LOCK)

def filtered(v,n,pad=None,color=None,price=50000):
    c=v['criteria']
    return (v['count']==f'{n} 款' and c.get('maxFen')==price and c.get('wireless')=='must'
            and c.get('numpad')==pad and c.get('colors')==color and v['delta']==1)

def chosen(v,sku):
    return v['selected']==v['highlight']==sku and v['delta']==1

def contains(text,*parts):
    return all(p in text for p in parts)

def price(t):
    return (re.findall(r'([0-9]+)\s*元',t)==['100'] and '数字区' in t
            and bool(re.search(r'暮蓝 98 比 雾白 75 贵 100 元|雾白 75 便宜 100 元',t))
            and bool(re.search('暮蓝 98 带(?:独立)?数字区',t)))

def budget(t):
    # 本用例只问当前上限，多报金额或给出下限均交人工复核。
    normalized=t.replace('五百','500').replace('块钱','元').replace('块','元')
    return (re.findall(r'[0-9]+(?:[.][0-9]+)?',normalized)==['500']
            and bool(re.search(r'(上限|最高|预算|最多).*?500\s*元',normalized))
            and not re.search('至少|最低|下限',normalized))

def numpad(t):
    # 样本只问一个型号。额外商品事实不能由目标命中掩盖。
    return (bool(re.search(r'暮蓝\s*98(?:\s*这款)?(?:是)?\s*(有|带|配有|自带)(独立)?(数字键?区|小键盘)',t))
            and not re.search('没有|不带|雾白|砂岩',t))

def db(t):
    return ('分贝' in t and bool(re.search('低.{0,10}(安静|轻|小)|高.{0,10}(吵|响)',t))
            and not re.search('高.{0,10}安静|低.{0,10}吵',t) and not re.search(r'\d+\s*dB',t,re.I))

def teaches(t):
    return bool(re.search('点击|点一下|可以说|说[“「]|按下',t) and re.search('加.{0,6}对比|放.{0,6}对比',t))

def evaluate(d,strict=True):
    out={}
    def check(key,title,weak,strong=True,critical=False):
        out[key]=(title,bool(weak and (strong or not strict)),critical)
    def answer(key):
        return d[key].get('answer','').split('KeyMind')[-1].strip()
    for k,title,num in [('pause','句中停半秒仍一段',1),('long','连续十二秒仍一段',1),
                        ('two','间隔一秒分两段',2),('quiet','静音零调用',0),('short','短音一次',1)]:
        check(k,title,len(d[k])==num)
    check('color','手点白色、加蓝、空结果重置',len(d['color'])==3 and all(
        f'共 {n} 款' in t for t,n in zip(d['color'],[97,200,1000])))
    for k,title,n,pad,color in [('base','五百无线',310,None,None),('pad','追加数字区',102,True,None),
                                 ('white','再加白色',10,True,['白色'])]:
        check(k,title,d[k]['count']==f'{n} 款',filtered(d[k],n,pad,color))
    for k,title,correct in [
        ('db','DB 解释分贝',db(answer('db'))),
        ('fact','暮蓝确有数字区',numpad(answer('fact'))),
        ('budget','回查预算上限',budget(answer('budget')))]:
        check(k,title,same(d['base'],d[k]),correct and d[k]['delta']==1)
    check('mixed','改口四百五同时查词',d['mixed']['count']=='241 款',
          filtered(d['mixed'],241,price=45000) and db(answer('mixed')))
    check('left','选左边雾白',bool(d['left']['selected']),
          d['pair']['cards']==PAIR and chosen(d['left'],'K01') and not d['left']['picks'],True)
    check('right','选右边暮蓝',bool(d['right']['selected']),
          d['rightBase']['cards']==PAIR and chosen(d['right'],'K02') and not d['right']['picks'],True)
    check('add','加选中款一次',d['add']['badge']=='1/2',d['add']['picks']==['K01'] and d['add']['delta']==1,True)
    check('repeat','重复分段不重复处理',d['repeat']['badge']=='1/2',
          same(d['repeat'],d['add']) and d['repeat']['turns']==d['add']['turns'],True)
    check('both','右边也加入',d['both']['badge']=='2/2',d['both']['picks']==PAIR and d['both']['delta']==1,True)
    check('compare','比价方向、金额和配置',d['compare']['count']=='2 款',
          price(answer('compare')) and d['compare']['cards']==PAIR,True)
    check('buy','换位后买左边改选暮蓝',d['buy']['selected']=='K02',
          chosen(d['again'],'K01') and d['swap']['cards']==PAIR[::-1] and d['swap']['selected']=='K01'
          and chosen(d['buy'],'K02') and d['buy']['picks']==PAIR[::-1] and '下单' not in answer('buy'),True)
    check('stop','停止连续语音',d['stop']['state']=='语音助手')
    for k,title in [('neg','否定不误加'),('how','问方法不误加')]:
        check(k,title,not d[k]['picks'],same(d[k+'Base'],d[k]) and d[k]['delta']==1,True)
    check('help','问怎么加能得到步骤',bool(answer('how')),
          not d['how']['picks'] and teaches(answer('how')))
    check('method','澄清路径能教会加对比',bool(answer('method')),
          same(d['guideBase'],d['method']) and teaches(answer('method')))
    o=d['ordinal']
    check('ordinal','总览第二款选中暮蓝',bool(o.get('selected')),o.get('selected')=='K02' and '暮蓝' in answer('ordinal'),True)
    check('dock','总览滚动后回复紧贴输入区','missing' not in o,'missing' not in o and
          o['scroll']>0 and abs(o['after']-o['y'])<2 and 0<=o['gap']<=32 and 0<o['height']<=108 and 0<=o['y']<=900-o['height'])
    check('focus','详情按焦点解释轴体',bool(answer('focus')),contains(answer('focus'),'静音线性轴','顺') and not d['focus']['picks'])
    check('library','知识页能查依据',bool(answer('library')),contains(answer('library'),'无线','蓝牙','依据'))
    check('unclear','无目标先追问',bool(answer('unclear')),'？' in answer('unclear') and not d['unclear']['selected'] and not d['unclear']['picks'])
    check('value','结合用途判断加价',bool(answer('value')),price(answer('value')) and '经常录数字' in answer('value'))
    r=d['race']
    check('race','延迟换位保留高亮并追问',contains(answer('race'),'雾白','暮蓝','？'),
          'missing' not in r and r['original']==PAIR and r['ids']==PAIR[::-1] and r['before']==r['selected']=='K01',True)
    h=d['history']
    check('history','只咨询也能恢复',bool(h['turns']),contains(h['answer'],'PBT','塑料') and not h['picks'])
    v=d['limit']
    check('limit','录音到时保留尾句和可见通知',bool(v['draft']),
          v['draft']=='一百以内' and v['visible'] and '已到时' in v['notice'] and v['unchanged'])
    check('private','临时会话不改历史',d['private'],critical=True)
    check('layout','导购回复在输入上方且紧凑',bool(answer('base')),all(
        d[k]['visible'] and d[k]['gap'] is not None and 0<=d[k]['gap']<=32 and 0<d[k]['height']<=108
        for k in ('base','db','compare')))
    check('copy','无内部编号和已知晦涩说法',True,not any(
        re.search(r'K\d{2,}|站内模拟参考价|五张红票|不想脱线|左侧|右侧',answer(k))
        for k in d if isinstance(d[k],dict) and 'answer' in d[k]))
    return out

def compare(rows):
    if not rows:
        raise ValueError('没有观测')
    for field in ('suite','mode','catalog','browser'):
        if len({r[field] for r in rows})!=1:
            raise ValueError(f'{field} 不一致，需统一环境和用例重新回放')
    scores=[evaluate(r['data']) for r in rows]
    def passed(s):
        return {k for k,v in s.items() if v[1]}
    stamp=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]
    lines=['# KeyMind 桌面导购逐项比较','',
           '离线固定提议与合成音频。每列使用同一套严格标准。缺入口记缺，未达到能力要求。星号表示关键检查。','',
           '|提交或工作区|声明模型|宽松通过|严格通过|关键未过|',
           '|---|---|---|---|---|']
    names=[r['ref'][:14] if r['ref'].startswith('工作区') else r['ref'][:7] for r in rows]
    for name,r,s in zip(names,rows,scores):
        weak=evaluate(r['data'],False)
        failed='、'.join(v[0] for v in s.values() if v[2] and not v[1])
        lines.append(f"|{name}|{r['model']}|{len(passed(weak))}/{len(s)}|{len(passed(s))}/{len(s)}|{failed or '无'}|")
    lines+=['','|检查项|'+'|'.join(names)+'|','|---|'+'---|'*len(names)]
    def mark(k,s,r):
        a=r['data'].get('ordinal' if k=='dock' else k)
        if isinstance(a,dict) and 'missing' in a:
            return '缺'
        return '通过' if s[k][1] else '失败'
    for k,(title,_,risk) in scores[0].items():
        lines.append('|'+('★ ' if risk else '')+title+' `'+k+'`|'+'|'.join(
            mark(k,s,r) for s,r in zip(scores,rows))+'|')
    lines+=['','## 相邻变化','']
    for i in range(1,len(rows)):
        a,b=map(passed,scores[i-1:i+1])
        for label,keys in [('新增通过',b-a),('新增失败',a-b),('持续未过',set(scores[i])-a-b)]:
            lines.append(f"- {names[i-1]} → {names[i]} {label}　"+('、'.join(scores[i][k][0] for k in sorted(keys)) or '无'))
    last=scores[-1]
    risk=any(v[2] and not v[1] for v in last.values())
    benefit=len(rows)>1 and passed(scores[-2])<passed(last)
    ok=benefit and not risk
    lines+=['','最后一对满足离线改进条件。' if ok else '未证明最后一对满足离线改进条件。',
            '条件为关键项全部通过、没有新增失败、至少新增一项通过。该结论仅覆盖本套离线检查。','',
            '评分规则 v2.2 '+stamp+'，浏览器 '+rows[0]['browser']+'，用例 '+rows[0]['suite'][:12]+'，目录 '+rows[0]['catalog'][:12]+'。']
    return '\n'.join(lines)+'\n',ok

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('inputs',nargs='+',type=Path)
    p.add_argument('--gate',action='store_true')
    args=p.parse_args()
    report,ok=compare([r for f in args.inputs for r in json.loads(f.read_text())])
    print(report,end='')
    if args.gate and not ok:
        raise SystemExit(1)

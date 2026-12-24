"""E04 页端检索配对实验。仅注入合成转写与测试对照，不打开音频设备。

冷轮从新页面打开助手开始，沿用页面自带的 Worker 预热。暖轮在该页确认并重置后开始。
计时起点为转写回调或撤销点击。首个正确 DOM 再等两帧，保留未在下次输入前完成的样本。
重复同一个固定任务只测工程波动，不代表不同说话人的效果。
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import platform
import re
import threading

from check_concurrency import DemoServer, SPEECH, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CATALOG_SHA = 'a27be407c3c7ce6e032819a3a8151691bcea1d8af5517b0ee354c203709da9d3'
# 动作、连续口述新增片段、最高价、必须无线、全量命中数、主卡顺序。
# 最后点一次撤销，按 Demo 1 的单动作语义恢复无线。
PLAN = [
    ('first', '五百元以内', 500, False, 620, ['K01', 'K05']),
    ('add', '必须无线', 500, True, 310, ['K01', 'K02']),
    ('price', '改到四百五十元以内', 450, True, 241, ['K01', 'K03']),
    ('remove', '取消无线要求', 450, False, 513, ['K01', 'K05']),
    ('undo', None, 450, True, 241, ['K01', 'K03']),
]


def digest(path):
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def oracle():
    """只读原始目录，不导入被测的匹配、去重和双列函数。"""
    path = ROOT / 'public/catalog.js'
    if digest(path) != CATALOG_SHA:
        raise ValueError('冻结目录已变化，请另建实验版本')
    rows = re.findall(r'id: "(K\d+)".*?price: (\d+),.*?wireless: (true|false)', path.read_text('utf8'))
    assert [r[0] for r in rows] == [f'K{i:02d}' for i in range(1, 1001)]
    prices = {key: int(price) for key, price, _ in rows}
    plan = []
    for action, phrase, maximum, must, count, pair in PLAN:
        valid = [key for key, _, wire in rows if prices[key] <= maximum and (not must or wire == 'true')]
        assert len(valid) == count and set(pair) <= set(valid)
        plan.append(dict(action=action, phrase=phrase, maximum=maximum, must=must, count=count,
                         pair=pair, prices=[prices[key] for key in pair], valid=valid))
    return plan


# 仅拦截测试页 rank-worker。两组使用相同的 rank、页面与回包协议。
# 同步组在调用栈内算完，微任务送回，避免重入正在执行的渲染。
INSTRUMENT = """
(() => {
  const native = window.Worker;
  probe.jobs = new Map();
  probe.spawns = 0;
  class Direct {
    postMessage(msg) {
      if (msg.type==='init') { this.products=msg.products; return; }
      const ids = KeyMindEngine.rank(this.products, msg.criteria).map(p=>p.id);
      queueMicrotask(() => {
        const data = {id:msg.id, ids};
        record(data);
        this.onmessage({data});
      });
    }
    terminate() {}
  }
  function record(data) {
    const job = probe.jobs.get(data.id);
    if (job) { job.returned=performance.now(); job.ids=data.ids; }
  }
  window.Worker = new Proxy(native, {construct(Target,args) {
    if (!probe.rankWorker(args[0])) return new Target(...args);
    probe.spawns++;
    const worker = probe.direct ? new Direct() : new Target(...args);
    if (!probe.direct) worker.addEventListener('message', e=>record(e.data));
    const post = worker.postMessage.bind(worker);
    worker.postMessage = msg => {
      if (msg.type==='search') {
        probe.jobs.set(msg.id,{criteria:msg.criteria, at:performance.now()});
        probe.active?.jobs.push(msg.id);
      }
      post(msg);
    };
    return worker;
  }});
})();
"""


TRIAL = """
async ({plan,gap}) => {
  const $ = id => document.getElementById(id);
  const now = () => performance.now();
  const wait = ms => new Promise(resolve=>setTimeout(resolve,ms));
  const result = [];
  const root = $('assistant');
  const ids = sel => [...root.querySelectorAll(sel)];
  const matches = step => {
    const cards=ids('#cards [data-id]');
    const max=$('filters').querySelector('[data-remove="maxFen"]');
    return $('count').textContent.trim()===step.count+' 款'
      && $('liveTotal').textContent.trim()===step.count+' 款'
      && max?.textContent.trim()==='最高 '+step.maximum+' 元'
      && !!$('filters').querySelector('[data-remove="wireless"]')===step.must
      && ids('#filters [data-remove]').length===1+Number(step.must)
      && cards.length===2 && cards.every((c,i)=>c.dataset.id===step.pair[i]
        && c.querySelector('.price').textContent.trim()==='¥'+step.prices[i] && c.getClientRects().length);
  };
  const round = async cold => {
    const calls=probe.calls.length;
    const started=now();
    if(cold) document.querySelector('#store [data-act=guide]').click();
    else $('reset').click();
    $('mic').click();
    while ($('state').textContent!=='正在聆听') {
      if(now()-started>3000) throw Error('识别桩启动失败');
      await wait(0);
    }
    const history=Number($('historyCount').textContent);
    const rows=[];
    const info={cold,rows,openMs:now()-started};
    let transcript='';
    for(const step of plan) {
      const r=probe.active={action:step.action,jobs:[],wrong:false};
      rows.push(r);
      let drawing=false;
      const inspect=() => {
        if (probe.active!==r) return;
        const count=$('count').textContent.trim();
        if (count==='筛选中') {
          r.busy=true;
          if (!$('cards').hidden || $('searchStatus').hidden) r.wrong=true;
          return;
        }
        if (!matches(step)) { r.wrong=true; return; }
        if (drawing || r.draw!==undefined) return;
        drawing=true;
        r.dom=now()-begin;
        probe.frames().then(() => {
          if (probe.active===r && matches(step)) r.draw=now()-begin;
          drawing=false;
        });
      };
      const obs=new MutationObserver(inspect);
      obs.observe(root,{childList:true,characterData:true,subtree:true});
      if (step.phrase) transcript+=(transcript?'，':'')+step.phrase;
      const begin=now();
      if (step.phrase) probe.mic.send(transcript);
      else $('undo').click();
      r.handler=now()-begin;
      // 发送节奏不依赖本次检索是否已完成，超出名义窗口的结果记为未达。
      await wait(Math.max(0,gap-(now()-begin)));
      r.span=now()-begin;
      obs.disconnect();
      probe.active=null;
      r.live=probe.calls.length===calls+1 && probe.mic.active
        && Number($('historyCount').textContent)===history;
      r.count=$('count').textContent.trim();
      r.pair=$('cards').hidden?[]:ids('#cards [data-id]').map(c=>c.dataset.id);
      const job=probe.jobs.get(r.jobs[0]);
      const c=job?.criteria;
      r.criteria=!!c && c.maxFen===step.maximum*100 && c.minFen===null
        && c.wireless===(step.must?'must':null) && c.numpad===null && !c.preferences.length;
      r.exact=r.jobs.length===1 && job.ids?.length===step.count && job.ids.every((id,i)=>id===step.valid[i]);
      if (job?.returned) r.search=job.returned-job.at;
    }
    const stop=now();
    $('speak').click();
    while (Number($('historyCount').textContent)===history && now()-stop<5500) await wait(10);
    await probe.frames();
    info.calls=probe.calls.slice(calls);
    info.commits=Number($('historyCount').textContent)-history;
    info.final=info.commits===1 && matches(plan.at(-1)) && info.calls.join()==='start,stop';
    if (info.final) info.stopMs=now()-stop;
    result.push(info);
  };
  await round(true);
  await round(false);
  return {result,spawns:probe.spawns,foreground:document.visibilityState==='visible'};
}
"""


def stats(values):
    # JSON 的 null 对应窗口内未达；排序时放在全部有限值之后。
    finite = sorted(value for value in values if value is not None)

    def pct(size, q):
        pos = math.ceil(size * q) - 1
        return round(finite[pos], 2) if 0 <= pos < len(finite) else None

    n, ok = len(values), len(finite)
    return dict(n=n, failed=n-ok, p50=pct(n, .5), p95=pct(n, .95),
                successP50=pct(ok, .5), successP95=pct(ok, .95))


def summary(tasks, gap):
    rows = [r for t in tasks for r in t['rows']]

    def good(r):
        return r['criteria'] and r['exact'] and r['live'] and not r['wrong']

    def latency(r):
        # 出错后纠正的动作仍计首次正确帧时间，错误另计并阻断整轮通过。
        return r['draw'] if r['live'] and r['exact'] and r.get('draw', gap) < gap else None

    edits = [r for r in rows if r['action'] in ('price', 'remove', 'undo')]
    return dict(tasks=len(tasks), completed=sum(t['final'] and all(good(r) and latency(r) is not None
                for r in t['rows']) for t in tasks), final=sum(t['final'] for t in tasks),
                exact=sum(r['exact'] for r in rows), criteria=sum(r['criteria'] for r in rows),
                wrong=sum(r['wrong'] for r in rows), live=sum(r['live'] for r in rows),
                actions=len(rows), requests=sum(len(r['jobs']) for r in rows),
                edits=stats([latency(r) for r in edits]), allSteps=stats([latency(r) for r in rows]),
                byAction={action:stats([latency(r) for r in rows if r['action']==action])
                          for action, *_ in PLAN},
                duration=stats([r['span'] for r in rows]), handler=stats([r['handler'] for r in rows]),
                query=stats([r.get('search') for r in rows]), stop=stats([t.get('stopMs') for t in tasks]))


def trial(browser, port, mode, gap, plan):
    page = browser.new_page(viewport={'width':1440, 'height':960})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        direct = json.dumps(mode=='direct')
        page.add_init_script(script=SPEECH + f'probe.direct={direct};' + INSTRUMENT)
        page.goto(f'http://127.0.0.1:{port}/')
        page.wait_for_function("document.querySelector('#mode').textContent.includes('浏览器识别')")
        data = page.evaluate(TRIAL, dict(plan=plan, gap=gap))
        if errors or not data['foreground'] or not data['spawns']:
            raise RuntimeError(('页面异常或不在前台', errors))
        return data
    finally:
        page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pairs', type=int, default=10)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error('每组至少运行一对')
    plan = oracle()
    paths = list((ROOT/'demo').glob('*.js')) + list((ROOT/'demo').glob('*.css'))
    paths += [ROOT/'demo/index.html', ROOT/'demo/server.py', Path(__file__),
              Path(__file__).with_name('check_concurrency.py'), ROOT/'public/catalog.js']
    hashes = {p.relative_to(ROOT).as_posix():digest(p) for p in sorted(paths)}
    data = dict(experiment='E04-page-v1', startUtc=datetime.now(timezone.utc).isoformat(),
                os=platform.system()+' '+platform.release(), python=platform.python_version(),
                viewport=[1440,960], plan=PLAN, pairs=args.pairs, hashes=hashes, runs=[], groups={})
    with DemoServer(0,'browser') as server, sync_playwright() as pw:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            browser = pw.chromium.launch(channel='chrome', headless=True)
            data['chrome'] = browser.version
            for i in range(args.pairs):
                for gap in ([100,250] if i%2==0 else [250,100]):
                    modes = ['worker','direct'] if (i+(gap==250))%2==0 else ['direct','worker']
                    for mode in modes:
                        run = trial(browser, server.server_port, mode, gap, plan)
                        data['runs'].append(dict(pair=i+1, gap=gap, mode=mode, **run))
                print('已完成配对', i+1, '/', args.pairs, flush=True)
            browser.close()
            assert not server.recordings
        finally:
            server.shutdown()
            worker.join()
    for gap in [100,250]:
        for mode in ['worker','direct']:
            for cold in (True,False):
                tasks = [t for run in data['runs'] if run['gap']==gap and run['mode']==mode
                         for t in run['result'] if t['cold']==cold]
                key = f"{gap}-{mode}-{'cold' if cold else 'warm'}"
                group = data['groups'][key] = summary(tasks,gap)
                print(key, group['completed'], '/', group['tasks'], group['edits'])
    data['endUtc'] = datetime.now(timezone.utc).isoformat()
    assert hashes == {p.relative_to(ROOT).as_posix():digest(p) for p in paths}, '实测期间构建有变化'
    if args.out:
        args.out.parent.mkdir(exist_ok=True, parents=True)
        args.out.write_text(json.dumps(data, ensure_ascii=False, separators=(',',':'))+'\n', encoding='utf8')


if __name__=='__main__':
    main()

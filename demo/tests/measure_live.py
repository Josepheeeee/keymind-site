"""按固定间隔注入临时转写，独立记录按时更新、过期或错误。仅模拟转写，不接触麦克风。"""
from check_concurrency import DemoServer, SPEECH, REAL_WORKER, listening, sync_playwright
import threading

# 同一音频片段连续修订，不等上一次结果完成。先快后慢各跑一组。
MEASURE = """
async ({gap, rounds}) => {
  const $ = id => document.getElementById(id);
  const state = () => [$('count').innerText, $('filters').innerText,
    [...document.querySelectorAll('#cards [data-id]')].map(n=>n.dataset.id).join(',')];
  const steps = [
    ['预算五百元以内，必须无线',310,'500',true,'K01,K02'],
    ['改到四百五十元以内，必须无线',241,'450',true,'K01,K03'],
    ['四百五十元以内，取消无线要求',513,'450',false,'K01,K05']
  ];
  const wait = ms => new Promise(resolve=>setTimeout(resolve,ms));
  const results=[];
  let active,wrong=0,pending=0;
  const inspect = () => {
    if(!active||active.elapsed!==undefined)return;
    const [count,labels,ids]=state(), step=active.step;
    if(count==='筛选中')return;
    if(count===step[1]+' 款'&&labels.includes(step[2])&&labels.includes('无线')===step[3]&&ids===step[4])
      active.elapsed=performance.now()-active.begin;
    else wrong++;
  };
  const observer=new MutationObserver(inspect);
  observer.observe($('assistant'),{childList:true,characterData:true,subtree:true});
  for(let i=0;i<(rounds+2)*steps.length;i++){
    const step=steps[i%steps.length];
    active={step,begin:performance.now()};
    probe.mic.send(step[0]);
    if($('count').textContent==='筛选中'&&!$('searchStatus').hidden&&$('cards').hidden)pending++;
    await wait(Math.max(0,gap-(performance.now()-active.begin)));
    active.gap=performance.now()-active.begin;
    if(i>=steps.length*2)results.push(active);
  }
  observer.disconnect();
  await wait(500);
  if(wrong||$('count').textContent!=='513 款'||pending!==(rounds+2)*steps.length)
    throw Error(JSON.stringify({wrong,pending,last:state()}));
  const percentile=(a,q)=>a.length?+a.sort((a,b)=>a-b)[Math.ceil(a.length*q)-1].toFixed(1):null;
  const latencies=results.filter(r=>r.elapsed!==undefined&&r.elapsed<=gap).map(r=>r.elapsed);
  return {gap,requests:results.length,withinGap:latencies.length,wrong,
    medianInterval:percentile(results.map(r=>r.gap),.5),successP95:percentile(latencies,.95)};
}
"""


def main():
    with DemoServer(0, 'browser') as server, sync_playwright() as pw:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            browser = pw.chromium.launch(channel='chrome', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 960})
            page.add_init_script(script=SPEECH + REAL_WORKER)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.click('#store [data-act=guide]')
            page.click('#mic')
            listening(page)
            for gap in (100, 250):
                print(page.evaluate(MEASURE, {'gap':gap, 'rounds':10}), flush=True)
                listening(page)
            page.click('#cancel')
            browser.close()
        finally:
            server.shutdown()
            worker.join()


if __name__ == '__main__':
    main()

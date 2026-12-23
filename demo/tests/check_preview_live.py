"""显式 --live-port 才会通过指定的本机服务调用付费语音和意图接口。仅发送固定合成样本。"""
import argparse
from pathlib import Path
import struct
import sys
import tempfile
import wave

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.experiments.phrase_replay import synth

PHRASES = (
    '我想买一把五百元以内的键盘平时主要在办公室用每天要敲代码和写文档所以还得能无线连接',
    '这个分贝是什么意思',
    '把预算改成四百五十元以内',
    '我不买右边那把',
    '还要带独立数字区的',
    '结束语音',
)


def build_track(directory):
    """按 10 ms RMS 裁掉合成音频两端的静音，每句之间留 3 秒。"""
    path = Path(directory) / 'sequence.wav'
    with wave.open(str(path), 'wb') as output:
        output.setparams((1, 2, 16000, 0, 'NONE', ''))
        output.writeframes(bytes(32000))
        for text in PHRASES:
            raw = synth(directory, text)
            chunks = [raw[i:i+320] for i in range(0, len(raw), 320)]
            voiced = [i for i, block in enumerate(chunks)
                      if sum(n*n for n, in struct.iter_unpack('<h', block)) >= 160**2*len(block)/2]
            phrase = b''.join(chunks[voiced[0]:voiced[-1]+1])
            output.writeframes(phrase)
            output.writeframes(bytes(96000))
            print(text, len(phrase)/32, 'ms', flush=True)
        duration = output.getnframes()/16
    return path, duration


# 仅记录有声时刻、请求种类与状态码、可见文字和选购结果。不读取会话凭据、请求正文或音频副本。
PROBE = """() => {
  const times=window.times=[], events=window.events=[], requests=window.requests=[];
  const start=performance.now();
  const now=()=>Math.round(performance.now()-start);
  const Original=window.AudioWorkletNode;
  window.AudioWorkletNode=class extends Original {
    constructor(...args) {
      super(...args);
      this.port.addEventListener('message',event=>{
        const buf=new Int16Array(event.data.pcm), t=now();
        for(let i=0;i<buf.length;i+=160) {
          let power=0;
          for(let k=i;k<i+160 && k<buf.length;k++) power+=buf[k]*buf[k];
          if(power>=160*160*160) times.push(t-(buf.length-i-160)/16);
        }
      });
    }
  };
  const original=window.fetch;
  window.fetch=async (...args)=>{
    const url=args[0], t=now();
    const event={url,t};
    if(['/api/speech/open','/api/speech/finish','/api/speech/cancel','/api/intent'].includes(url))
      requests.push(event);
    const result=await original(...args);
    event.status=result.status;
    event.end=now();
    return result;
  };
  const visible=selector=>{
    const el=document.querySelector(selector);
    return el?.getClientRects().length?el.innerText:'';
  };
  let last='';
  function tick(){
    const view={draft:visible('#storeDraft'),text:visible('#storeAnswer .heard'),
      stage:visible('#storeAnswer .stage'),answer:visible('#storeAnswer .conclusion'),
      notice:visible('#storeAnswer .guidance'),label:visible('#talk'),list:visible('.resultsLine')};
    const key=JSON.stringify(view);
    if(last!==key){
      const t=now(), s=KeyMindStore.snapshot();
      const row={t,...view,total:s.total,selected:s.selected,picks:s.picks,
        committed:KeyMindHistory.list()[0]?.messages.length||0};
      events.push(row);
      requestAnimationFrame(()=>row.paint=now());
      last=key;
    }
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}"""


def measure(pw, url, path, duration, enabled):
    print('预览开关', enabled, flush=True)
    flags = ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream',
             '--use-file-for-fake-audio-capture='+str(path.resolve())+'%noloop']
    with pw.chromium.launch(channel='chrome', headless=True, args=flags) as browser:
        page = browser.new_page(viewport={'width':1440, 'height':900})
        page.on('pageerror', lambda exc: print('页面异常', exc.name))
        page.goto(url)
        page.locator('#talk').wait_for()
        toggle = page.locator('#storePreview')
        assert not toggle.is_checked()
        if enabled:
            toggle.check()
        page.evaluate(PROBE)
        page.locator('#talk').click()
        page.wait_for_timeout(duration+1800)
        data = page.evaluate("""() => ({times,events,requests,
          rows:KeyMindHistory.list()[0]?.messages.map(row=>[row.kind,row.text,row.summary.split('\\n')[0]])})""")
        if page.locator('#talk').inner_text()=='结束语音':
            page.locator('#talk').click()
        return data


def describe(data):
    groups = []
    for t in data['times']:
        if groups and t-groups[-1][1]<1100:
            groups[-1][1] = t
        else:
            groups.append([t-10,t])
    print('有声起止 ms',groups,flush=True)
    rows = data.get('rows') or []
    events = [row for row in data['events'] if 'paint' in row]
    drafts = [row for row in events if row['draft']]
    if groups:
        start, end = groups[0]
        print('长句发声后首次文字 ms', next((r['paint']-start for r in events if r['draft'] or r['text']), None))
        for row in drafts:
            print('草稿',row['paint']-start,'ms',row['draft'])
        print('长句期间状态',[(r['paint']-start,r['committed'],r['total'],r['selected'],r['picks'])
                            for r in events if start<=r['paint']<=end])
    print('逐句末声到完整转写及答复的耗时，单位毫秒。以读到 DOM 后下一帧近似绘制。')
    if len(groups)==len(rows)==len(PHRASES):
        for i, ((_,end),(kind,text,summary)) in enumerate(zip(groups,rows),1):
            first = next((r['paint']-end for r in events if text in r['text']), None)
            final = next((r for r in events if r['committed']==i), None)
            print(i,first,final['paint']-end if final else None,kind,text,summary)
            if final:
                print('候选、选中和对比',final['total'],final['selected'],final['picks'])
    else:
        print('有声段和历史未能逐条对应，请检查轨迹', events, rows)
    previews = [r for r in data['requests'] if r['url']=='/api/speech/finish']
    print('额外前缀请求',len(previews),'成功',sum(r.get('status')==200 for r in previews))
    print('按本机请求核对。取消前已发送的音频可能已计费。',data['requests'],flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port', type=int, required=True)
    args = parser.parse_args()
    if not 1 <= args.live_port <= 65535:
        parser.error('请指定本机服务端口')
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        path, duration = build_track(directory)
        for enabled in (True,False):
            describe(measure(pw, f'http://127.0.0.1:{args.live_port}/', path, duration, enabled))


if __name__ == '__main__':
    main()

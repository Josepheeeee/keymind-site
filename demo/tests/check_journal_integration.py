"""整页验证语音片段 → 实际断句 → 模拟识别和意图 → 页面提交 → 录音复盘。"""
from pathlib import Path
import sys
import threading

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.asr import Utterance
from demo.server import DemoServer

# 只替换浏览器的采音源；使用产品 speech.js 的真实请求队列及 WAV 封装。
SYNTHETIC = """() => {
  const track = {stop(){}};
  window.captures = 0;
  Object.defineProperty(navigator,'mediaDevices',{value:{getUserMedia:async () => {
    captures++;
    return {getTracks:()=>[track],getAudioTracks:()=>[track]};
  }}});
  window.AudioContext = class {
    sampleRate=16000;
    audioWorklet={addModule:async()=>{}};
    async resume() {}
    async close() {}
    createMediaStreamSource(){return {connect(){},disconnect(){}};}
  };
  window.AudioWorkletNode = class {
    constructor() {
      const send=(value,final=false) => this.port.onmessage({
        data:{pcm:new Int16Array(final?0:1600).fill(value).buffer,final}});
      this.port={postMessage:()=>send(0,true)};
      window.say = value => {
        for(let i=0;i<5;i++) send(0);
        send(value); send(value);
        for(let i=0;i<7;i++) send(0);
      };
    }
    connect(){}
    disconnect(){}
  };
}"""
WORDS = {500:'预算五百，想要无线的', 600:'还要独立数字区', 700:'结束语音', 800:'还是五百以内'}


def transcribe(pcm):
    # 每段开头只应保留两块静音。仅返回测试数据，不进行任何联网请求。
    assert len(pcm) == 35200 and not any(pcm[:6400])
    return WORDS[int.from_bytes(pcm[6400:6402], 'little')]


def answer(payload):
    return {
        WORDS[500]: {'max':500, 'wireless':'must'},
        WORDS[600]: {'numpad':True},
        WORDS[800]: {'max':500},
    }[payload['本次输入']]


def check(browser, base, width):
    page = browser.new_page(viewport={'width':width, 'height':900})
    page.set_default_timeout(6000)
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(base)
               else (errors.append('非本机请求'), route.abort()))
    page.add_init_script('('+SYNTHETIC+')()')
    ui = page.locator
    page.goto(base)
    expect(ui('#storePrivacy')).to_contain_text('7 天')
    assert page.evaluate('captures===0')
    ui('#talk').click()
    page.wait_for_function('typeof say==="function"')
    for value, wanted in [(500, '310 款'), (600, '102 款'), (800, '当前条件没有变化'), (700,'语音已结束')]:
        page.evaluate('v => say(v)',value)
        expect(ui('#storeAnswer')).to_contain_text(wanted)
    ui('.guide-dock .journal').click()
    expect(ui('#journalClip option')).to_have_count(4)
    for index, value in enumerate((700,800,600,500)):
        # 片段列表按提交时间倒序。核对精确 PCM，避免用时长巧合替代采音边界。
        ui('#journalClip').select_option(index=index)
        expect(ui('#journalTranscript')).to_have_text(WORDS[value])
        assert page.evaluate("""async value => {
          const res=await fetch(voiceJournal.querySelector('audio').src);
          const samples=new Int16Array(await res.arrayBuffer(),44);
          return samples.length===17600 && samples.every((s,i)=>s===(i>=3200 && i<6400 ? value : 0));
        }""", value)
        if value == 800:
            expect(ui('#journalHints')).to_contain_text('筛选条件未变化')
        if value == 500:
            expect(ui('#journalIntent')).to_contain_text('预算上限 500 元')
        if value == 600:
            expect(ui('#journalIntent')).to_contain_text('数字区 是')
    ui('#journalClose').click()
    page.reload()
    ui('.guide-dock .journal').click()
    expect(ui('#journalClip option')).to_have_count(4)
    ui('#journalEnabled').uncheck()
    ui('#journalClose').click()
    ui('#talk').click()
    page.wait_for_function('typeof say==="function"')
    page.evaluate('say(500)')
    expect(ui('#storeAnswer')).to_contain_text(WORDS[500])
    page.evaluate('say(700)')
    expect(ui('#storeAnswer')).to_contain_text('语音已结束')
    ui('.guide-dock .journal').click()
    expect(ui('#journalSession option')).to_have_count(1)
    expect(ui('#journalClip option')).to_have_count(4)
    ui('#journalEnabled').check()
    ui('#journalClose').click()
    ui('#store [data-act=guide]').click()
    ui('#conversations').click()
    ui('[data-delete]').last.click()
    ui('[data-erase]').click()
    ui('#close').click()
    ui('#journal').click()
    expect(ui('#voiceJournal')).to_contain_text('还没有')
    ui('#journalClose').click()
    ui('#conversations').click()
    ui('[data-private]').click()
    expect(ui('#journal')).to_be_hidden()
    ui('#handsFree').click()
    page.wait_for_function('captures===2')
    page.evaluate('say(500)')
    expect(ui('#reply')).to_contain_text('310 款')
    page.evaluate('say(700)')
    expect(ui('#reply')).to_contain_text('语音已结束')
    ui('#conversations').click()
    ui('[data-private]').click()
    ui('#journal').click()
    expect(ui('#voiceJournal')).to_contain_text('还没有')
    assert not errors, errors
    print(width, '合成采音、断句、筛选、结束语音、回放逐字节核对、关闭、历史删除、临时模式通过')
    page.close()


if __name__ == '__main__':
    def factory():
        return Utterance(remote=transcribe, pause_blocks=7)

    with DemoServer(0,'deepseek',factory,answer) as server, sync_playwright() as pw:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with pw.chromium.launch(channel='chrome',headless=True) as browser:
                for viewport in (1350,390):
                    check(browser,f'http://127.0.0.1:{server.server_port}/',viewport)
        finally:
            server.shutdown()
            thread.join()

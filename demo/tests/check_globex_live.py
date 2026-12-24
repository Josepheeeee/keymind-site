"""仅用合成样本和文件麦克风测试桌面。--live-port 会调用 DeepSeek 并计费。"""
import argparse
import sys
import tempfile
import wave
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from demo.experiments.phrase_replay import synth


def audio(folder):
    path=Path(folder)/'sequence.wav'
    with wave.open(str(path),'wb') as wav:
        wav.setparams((1,2,16000,0,'NONE',''))
        wav.writeframes(bytes(32000))
        for text in ('预算五百，必须无线','这个分贝是什么意思','还要带独立数字区的',
                     '我要买右边这把','加','左边那把也加上','对比一下','结束语音'):
            wav.writeframes(synth(folder,text))
            wav.writeframes(bytes(32000*3))
    return path


def run(browser,url,voice):
    page=browser.new_page(viewport={'width':1440,'height':900})
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(url)
    ui=page.locator
    ui('#talk').wait_for()
    field=ui('.guide-dock input')
    def ask(text,expected):
        field.fill(text)
        field.press('Enter')
        expect(field).to_be_enabled(timeout=18000)
        box=ui('#storeAnswer')
        print(text,box.inner_text().split('依据')[0],flush=True)
        expect(box).to_contain_text(expected)
        return page.evaluate('KeyMindStore.snapshot()')
    if not voice:
        ui('[data-open="0"]').first.click()
        ui('#detail [data-term="静音线性轴"]').last.focus()
        ask('你刚才说的这个是啥意思','按下去')
        ask('这款带不带独立数字区','没有独立数字区')
        ui('#detail [data-act=back]').click()
        assert ask('五百元以内还得是无线的','310 款')['total']==310
        assert ask('数字小键盘说的是什么呀','多行排列')['total']==310
        assert ask('加个要求吧，得能用数字小键盘','102 款')['total']==102
        assert ask('我刚才都提了哪些要求','500 元')['criteria']['numpad']
        assert ask('我还想要个白色的','白色')['criteria']['colors']==['白色']
        assert ask('右手边这把我要了','已选中')['selected']
        assert len(ask('加','加入对比')['picks'])==1
        assert len(ask('把左边的也加上','加入对比')['picks'])==2
        assert ask('对比一下','示例报价')['compare']
        assert ask('刚才我挑了哪两把放对比啦','对比栏里')['compare']
    else:
        ui('#talk').click()
        page.wait_for_function('KeyMindHistory.list()[0]?.messages?.length>=8 || !document.querySelector(".guide-dock input").disabled',timeout=65000)
        history=page.evaluate('KeyMindHistory.list()[0]?.messages||[]')
        for row in history:
            print(row['text'],row.get('kind'),row['summary'].splitlines()[0],flush=True)
        print('状态',ui('#storePrivacy').inner_text(),flush=True)
        expect(field).to_be_enabled(timeout=3000)
        ui('.guide-dock .journal').click()
        expect(ui('#journalClip option')).to_have_count(8)
        assert [row.get('kind') for row in history]==['filter','lookup','filter','select','add','add','compare','finish']
        assert '310 款' in history[0]['summary'] and '分贝' in history[1]['summary']
        assert '102 款' in history[2]['summary']
        final=page.evaluate('KeyMindStore.snapshot()')
        assert final['compare'] and len(final['picks'])==2
        for index in range(len(history)):
            ui('#journalClip').select_option(index=index)
            expect(ui('#journalTranscript')).to_have_text(history[-1-index]['text'])
        print('8 段录音、转写、主界面操作及历史对应',flush=True)
    assert not errors,errors


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port',type=int,required=True)
    parser.add_argument('--audio',action='store_true')
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        flags=['--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream']
        if args.audio:
            flags.append('--use-file-for-fake-audio-capture='+str(audio(directory))+'%noloop')
        with pw.chromium.launch(channel='chrome',headless=True,args=flags) as chrome:
            run(chrome,f'http://127.0.0.1:{args.live_port}/',args.audio)

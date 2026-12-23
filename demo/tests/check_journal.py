"""内存合成单声道 WAV，在隔离的浏览器中验证诊断界面及存储。无需服务、网络或麦克风。"""
from pathlib import Path
import tempfile

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'http://127.0.0.1:18999/'
FIXTURE = """() => {
  const wav = new DataView(new ArrayBuffer(3244));
  for (const [n,s] of [[0,'RIFF'],[8,'WAVEfmt '],[36,'data']])
    [...s].forEach((c,i)=>wav.setUint8(n+i,c.charCodeAt(0)));
  for(const [i,n] of [[4,3236],[16,16],[24,16000],[28,32000],[40,3200]]) wav.setUint32(i,n,true);
  for(const [i,n] of [[20,1],[22,1],[32,2],[34,16]]) wav.setUint16(i,n,true);
  for(let i=0; i<1600; i++) wav.setInt16(44+i*2, Math.round(1200*Math.sin(i/10)),true);
  const blob = new Blob([wav],{type:'audio/wav'});
  window.prepare = (id=0) => {
    const session = KeyMindJournal.begin({temporary:false,onError:()=>window.errors++});
    session.onClip({id,text:'转写样本<em>不执行</em>',blob,durationMs:100});
    return (conversationId='本机会话甲') => session.commit({
      conversationId, entries:[{id, final:true, interpretation:{actions:[{maxFen:50000}]}}],
      round:3, summary:'本地回复',stage:'筛选',beforeCount:1000,afterCount:620,page:'store'
    });
  };
  window.errors=0; window.changes=0;
  addEventListener('keymind-journal-change',()=>window.changes++);
}"""


def check(browser, width):
    page = browser.new_page(viewport={'width': width, 'height': 850})
    page.set_default_timeout(5000)
    unexpected = []
    page.on('pageerror', lambda error: unexpected.append(str(error)))
    page.route('**/*', lambda route: route.fulfill(content_type='text/html', body=
               '<meta name="viewport" content="width=device-width,initial-scale=1">')
               if route.request.url == ORIGIN else (unexpected.append('意外网络请求'), route.abort()))

    def load():
        page.goto(ORIGIN)
        page.add_style_tag(path=ROOT / 'voice-journal.css')
        page.add_script_tag(path=ROOT / 'voice-journal.js')
        page.evaluate(FIXTURE)

    def show():
        page.evaluate("KeyMindJournal.open({conversationId:'本机会话甲',temporary:false})")
        expect(dialog).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth && '
                             'voiceJournal.scrollWidth<=voiceJournal.clientWidth')

    def close():
        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)

    load()
    dialog = page.locator('#voiceJournal')
    assert page.evaluate('KeyMindJournal.enabled() && !KeyMindJournal.begin({temporary:true})')
    page.evaluate("KeyMindJournal.open({temporary:true})")
    expect(dialog).to_have_count(0)
    page.evaluate('window.discard = prepare()')
    show()
    expect(dialog).to_contain_text('还没有')
    toggle = dialog.get_by_role('checkbox')
    toggle.uncheck()
    assert page.evaluate('!KeyMindJournal.enabled() && changes===1 && !KeyMindJournal.begin({})')
    close()
    load()
    assert page.evaluate('!KeyMindJournal.enabled()')
    show()
    toggle.check()
    close()
    page.evaluate('window.discard = prepare()')
    show()
    toggle.uncheck()
    toggle.check()
    close()
    page.evaluate('discard()')
    show()
    expect(dialog).to_contain_text('还没有')
    close()
    page.evaluate("""async () => {
        const commit=prepare(3);
        await commit(); await commit();
        await prepare()('本机会话乙');
    }""")
    show()
    expect(dialog).to_contain_text('第 3 轮')
    expect(dialog).to_contain_text('转写样本<em>不执行</em>')
    expect(dialog.locator('em')).to_have_count(0)
    expect(dialog).to_contain_text('1000 → 620')
    expect(dialog).to_contain_text('预算')
    expect(dialog).to_contain_text('本地回复')
    page.wait_for_function("voiceJournal.querySelector('audio').duration === 0.1")
    assert page.evaluate("voiceJournal.querySelector('audio').paused")
    page.evaluate("voiceJournal.querySelector('audio').play()")
    dialog.get_by_label('正确原话').fill('纠正样本')
    dialog.get_by_label('实际想做什么').fill('意图样本')
    dialog.get_by_label('核对结果').select_option('intent')
    dialog.get_by_text('保存核对').click()
    expect(dialog).to_contain_text('已保存')
    close()
    load()
    show()
    expect(dialog.get_by_label('正确原话')).to_have_value('纠正样本')
    expect(dialog.get_by_label('实际想做什么')).to_have_value('意图样本')
    with page.expect_download() as download:
        dialog.get_by_text('下载汇总报告').click()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'report.md'
        download.value.save_as(path)
        report = path.read_text()
        assert '理解有误 | 1' in report and '共 1 段' in report
        secrets = ('转写样本', '纠正样本', '意图样本', '本地回复', '本机会话', 'audio/', 'blob:', 'data:')
        assert all(s not in report for s in secrets)
    page.once('dialog', lambda d: d.accept())
    dialog.get_by_text('清除此会话录音').click()
    expect(dialog).to_contain_text('已清除')
    close()
    show()
    expect(dialog.locator('audio')).to_have_count(1)
    page.once('dialog', lambda d: d.accept())
    dialog.get_by_text('清空全部录音').click()
    expect(dialog).to_contain_text('还没有')
    close()
    assert page.evaluate("""async () => {
      const commit = prepare();
      const added = commit();
      const deleted = KeyMindJournal.remove('本机会话甲');
      await added;
      return deleted;
    }""")
    show()
    expect(dialog).to_contain_text('还没有')
    close()
    page.evaluate('prepare()()')
    page.evaluate('() => { const now=Date.now(); Date.now=()=>now+7*86400000; }')
    assert page.evaluate('KeyMindJournal.prune()')
    show()
    expect(dialog).to_contain_text('还没有')
    close()
    # 模拟打开数据库卡住，将测试等待缩短到 5 毫秒。写超时后不能补写。
    assert page.evaluate("""async () => {
      const timer = window.setTimeout;
      window.setTimeout = (f,t)=>timer(f,t===4000 ? 5 : t);
      Object.defineProperty(window,'indexedDB',{configurable:true,value:{open:()=>({})}});
      return !(await prepare()()) && errors === 1;
    }""")
    load()
    show()
    expect(dialog).to_contain_text('还没有')
    close()
    page.evaluate("""() => {
      Object.defineProperty(window, 'indexedDB', {get(){throw new Error('存储被阻止')}});
    }""")
    assert not page.evaluate("KeyMindJournal.remove('本机会话甲')")
    page.evaluate("prepare()()")
    assert page.evaluate('errors===1')
    show()
    expect(dialog).to_contain_text('无法读取')
    close()
    assert not unexpected, unexpected
    page.close()
    print(width, '录音开关、临时隔离、回放、校对、脱敏报告、删除、过期和存储故障通过')


if __name__ == '__main__':
    with sync_playwright() as pw, pw.chromium.launch(channel='chrome', headless=True) as chrome:
        for viewport in (1350,390):
            check(chrome, viewport)

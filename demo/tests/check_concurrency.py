"""桌面并发回归。模拟浏览器连续转写，在回环服务上分别验证乱序回包和真实检索线程。"""
import sys
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.server import DemoServer


# 替换浏览器识别器，保留 speech.js 的分段、定稿与取消路径。每次都修订第 0 段。
SPEECH = """
(() => {
  const probe = window.probe = {calls:[], requests:[], replies:[]};
  probe.frames = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  probe.rankWorker = url => new URL(url, location.href).pathname.endsWith('/rank-worker.js');
  window.SpeechRecognition = class {
    start() {
      if (!this.continuous || !this.interimResults) throw Error('未启用连续临时转写');
      probe.calls.push('start');
      probe.mic = this;
      this.active = true;
    }
    send(text, final = false) {
      if (!this.active) throw Error('识别已停止');
      this.text = text;
      const result = [{transcript:text}];
      result.isFinal = final;
      this.onresult({resultIndex:0, results:[result]});
    }
    stop() {
      probe.calls.push('stop');
      // 只有用户点击“说完了”后才给终稿。此前的预览都来自临时转写。
      queueMicrotask(() => {
        this.send(this.text, true);
        this.active = false;
        this.onend();
      });
    }
    abort() {
      probe.calls.push('abort');
      this.active = false;
      queueMicrotask(() => this.onend());
    }
  };
})();
"""


# 故意滞留每次请求。保存独立快照，旧查询不能读到之后修改的预算。
DELAYED_WORKER = """
(() => {
  const NativeWorker = window.Worker;
  window.Worker = class FakeWorker extends EventTarget {
    constructor(url, options) {
      super();
      if (!probe.rankWorker(url)) return new NativeWorker(url, options);
    }
    postMessage(message) {
      const {type, id, criteria, products} = structuredClone(message);
      if (type === 'init') {
        this.products = products;
        return;
      }
      if (type !== 'search' || this.products?.length !== 1000) throw Error('检索未初始化');
      probe.requests.push({worker:this, id, criteria});
    }
    terminate() {}  // 仍允许送达取消前已在路上的消息。
  };
  probe.reply = async ([index, fail]) => {
    const {worker, id, criteria} = probe.requests[index];
    const data = fail ? {id, error:'已过期的查询失败'} :
      {id, ids:KeyMindEngine.rank(worker.products, criteria).map(p => p.id)};
    const event = new MessageEvent('message', {data});
    worker.onmessage?.(event);
    worker.dispatchEvent(event);
    await probe.frames();
    return data.ids?.length;
  };
})();
"""


# 不替代检索实现。保留原生 Worker 对象，旁听实际返回的编号，防止主线程回退掩盖错误。
REAL_WORKER = """
(() => {
  window.Worker = new Proxy(window.Worker, {
    construct(Target, args) {
      const worker = new Target(...args);
      if (probe.rankWorker(args[0])) worker.addEventListener('message', ({data}) => {
        if (Array.isArray(data.ids)) probe.replies.push({id:data.id, count:data.ids.length});
      });
      return worker;
    }
  });
  probe.measure = ({text, total, max, wireless, pair}) => new Promise((resolve, reject) => {
    const root = document.querySelector('#assistant');
    const get = selector => root.querySelector(selector);
    const matches = () => {
      const cards = [...root.querySelectorAll('#cards [data-id]')];
      return get('#count').textContent.trim() === total+' 款'
        && get('#filters [data-remove="maxFen"]')?.textContent.includes(String(max))
        && !!get('#filters [data-remove="wireless"]') === wireless
        && cards.map(c => c.dataset.id).join(',') === pair
        && cards.every(c => c.getClientRects().length);
    };
    const observer = new MutationObserver(async () => {
      if (!matches()) return;
      observer.disconnect();
      const dom = performance.now() - start;
      await probe.frames();
      const painted = performance.now() - start;
      clearTimeout(timer);
      if (!matches()) return reject(Error('两帧内被旧结果覆盖'));
      resolve({dom, painted});
    });
    const timer = setTimeout(() => {
      observer.disconnect();
      reject(Error('未看到预期的 '+total+' 款，当前 '+get('#count').textContent));
    }, 5000);
    observer.observe(root, {subtree:true, childList:true, characterData:true, attributes:true});
    const start = performance.now();
    probe.mic.send(text);
  });
})();
"""


def listening(page):
    assert page.evaluate('probe.calls') == ['start'], '尚未手动结束时，识别器已中断或重启'
    expect(page.locator('#assistant #historyCount')).to_be_empty()


def check_reordering(page, ui):
    def partial(text, index, max_fen, wireless=None):
        page.evaluate('text => probe.mic.send(text)', text)
        page.wait_for_function('n => probe.requests.length >= n', arg=index + 1)
        requests = page.evaluate('probe.requests.map(({id, criteria}) => ({id, ...criteria}))')
        assert len(requests) == index + 1, requests
        assert len({row['id'] for row in requests}) == len(requests), requests
        assert requests[index]['maxFen'] == max_fen, requests
        assert requests[index].get('wireless') == wireless, requests
        expect(ui.locator('#filters [data-remove="maxFen"]')).to_contain_text(str(max_fen // 100))
        expect(ui.locator('#filters [data-remove="wireless"]')).to_have_count(int(bool(wireless)))
        expect(ui.locator('#count')).to_have_text('筛选中')
        expect(ui.locator('#cards [data-id]:visible')).to_have_count(0)
        expect(ui.locator('#searchStatus')).to_contain_text('正在')
        expect(ui.locator('#liveTotal')).to_have_text('筛选中')
        displayed = ui.locator('#liveList [data-sku]').evaluate_all(
            'nodes=>nodes.map(n=>KeyMindCatalog.find(p=>p.id===n.dataset.sku))')
        assert displayed and all(p['priceFen']<=max_fen and (not wireless or p['wireless']) for p in displayed)
        listening(page)

    def current():
        expect(ui.locator('#count')).to_have_text('513 款')
        expect(ui.locator('#filters [data-remove="maxFen"]')).to_contain_text('450')
        cards = ui.locator('#cards [data-id]:visible')
        expect(cards).to_have_count(2)
        for index, key in enumerate(['K01', 'K05']):
            expect(cards.nth(index)).to_have_attribute('data-id', key)
        listening(page)
        return ui.locator('#searchStatus, #feedback').all_text_contents()

    partial('五百元以内', 0, 50000)
    expect(ui.locator('#searchStatus')).to_contain_text('继续核对')
    listening(page)
    partial('五百元以内，改到四百五十元', 1, 45000)
    assert page.evaluate('probe.reply([1, false])') == 513
    status = current()
    assert page.evaluate('probe.reply([0, false])') == 620
    assert current() == status, '旧成功回包覆盖了新状态'
    page.evaluate('probe.reply([0, true])')
    assert current() == status, '旧失败回包覆盖了新状态'

    partial('五百元以内，改到四百五十元，必须无线', 2, 45000, 'must')
    ui.locator('#cancel').click()
    assert page.evaluate('probe.calls') == ['start', 'abort']
    assert page.evaluate('probe.reply([2, false])') == 241
    expect(ui.locator('#count')).to_have_text('1000 款')
    expect(ui.locator('#filters [data-remove]')).to_have_count(0)
    expect(ui.locator('#cards [data-id]:visible')).to_have_count(0)
    expect(ui.locator('#historyCount')).to_be_empty()
    print('已验证改口期间持续监听、旧成功及失败回包、取消后晚到的结果')


def check_retry(page, ui):
    # 最新请求失败仍允许继续说话。重试后先收到尾句，再到达正确候选。
    page.evaluate("probe.mic.send('五百元以内')")
    page.evaluate("probe.reply([0,true])")
    expect(ui.locator('#count')).to_have_text('待重试')
    expect(ui.locator('#cards [data-id]:visible')).to_have_count(0)
    listening(page)
    ui.locator('#retrySearch').click()
    expect(ui.locator('#count')).to_have_text('筛选中')
    listening(page)
    ui.locator('#speak').click()
    expect(ui.locator('#historyCount')).to_be_empty()
    assert page.evaluate('probe.calls') == ['start','stop']
    assert page.evaluate('probe.reply([1,false])') == 620
    expect(ui.locator('#count')).to_have_text('620 款')
    expect(ui.locator('#cards [data-id]:visible').nth(1)).to_have_attribute('data-id', 'K05')
    expect(ui.locator('#historyCount')).to_have_text('1')
    page.evaluate('probe.reply([1,false])')
    expect(ui.locator('#historyCount')).to_have_text('1')
    print('重试时持续监听，最后一次检索完成后只确认一次')


def check_worker(page, ui):
    steps = [
        ('五百元以内', 620, 500, False, 'K01,K05'),
        ('必须无线', 310, 500, True, 'K01,K02'),
        ('改到四百五十元', 241, 450, True, 'K01,K03'),
        ('取消无线要求', 513, 450, False, 'K01,K05'),
    ]
    text = ''
    for phrase, total, maximum, wireless, pair in steps:
        text = text + '，' + phrase if text else phrase
        before = page.evaluate('probe.replies.length')
        timing = page.evaluate('step => probe.measure(step)', {
            'text': text, 'total': total, 'max': maximum, 'wireless': wireless, 'pair': pair,
        })
        replies = page.evaluate('n => probe.replies.slice(n)', before)
        assert replies and replies[-1]['count'] == total, ('未收到对应的真实 Worker 回包', replies)
        expect(ui.locator('#liveTotal')).to_have_text(f'{total} 款')
        if total==241:
            expect(ui.locator('#liveList [data-sku="K05"]')).to_have_count(0)
        if total==513:
            expect(ui.locator('#liveSummary')).to_contain_text('272')
            expect(ui.locator('#liveList [data-sku="K05"]')).to_contain_text('新入选')
        listening(page)
        print(f"{phrase}　{total} 款　正确 DOM {timing['dom']:.1f} ms　再等两帧共 {timing['painted']:.1f} ms")
    ui.locator('#speak').click()
    expect(ui.locator('#historyCount')).to_have_text('1')
    expect(ui.locator('#count')).to_have_text('513 款')
    assert page.evaluate('probe.calls') == ['start', 'stop']
    print('真实 Worker 检索通过。以上是单次模拟转写到页面更新的时间，不含采音和识别。')
    ui.locator('#mic').click()
    expect(ui.locator('#state')).to_have_text('正在聆听')
    page.evaluate("probe.mic.send('听听右边这款')")
    assert page.evaluate('KeyMindSound.activeId') is None
    page.evaluate("probe.mic.send('听听右边这款',true)")
    page.wait_for_function("KeyMindSound.activeId==='K05'")
    assert page.evaluate("probe.mic.active")
    ui.locator('#cancel').click()
    assert page.evaluate('KeyMindSound.activeId') is None
    expect(ui.locator('#count')).to_have_text('513 款')
    print('模拟语音定稿触发 K05 试听，持续监听，取消时停止，保留筛选结果')


def run(browser, port, worker_script, case):
    page = browser.new_page(viewport={'width': 1440, 'height': 960})
    page.set_default_timeout(5000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        page.add_init_script(script=SPEECH + worker_script)
        page.goto(f'http://127.0.0.1:{port}/')
        page.locator('#store [data-act=guide]').click()
        ui = page.locator('#assistant')
        expect(ui.locator('#mode')).to_contain_text('浏览器识别')
        expect(ui.locator('#count')).to_have_text('1000 款')
        ui.locator('#mic').click()
        expect(ui.locator('#state')).to_have_text('正在聆听')
        listening(page)
        case(page, ui)
        assert not errors, errors
    finally:
        page.close()


def main():
    with DemoServer(0, 'browser') as server, sync_playwright() as pw:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            browser = pw.chromium.launch(channel='chrome', headless=True)
            try:
                run(browser, server.server_port, DELAYED_WORKER, check_reordering)
                run(browser, server.server_port, DELAYED_WORKER, check_retry)
                run(browser, server.server_port, REAL_WORKER, check_worker)
            finally:
                browser.close()
            assert not server.recordings
        finally:
            server.shutdown()
            worker.join()


if __name__ == '__main__':
    main()

from playwright.sync_api import sync_playwright
from pathlib import Path
import statistics
root = Path(__file__).resolve().parents[2]
def visit(width):
    page = browser.new_page(viewport=dict(width=width,height=900), device_scale_factor=1)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text[:260]) if msg.type == 'error' else None)
    page.on("request", lambda r: errors.append(r.url) if r.url.startswith('http') else None)
    page.goto((root/'语音优先评审.html').as_uri())
    def check(expected):
        actual = ''.join(page.locator('#list [data-id]').evaluate_all('(els) => els.map(el=>el.dataset.id)'))
        assert actual == expected,(actual,expected)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    def phrase(n):
        page.locator('#phrases button').nth(n).click()
    def press(s):
        page.locator(s).click()
    check('甲乙丙丁戊')
    press('[data-id="甲"] button')
    press('[data-id="丁"] button')
    phrase(0); check('甲乙丙丁戊')
    phrase(1); check('甲乙丙戊')
    phrase(2); check('甲乙丙')
    phrase(3); check('丙')
    phrase(4); check('丙戊')
    page.mouse.move(0,0)
    press('#undo'); check('丙')
    press('#chips [aria-label="取消无线要求"]'); check('丙戊')
    press('#mic'); assert page.locator('#summary').inner_text() == '正式提交 1 次'
    phrase(2); check('丙')
    press('#cancel'); check('丙戊')
    press('#type'); page.fill('#text','不要无线');press('#send');check('丙戊')
    assert page.locator('#summary').inner_text() == '正式提交 1 次'
    page.fill('#text','250 元以内，必须无线'); press('#send');check('')
    assert page.locator('#summary').inner_text() == '正式提交 2 次'
    press('#reset');check('甲乙丙丁戊')
    assert page.locator('#picks').inner_text().split() == ['甲','丁']
    press('#mic'); press('#type'); assert page.locator('#text').input_value()=='五百…'
    page.keyboard.press('Escape'); check('甲乙丙丁戊')
    assert not errors,errors
    print('PASS',width,'单项删除、空结果、恢复、对比保留、整轮取消、文字接管通过')
    if width==1440:
        elapsed = page.evaluate("""async () => {
          const buttons=document.querySelectorAll('#phrases button')
          buttons[3].click()
          const times = []
          const next = () => new Promise(r=>requestAnimationFrame(r))
          for(let i=0;i<66;i++){
            await next()
            const t = performance.now()
            buttons[i%2?4:2].click()
            await next()
            await next()
            if(i>=6) times.push(performance.now()-t)
          }
          return times
        }""")
        print('60 次模拟，点击至两次动画帧回调，毫秒 P50',statistics.median(elapsed),'P95',sorted(elapsed)[56])
    page.close()
with sync_playwright() as p:
    browser = p.chromium.launch(channel='chrome', headless=True)
    print('Chrome',browser.version)
    visit(1440)
    browser.close()

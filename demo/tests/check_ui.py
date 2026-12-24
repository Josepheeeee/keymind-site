"""可选桌面验收。默认直接打开本地 HTML，不申请设备权限。"""
import argparse
import json
import math
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]


def enter(page):
    page.locator('#store [data-act=guide]').click()
    assistant = page.locator('#assistant')
    expect(assistant).to_be_visible()
    expect(assistant.locator('#welcome')).to_be_visible()
    expect(assistant.locator('#count')).to_have_text('1000 款')
    expect(assistant.locator('#cards [data-id]:visible')).to_have_count(0)
    return assistant


def check(page):
    assistant = enter(page)
    filters = assistant.locator('#filters')

    def submit(text):
        field = assistant.locator('#text')
        if not field.is_visible():
            assistant.locator('#type').click()
        field.fill(text)
        field.press('Enter')

    def result(count, **criteria):
        # 全量排序与主双卡分别核对。无偏好也没有连接限制时，保留一种有线选项。
        expect(assistant.locator('#count')).to_have_text(f'{count} 款')
        actual = page.evaluate("""criteria => {
          const full = {...KeyMindEngine.initial(), ...criteria};
          const rows = KeyMindEngine.rank(KeyMindCatalog, full);
          return {count:rows.length, ids:KeyMindEngine.pair(rows, full).map(p=>p.id)};
        }""", criteria)
        assert actual['count'] == count, (criteria, actual)
        right = {620:'K05', 310:'K02', 241:'K03', 513:'K05'}
        if count in right and not criteria.get('preferences'):
            assert actual['ids'] == ['K01', right[count]], actual
        cards = assistant.locator('#cards [data-id]:visible')
        expect(cards).to_have_count(len(actual['ids']))
        for index, key in enumerate(actual['ids']):
            expect(cards.nth(index)).to_have_attribute('data-id', key)
        for key in ['maxFen', 'minFen', 'wireless']:
            chip = filters.locator(f'[data-remove="{key}"]')
            if key not in criteria:
                expect(chip).to_have_count(0)
            else:
                label = '无线' if key == 'wireless' else str(criteria[key] // 100)
                expect(chip).to_contain_text(label)

    assistant.locator('#play').click()
    result(620, maxFen=50000)
    result(310, maxFen=50000, wireless='must')
    result(241, maxFen=45000, wireless='must')
    result(513, maxFen=45000)
    assistant.locator('#undo').click()
    result(241, maxFen=45000, wireless='must')
    assistant.locator('#cancel').click()
    expect(assistant.locator('#count')).to_have_text('1000 款')
    expect(filters.locator('[data-remove]')).to_have_count(0)

    # 在模拟语音中手动删掉无线，再补充文字。旧转写不能将无线加回来。
    assistant.locator('#play').click()
    result(310, maxFen=50000, wireless='must')
    filters.locator('[data-remove="wireless"]').click()
    result(620, maxFen=50000)
    submit('改到450元')
    result(513, maxFen=45000)
    submit('必须无线')
    result(241, maxFen=45000, wireless='must')
    for text in ['取消那个，就选左边', '改到500，取消那个']:
        submit(text)
        result(241, maxFen=45000, wireless='must')
        expect(assistant.locator('#feedback')).to_contain_text('哪一项')
        expect(assistant.locator('#dialog')).to_be_hidden()
    submit('取消无线要求')
    result(513, maxFen=45000)
    submit('撤销上一步')
    result(241, maxFen=45000, wireless='must')
    submit('最高100元')
    result(0, maxFen=10000, wireless='must')
    filters.locator('[data-remove="maxFen"]').click()
    result(602, wireless='must')
    assistant.locator('#reset').click()
    submit('400到600元')
    submit('改成五百')
    expect(assistant.locator('#feedback')).to_contain_text('还是只看')
    result(293, minFen=40000, maxFen=60000)
    assistant.locator('#reset').click()
    submit('五百以内，必须无线，安静和便宜都要')
    result(310, maxFen=50000, wireless='must', preferences=['quiet', 'price'],
           equalPriorityGroups=[['quiet', 'price']])
    assistant.locator('#reset').click()
    expect(filters.locator('[data-remove]')).to_have_count(0)
    expect(assistant.locator('#count')).to_have_text('1000 款')


def timing(page):
    enter(page)
    # 只测页面。两次 requestAnimationFrame 用作下一帧重绘机会的近似值。
    results = page.evaluate("""async () => {
      const root = document.querySelector('#assistant');
      const click = i => root.querySelector('[data-example="'+i+'"]').click();
      const frame = () => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      const chip = key => root.querySelector('#filters [data-remove="'+key+'"]');
      const count = () => root.querySelector('#count').textContent.trim();
      const rows = [];
      for(let i=0;i<35;i++) {
        click(0);click(1);
        await frame();
        if(count()!=='310 款'||!chip('wireless')) throw Error('起始条件不符 '+count());
        const row = [];
        for(const [index,expected,pair] of [[2,'241 款','K01,K03'],[3,'513 款','K01,K05']]) {
          const t = performance.now();
          click(index);
          await frame();
          row.push(performance.now()-t);
          const ids = [...root.querySelectorAll('#cards [data-id]')].map(x=>x.dataset.id).join(',');
          if(count()!==expected || ids!==pair || !!chip('wireless')!==(index===2)
             || !chip('maxFen')?.textContent.includes('450')) {
            throw Error('候选或条件不符 '+count()+' '+ids);
          }
        }
        if(i>=5) rows.push(row);
      }
      return rows;
    }""")
    for index, action in enumerate(('改到450元', '取消无线')):
        times = sorted(row[index] for row in results)
        print(action, json.dumps({f'P{q}': round(times[math.ceil(q*len(times)/100)-1], 1)
                                for q in [50, 95]}), 'ms', len(times), '次')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--measure', action='store_true')
    parser.add_argument('--channel', default='chrome')
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.channel, headless=True)
        print(browser.version)
        page = browser.new_page(viewport={'width': 1440, 'height': 960})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto((ROOT / 'index.html').as_uri())
        check(page)
        if args.measure:
            page.reload()
            timing(page)
        assert not errors, errors
        browser.close()
        print('桌面交互通过')


if __name__ == '__main__':
    main()

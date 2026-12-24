"""桌面整站回归，直接打开本地首页。仅用示例和文字，不申请麦克风权限。"""
import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


INDEX = Path(__file__).resolve().parents[1] / 'index.html'
# 目录位置与按钮的 data-choose 对应。手选顺序和助手结果分别核对名称、商品编号。
BOARDS = {0: '雾白 75', 1: '暮蓝 98', 2: '砂岩 65', 4: '紫藤 98',
          99: '极夜 104', 999: '霜华·银灰 104'}
PREVIEW_COUNTS = [620, 310, 241, 513]


def check(page):
    store = page.locator('#store')
    assistant = page.locator('#assistant')
    items = store.locator('#results .item h2')
    query = store.locator('#query')
    slots = store.locator('.shelf .slot')
    columns = store.locator('#main .modelLine [data-replace]')
    dialog = assistant.locator('#dialog')

    def enter():
        store.locator('[data-act=guide]').click()
        expect(assistant).to_be_visible()
        expect(store).to_be_hidden()

    def back():
        assistant.locator('#backStore').click()
        expect(store).to_be_visible()
        expect(assistant).to_be_hidden()

    def ids(selector, expected):
        cards = assistant.locator(selector + ' [data-id]')
        expect(cards).to_have_count(len(expected))
        for index, key in enumerate(expected):
            expect(cards.nth(index)).to_have_attribute('data-id', key)

    def picked(expected):
        assistant.locator('#compare').click()
        expect(dialog).to_be_visible()
        ids('#dialog', expected)
        assistant.locator('#close').click()

    def check_filtered_list():
        expect(query).to_have_value('98')
        expect(store.locator('[data-filter="带数字区"]')).to_have_attribute('aria-pressed', 'true')
        expect(items.nth(0)).to_have_text(BOARDS[1])
        expect(items.nth(1)).to_have_text(BOARDS[4])

    # 初次仅渲染 9 款。按编号精确查找，不能把 K100 和 K1000 混在一起。
    expect(store).to_be_visible()
    expect(assistant).to_be_hidden()
    expect(items).to_have_count(9)
    expect(store.locator('.resultsLine')).to_contain_text('1000 款')
    expect(store.locator('.openItem[data-open="9"]')).to_have_count(0)
    store.locator('#moreItems').click()
    expect(store.locator('.openItem[data-open="9"]')).to_be_visible()
    query.fill('K100')
    expect(items).to_have_text([BOARDS[99]])
    expect(store.locator('.openItem[data-open="99"]')).to_be_visible()
    query.fill('K1000')
    expect(items).to_have_text([BOARDS[999]])
    store.locator('.openItem[data-open="999"]').click()
    detail = store.locator('#detail')
    expect(detail).to_be_visible()
    expect(detail.locator('#detailTitle')).to_have_text(BOARDS[999])
    expect(detail.locator('.price')).to_contain_text('429')
    detail.locator('[data-choose="999"]').click()
    expect(detail).to_be_hidden()
    store.locator('[data-filter="无数字区"]').click()
    expect(items).to_have_count(0)
    expect(slots).to_have_text([BOARDS[999]])
    store.locator('.zero [data-act=reset]').click()
    expect(query).to_have_value('')
    expect(items).to_have_count(9)
    expect(slots).to_have_text([BOARDS[999]])
    store.locator('[data-act=clear]').click()
    store.locator('[data-filter="无线"]').click()
    expect(store.locator('.openItem[data-open="4"]')).to_have_count(0)
    expect(store.locator('.openItem[data-open="5"]')).to_be_visible()
    store.locator('[data-filter="全部"]').click()
    store.locator('[data-specs="1"]').click()
    expect(store.locator('.itemSpecs')).to_have_count(9)
    store.locator('[data-specs="0"]').click()

    # 配件仍走各自的固定对话，不串入键盘助手。
    guide = page.locator('#guideDemo')
    for category, names, label in [
        (1, ['森野', '日落', '雾蓝'], '暖色系'),
        (2, ['薄荷轴', '紫藤轴', '琥珀轴'], '段落'),
    ]:
        store.locator(f'nav [data-cat="{category}"]').click()
        expect(items).to_have_text(names)
        store.locator(f'[data-filter="{label}"]').click()
        expect(items).to_have_text([names[1]])
        store.locator('[data-act=guide]').click()
        expect(assistant).to_be_hidden()
        expect(guide).to_be_visible()
        expect(guide.locator('.modelLine [data-replace]')).to_have_text(names[:2])
        if category == 2:
            expect(guide.locator('.chart polyline')).to_have_count(2)
        guide.locator('header [data-guide=close]').click()
        expect(guide).to_be_hidden()
        expect(items).to_have_text([names[1]])
    store.locator('nav [data-cat="0"]').click()
    expect(items).to_have_count(9)

    # 总览进入助手，模拟回放暂停时只做预览，取消不应产生记录或手选。
    enter()
    expect(assistant.locator('#count')).to_have_text('1000 款')
    assistant.locator('#play').click()
    for count in PREVIEW_COUNTS:
        expect(assistant.locator('#count')).to_have_text(f'{count} 款')
    assistant.locator('#cancel').click()
    expect(assistant.locator('#count')).to_have_text('1000 款')
    expect(assistant.locator('#historyCount')).to_be_empty()
    back()
    expect(slots).to_have_count(0)

    # 只看带数字区的 98 键，手选并交换。进入助手后必须沿用左右列。
    query.fill('98')
    store.locator('[data-filter="带数字区"]').click()
    check_filtered_list()
    for index in [1, 4]:
        store.locator(f'#results [data-choose="{index}"]').click()
    expect(slots).to_have_text([BOARDS[1], BOARDS[4]])
    store.locator('[data-act=compare]').click()
    expect(columns).to_have_text([BOARDS[1], BOARDS[4]])
    store.locator('[data-act=swap]').click()
    expect(columns).to_have_text([BOARDS[4], BOARDS[1]])
    store.locator('#only').check()
    enter()
    ids('#cards', ['K05', 'K02'])
    picked(['K05', 'K02'])

    # 两款之外也要能找回。K01、K03 都不在入口的筛选和手选中。
    for index, count in enumerate(PREVIEW_COUNTS[:3]):
        assistant.locator(f'[data-example="{index}"]').click()
        expect(assistant.locator('#count')).to_have_text(f'{count} 款')
    ids('#cards', ['K01', 'K03'])
    assistant.locator('#history').click()
    history = dialog.locator('.history-row')
    expect(history).to_have_count(3)
    expect(history.first).to_contain_text('450')
    expect(history.first).to_contain_text('雾白 75 / 砂岩 65')
    assistant.locator('#close').click()
    picked(['K05', 'K02'])

    # 取消替换并退出，不能写回候选，也不能丢掉只看差异。
    assistant.locator('#applyPair').click()
    confirm = dialog.locator('[data-confirm-pair]')
    expect(confirm).to_be_visible()
    assistant.locator('#close').click()
    picked(['K05', 'K02'])
    back()
    expect(columns).to_have_text([BOARDS[4], BOARDS[1]])
    expect(store.locator('#only')).to_be_checked()

    # 改用打字并明确确认，这次才把两列带回原对比页。
    enter()
    ids('#cards', ['K05', 'K02'])
    assistant.locator('#type').click()
    assistant.locator('#text').fill('500以内，必须无线，改到450')
    assistant.locator('#text').press('Enter')
    ids('#cards', ['K01', 'K03'])
    assistant.locator('#applyPair').click()
    confirm.click()
    expect(assistant).to_be_hidden()
    expect(columns).to_have_text([BOARDS[0], BOARDS[2]])
    store.locator('[data-act=overview]').click()
    check_filtered_list()
    expect(slots).to_have_text([BOARDS[0], BOARDS[2]])

    # 左槽清空后，助手往返和补选都不能让原右槽移到左侧。
    store.locator('.shelf [data-remove="0"]').click()
    expect(store.locator('.shelf [data-remove="1"]')).to_have_text(BOARDS[2])
    enter()
    picked(['K03'])
    back()
    check_filtered_list()
    expect(store.locator('.shelf [data-remove="1"]')).to_have_text(BOARDS[2])
    store.locator('#results [data-choose="1"]').click()
    expect(slots).to_have_text([BOARDS[1], BOARDS[2]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--channel', default='chrome')
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.channel, headless=True)
        page = browser.new_page(viewport={'width': 1440, 'height': 960})
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        try:
            page.goto(INDEX.as_uri())
            check(page)
            assert not errors, errors
            print('整站桌面交互通过', browser.version)
        finally:
            if errors:
                print('页面脚本异常', errors)
            browser.close()


if __name__ == '__main__':
    main()

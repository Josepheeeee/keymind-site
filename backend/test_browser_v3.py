"""构建前端后运行 python -m backend.test_browser_v3。使用本机真实台账和媒体。"""

import json
import os
import re
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import uvicorn


OUT = Path(".local/ui/v3")
BROWSE = "**/api/v1/catalog/browse"


@contextmanager
def site():
    # 仅在这个进程内配置测试环境，避免 .env 启动付费模型、语音或留存。
    os.environ.update(
        KEYMIND_CATALOG_V3=".local/experimental_v3/catalog_v3.db",
        KEYMIND_VOICE_LOG="0", KEYMIND_VOICE="0", KEYMIND_MEDIA_REVIEW="0",
        KEYMIND_MODEL="", KEYMIND_EMBEDDING_MODEL="", KEYMIND_RERANK_MODEL="",
    )
    from backend.composition import app

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = "http://127.0.0.1:" + str(sock.getsockname()[1])
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        try:
            while not server.started and thread.is_alive():
                time.sleep(0.05)
            assert server.started
            yield url
        finally:
            server.should_exit = True
            thread.join()


def voice_compare(page, url, listing, left, right):
    """仅为语音浮窗注入麦克风、识别和语义事件，比较的版本及录音来自真库。"""
    from playwright.sync_api import expect

    flags = page.request.get(url + "/api/v1/features").json()
    assert flags["catalogMode"] == "v3" and not flags["voiceLog"]
    ids = [row["versionId"] for row in (left, right)]
    pair = page.request.post(url + "/api/v1/catalog/versions", data={
        "requestId": "v3-check", "versionIds": ids, "compare": True,
    }).json()
    assert [item["versionId"] for item in pair["items"]] == ids
    page.route("**/api/v1/features", lambda r: r.fulfill(json={
        **flags, "voice": True, "voiceMode": "local", "voiceModel": "模拟转写", "semanticPreview": True,
    }))
    page.route("**/api/v1/voice/ticket", lambda r: r.fulfill(json={"ticket": "test"}))
    page.add_init_script("""
        navigator.mediaDevices.getUserMedia = async () => ({getTracks:()=>[]});
        window.AudioContext = class {
            state="running"; audioWorklet={addModule:async()=>{}};
            createMediaStreamSource(){return {connect(){}}}
            close(){}
        };
        window.AudioWorkletNode = class {port={};connect(){}};
        window.WebSocket = class {
            static OPEN=1; readyState=1; bufferedAmount=0;
            constructor(){window.socket=this;queueMicrotask(()=>this.onopen())}
            emit(data){this.onmessage({data:JSON.stringify(data)})}
            send(data){if (data.includes("ticket")) this.emit({type:"ready"})}
            close(){this.readyState=3}
        };
    """)

    def snapshots(route):
        body = route.request.post_data_json
        meta = {k: body[k] for k in ("requestId", "criteriaRevision", "viewActionRevision")}
        action = dict(kind="compare", actionKey="v3-pair", result={**pair, "criteria": {}})
        if "试听" in body["transcript"]:
            assert body["compareIds"] == ids
            action = dict(kind="play", actionKey="v3-play", versionId=ids[1], name=right["name"])
        result = {**listing, **meta, "criteria": {}, "voiceAction": action}
        route.fulfill(content_type="text/event-stream", body=(
            "event: snapshot\ndata: " + json.dumps(result) + "\n\nevent: done\ndata: {}\n\n"
        ))

    page.route("**/catalog/preview/stream", snapshots)
    page.reload()
    expect(page.locator(".v3-card")).to_have_count(12)
    page.get_by_role("button", name="语音筛选").click()
    expect(page.locator(".voice-popover")).to_have_attribute("data-phase", "listening")
    page.evaluate("""socket.emit({type:'final', segmentId:0, revision:1,
        text:'对比两个版本', isFinal:true})""")
    panel = page.locator(".voice-compare-card")
    expect(panel).to_be_visible()
    columns = panel.locator(".voice-compare-item")
    expect(columns).to_have_count(2)
    for i in (0, 1):
        column = columns.nth(i)
        expect(column.locator(".v3-art img")).to_be_visible()
        expect(column.locator(".voice-v3-chips")).to_contain_text("Gasket")
        expect(column).to_contain_text("视频参考")
    assert columns.evaluate_all("""cols => ['.v3-art','.voice-compare-name strong','.voice-v3-chips','.km-sound'].every(sel=>{
        const [l,r] = cols.map(c=>c.querySelector(sel).getBoundingClientRect());
        return Math.abs(l.top-r.top)<1 && l.right<=r.left;
    })""")
    expect(columns.first.locator("[data-listen]")).to_have_count(0)
    page.evaluate("""socket.emit({type:'final', segmentId:1, revision:2,
        text:'试听右边', isFinal:true})""")
    expect(columns.last.locator("[data-listen]")).to_have_attribute("data-playing", "true")
    expect(columns.last.locator("canvas")).to_be_visible()
    expect(page.locator(".v3-card canvas")).to_have_count(0)
    columns.last.locator("audio").evaluate("a=>a.pause()")
    expect(columns.last.locator("canvas")).to_have_count(0)


def check(browser, url, width):
    from playwright.sync_api import expect

    prefix = "desktop" if width == 1440 else "mobile"
    page = browser.new_page(viewport={"width": width, "height": 860}, locale="zh-CN")
    page.set_default_timeout(15000)
    errors, requests = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: errors.append((msg.text, msg.location)) if msg.type == "error" else None)
    page.on("request", lambda req: requests.append(req.url))
    # 等到模型发生绘制，避免只检查到一个尚未加载 GLB 的空 canvas。
    page.add_init_script("""{
        const gl = WebGL2RenderingContext.prototype, draw = gl.drawElements;
        gl.drawElements = function(...args) {
            this.canvas.draws = (this.canvas.draws || 0) + 1;
            return draw.apply(this,args);
        }
    }""")
    cards = page.locator(".v3-card")
    total = page.locator(".count")
    search = page.get_by_role("searchbox")
    popover = page.locator(".spec-popover:visible")
    drawer = page.get_by_role("dialog", name="版本详情", exact=True)

    def capture(name):
        assert not errors, errors
        overflow = page.evaluate("""() => [
            document.documentElement, ...document.querySelectorAll(
              '.v3-card,dialog[open],.matrix-v3,.spec-popover:popover-open,.voice-compare-card,.voice-compare-item'
            )].filter(el=>el.scrollWidth>el.clientWidth)
            .map(el=>[el.className,el.scrollWidth,el.clientWidth])""")
        assert not overflow, (name, overflow)
        page.screenshot(path=OUT / f"{prefix}_{name}.png", animations="disabled")
        print(width, name, "OK", flush=True)

    def drawn(selector):
        page.wait_for_function("""selector => {
            const canvas = document.querySelector(selector);
            return canvas?.dataset.ready && canvas.draws > 30;
        }""", arg=selector)

    def browse(action):
        with page.expect_response(BROWSE) as response:
            action()
        assert response.value.ok, response.value.status
        data = response.value.json()
        if data["items"]:
            expect(cards.first).to_have_attribute("data-id", data["items"][0]["versionId"])
        if data["categoryStatus"] == "ready":
            expect(total).to_contain_text(f"{data['total']:,} /")
        return data

    def by_id(item):
        return page.locator('.v3-card[data-id="' + item["versionId"] + '"]')

    def studio(card, item):
        img = card.locator(".v3-art img")
        expect(img).to_have_attribute("src", item["studioRenderUrl"])
        expect(img).to_have_css("object-fit", "contain")
        expect(card.locator(".v3-art")).to_have_css("background-color", "rgb(255, 255, 255)")
        assert img.evaluate("async el=>{await el.decode(); return [el.naturalWidth,el.naturalHeight]}") == [960, 600]

    listing = browse(lambda: page.goto(url))
    assert listing["total"] == 1129 and all(row["simulated"] is False for row in listing["items"])
    expect(cards).to_have_count(12)
    expect(search).to_have_attribute("placeholder", "搜索型号、轴体、手感或特色（如 麻将音、彩屏、静音）")
    silent = next(item for item in listing["items"] if not item["audioClips"])
    recorded = next(item for item in listing["items"] if len(item["audioClips"]) > 1 and item["realPhotoUrl"])
    studio(cards.first, listing["items"][0])
    expect(by_id(silent)).to_contain_text("暂无同版实录")
    expect(by_id(silent).locator("audio,[data-listen]")).to_have_count(0)
    expect(page.locator(".v3-warning")).to_have_count(0)
    capture("grid")
    for model in ("Rainy 75", "AK820 Pro", "Crush 80"):
        hit = browse(lambda: search.fill(model))["items"][0]
        assert model in hit["name"] and "/studio/" in hit["studioRenderUrl"]
        studio(cards.first, hit)
    browse(lambda: search.clear())
    chip = cards.first.locator(".v3-chip").filter(has_text="Gasket")
    with page.expect_response("**/knowledge/lookup?*") as response:
        chip.click()
    lookup = response.value.json()
    assert lookup["query"] == "Gasket" and lookup["items"]
    expect(popover).to_contain_text(lookup["items"][0]["summary"])
    expect(popover).to_contain_text(lookup["items"][0]["sourceId"])
    expect(drawer).to_have_count(0)
    expect(total).to_contain_text("1,129 /")
    capture("popover")
    page.keyboard.press("Escape")
    expect(popover).to_have_count(0)
    chip.click()
    page.locator("h1").click()
    expect(popover).to_have_count(0)
    chip.click()
    filtered = browse(lambda: popover.get_by_text("按此条件筛选").click())
    assert 0 < filtered["total"] < 1129
    expect(popover).to_have_count(0)
    browse(lambda: page.locator(".catalog-filters button").filter(has_text="Gasket").click())
    page.get_by_label("调整条件").click()
    rail = page.locator(".rail")
    for title in ("轴体类型", "外壳材质", "结构", "连接细分", "带旋钮", "带小屏"):
        expect(rail.get_by_label(title, exact=True)).to_have_count(1)
    expect(rail).to_contain_text("真实商品台账 V3")
    with_screen = browse(lambda: rail.get_by_label("带小屏").check())
    # 台账允许缺证据的版本通过，不能假设每个条件都会改变总数。
    assert with_screen["items"][0]["coreSpecs"]["has_screen"]["value"] is True
    print(width, "hasScreen", with_screen["total"], flush=True)
    expect(page.locator('.catalog-filters [data-field="hasScreen"]')).to_be_visible()
    rainy = browse(lambda: search.fill("Rainy 75"))
    uncertain = next(row for row in rainy["items"] if "has_screen" in row["unknownCoreFields"])
    assert uncertain["matchTier"] == "lenient_unknown" and uncertain["unknownWarnings"]
    expect(by_id(uncertain).locator(".v3-warning")).to_have_text(uncertain["unknownWarnings"][0])
    browse(lambda: rail.get_by_text("恢复默认", exact=False).click())
    expect(page.locator(".v3-warning")).to_have_count(0)
    # 翻到影棚样本之外，验证没有图片时的静态示意。
    second = browse(lambda: page.get_by_text("下一页", exact=True).click())
    missing = next(item for item in second["items"] if not item["photo"])
    expect(by_id(missing).locator("svg.v3-keyboard")).to_be_visible()
    browse(lambda: page.get_by_text("上一页", exact=True).click())
    expect(page.locator("canvas")).to_have_count(0)
    assert not any(re.search(r"/(?:three|scene-|Keyboard3DCanvas-|studioRenderHost-)|\.glb", u) for u in requests)

    card = by_id(recorded)
    clips = recorded["audioClips"]
    expect(card.locator(".v3-clip")).to_have_count(len(clips))
    card.locator(".v3-clip").nth(1).click()
    expect(card.locator("audio")).to_have_attribute("src", clips[1]["url"])
    with page.expect_response("**/api/v1/media/v3/clips/*") as audio:
        card.locator("[data-listen]").click()
    assert audio.value.ok and audio.value.url.endswith(clips[1]["url"])
    expect(card.locator("canvas")).to_be_visible()
    with page.expect_response("**/api/v1/media/v3/clips/*") as switched:
        card.locator(".v3-clip").first.click()
    assert switched.value.url.endswith(clips[0]["url"])
    expect(card.locator("[data-listen]")).to_have_attribute("data-playing", "true")
    drawn(".v3-card canvas")
    expect(page.locator("canvas")).to_have_count(1)
    card.evaluate("el=>el.scrollIntoView({block:'center'})")
    capture("typing")
    card.locator("audio").evaluate("a => a.pause()")
    expect(card.locator("canvas")).to_have_count(0)
    studio(card, recorded)
    assert any("/three-" in u for u in requests)
    card.locator("[data-listen]").click()
    expect(card.locator("canvas")).to_be_visible()
    card.locator("audio").evaluate("a=>a.currentTime=a.duration-.25")
    page.wait_for_function("audio=>audio.ended", arg=card.locator("audio").element_handle())
    expect(card.locator("canvas")).to_have_count(0)
    card.locator(".picture").click()
    canvas = drawer.locator(".v3-gallery canvas")
    expect(canvas).to_be_visible()
    drawn(".v3-gallery canvas")
    capture("detail_3d")
    canvas.click()
    box = canvas.bounding_box()
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * .75, box["y"] + box["height"] * .4, steps=3)
    page.mouse.up()
    drawer.get_by_label("放大", exact=True).click()
    drawer.get_by_text("复位视角").click()
    drawer.get_by_text("正俯拍静图", exact=True).click()
    image = drawer.locator(".v3-gallery img")
    expect(image).to_have_attribute("src", recorded["studioRenderUrl"])
    drawer.get_by_text("官方实拍原图", exact=True).click()
    expect(image).to_have_attribute("src", recorded["realPhotoUrl"])
    expect(drawer).to_contain_text("同配色官图" if recorded["photoLevel"] == "color_match" else "同型号参考图")
    drawer.get_by_text("3D 交互模型", exact=True).click()
    drawn(".v3-gallery canvas")
    expect(drawer.locator(".v3-clip")).to_have_count(len(clips))
    before = canvas.evaluate("el=>el.draws")
    drawer.locator("[data-listen]").click()
    page.wait_for_function("n=>document.querySelector('.v3-gallery canvas').draws>n", arg=before)
    expect(page.locator("canvas")).to_have_count(1)
    drawer.locator("audio").evaluate("a=>a.pause()")
    review = drawer.locator(".v3-review").first
    review.locator("summary").click()
    expect(review).to_contain_text(re.compile(r"BV\w+"))
    expect(review).to_contain_text(re.compile(r"\d{2}:\d{2}"))
    expect(drawer.locator(".row[data-spec]")).to_have_count(24)
    for group in ("基础规格", "结构与材质", "轴体与手感", "连接与续航"):
        expect(drawer).to_contain_text(group)
    expect(drawer.locator(".v3-unknown")).to_have_count(len(recorded["unknownCoreFields"]))
    drawer.locator('.row[data-spec="mount_structure"] button').first.click()
    expect(popover).to_be_visible()
    page.keyboard.press("Escape")
    expect(popover).to_have_count(0)
    expect(drawer).to_be_visible()
    tail = drawer.locator(".v3-tail summary").first
    expect(tail).to_contain_text(str(len(recorded["longTailSpecs"])))
    assert not tail.evaluate("el=>el.closest('details').open")
    tail.click()
    expect(drawer).to_contain_text(recorded["longTailSpecs"][0]["value"])
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)

    for item in (silent, recorded):
        by_id(item).get_by_text("＋ 对比").click()
    page.locator(".head-compare").click()
    matrix = page.locator(".matrix.full")
    expect(matrix.locator(".row[data-spec]")).to_have_count(24)
    expect(matrix).to_contain_text("申请补录")
    matrix.get_by_label("只看差异").check()
    keys = matrix.locator(".row[data-spec]").evaluate_all("rows=>rows.map(row=>row.dataset.spec)")
    unknown = set(silent["unknownCoreFields"] + recorded["unknownCoreFields"])
    assert unknown <= set(keys) and len(keys) < 24, keys
    capture("compare")
    matrix.locator(".v3-specs").evaluate("el=>el.scrollIntoView()")
    capture("compare_specs")
    page.locator(".head-compare").click()
    for item in (silent, recorded):
        page.get_by_label("取消对比 " + item["versionId"], exact=True).click()
    for term in ("彩屏", "麻将音"):
        data = browse(lambda: search.fill(term))
        assert data["total"] > 0
        expect(cards.first.locator(".v3-summary")).to_contain_text(term)
    assert browse(lambda: search.fill("ZXQ000888_NO_SUCH_MODEL"))["total"] == 0
    browse(lambda: page.locator(".empty").get_by_text("恢复默认").click())
    expect(search).to_have_value("")
    for category in ("键帽", "轴体"):
        data = browse(lambda: page.locator("nav").get_by_text(category, exact=True).click())
        assert data["categoryStatus"] == "coming_soon"
        expect(page.locator(".coming-soon")).to_contain_text("真实数据整理中，敬请期待")
        expect(page.locator(".product-card")).to_have_count(0)
        if category == "键帽":
            capture("coming_soon")
        browse(lambda: page.get_by_text("查看真实键盘台账").click())
    voice_compare(page, url, listing, silent, recorded)
    capture("voice_compare")
    assert not any("demo-typing.wav" in u for u in requests)
    assert not errors, errors
    print(width, "Gasket", filtered["total"], "unknown rows", len(unknown),
          "console/page errors", errors, "demo requests 0", flush=True)
    page.close()


if __name__ == "__main__":
    from playwright.sync_api import expect, sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    expect.set_options(timeout=15000)
    with site() as root, sync_playwright() as api, api.chromium.launch(
        channel="chrome", headless=True, args=["--enable-unsafe-swiftshader"],
    ) as browser:
        for size in (1440, 390):
            check(browser, root, size)

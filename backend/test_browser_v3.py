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


def voice_compare(page, url, listing, left, right, capture, drawn):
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
        navigator.mediaDevices.getUserMedia = async opts => {
            window.constraints=opts.audio; return {getTracks:()=>[]};
        };
        // 仅模拟语音采集。按键播放器使用原生 Web Audio 解码、调度。
        const NativeAudio = window.AudioContext;
        window.AudioContext = class {
            constructor(opts){if(opts?.sampleRate!==16000) return new NativeAudio(opts)}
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
        if "我想听" in body["transcript"]:
            action = None  # 不提供服务端动作，验证停录后的本地命令。
        elif "试听" in body["transcript"]:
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
    capture("voice_compare")
    page.evaluate("""socket.emit({type:'final', segmentId:1, revision:2,
        text:'试听右边', isFinal:true})""")
    listen = page.locator(".voice-listen-card")
    expect(listen).to_be_visible()
    expect(panel).to_have_count(0)
    expect(listen.locator("[data-listen]")).to_have_attribute("data-playing", "true")
    expect(listen.locator("header")).to_contain_text(right["name"])
    assert not re.search("语音试听|正在试听", listen.inner_text())
    assert page.evaluate("constraints") == dict(echoCancellation=True, noiseSuppression=True, autoGainControl=True)
    drawn(".voice-listen-card canvas")
    expect(page.locator(".v3-card canvas")).to_have_count(0)
    expect(listen.locator(".v3-camera")).to_contain_text("实体键盘")
    capture("voice_listen")
    listen.locator(".v3-clip").nth(1).click()
    expect(listen.locator("audio")).to_have_attribute("src", right["audioClips"][1]["url"])
    expect(listen.locator("[data-listen]")).to_have_attribute("data-playing", "true")
    before = page.evaluate("taps.length")
    listen.locator("canvas").click()
    page.wait_for_function("n=>taps.length===n+1", arg=before)
    before += 1
    page.keyboard.press("KeyB")
    page.wait_for_function("n=>taps.length===n+1", arg=before)
    expect(listen.locator("[data-listen]")).to_have_attribute("data-playing", "false")
    # 已执行流式命令后正常定稿仍保留同一播放器。
    page.get_by_label("停录并确认").click()
    page.evaluate("socket.emit({type:'finished'})")
    expect(page.locator(".voice-popover")).to_have_count(0)
    expect(listen.locator("audio")).to_have_attribute("src", right["audioClips"][1]["url"])
    listen.get_by_role("button", name="关闭试听卡").click()
    expect(listen).to_have_count(0)
    page.evaluate("scrollTo(0,320)")
    page.get_by_role("button", name="语音筛选").click()
    expect(page.locator(".voice-popover")).to_have_attribute("data-phase", "listening")
    y = page.evaluate("scrollY")
    ordinal = next(i for i, row in enumerate(listing["items"], 1) if row["versionId"] == ids[1])
    page.evaluate("""n=>socket.emit({type:'final', segmentId:0, revision:1,
        text:'我想听一下第'+n+'个的声音', isFinal:true})""", ordinal)
    page.get_by_label("停录并确认").click()
    page.evaluate("socket.emit({type:'finished'})")
    expect(listen.locator("[data-listen]")).to_have_attribute("data-playing", "true")
    expect(page.locator(".voice-popover")).to_have_count(0)
    assert abs(page.evaluate("scrollY") - y) < 2
    drawn(".voice-listen-card canvas")
    capture("voice_final")
    listen.get_by_text("＋ 对比", exact=True).click()
    expect(listen.get_by_text("✓ 已加入", exact=True)).to_be_visible()
    listen.get_by_text("查看详情").click()
    expect(listen).to_have_count(0)
    expect(page.get_by_role("dialog", name="版本详情")).to_be_visible()


def check_idle_preload(browser, url):
    """独立页面不拦截请求，避免 Playwright route 自动禁用 HTTP 缓存。"""
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.goto(url)
    expect(page.locator(".v3-card")).to_have_count(12)
    expect(page.locator("canvas")).to_have_count(0)
    page.wait_for_function("""() => performance.getEntriesByType("resource")
        .filter(r => r.name.includes(".glb?v=")).length >= 15""")
    assets = page.evaluate("""async () => {
        const entries = performance.getEntriesByType("resource");
        const models = entries.filter(r => r.name.includes(".glb?v="));
        performance.clearResourceTimings();
        await Promise.all(models.map(async ({name}) => (await fetch(name)).arrayBuffer()));
        return {
            modules: entries.filter(r => r.name.includes("/three-")).length,
            paths: models.map(r => new URL(r.name).pathname),
            cached: performance.getEntriesByType("resource").filter(r =>
                r.name.includes(".glb?v=") && !r.transferSize && r.decodedBodySize > 0).length,
        };
    }""")
    assert assets["modules"] and len(assets["paths"]) == len(set(assets["paths"])) == assets["cached"] == 15, assets
    assert not any("/moa/" in p for p in assets["paths"])
    expect(page.locator("canvas")).to_have_count(0)
    assert not errors, errors
    page.close()
    print("idle preload: 15/15 GLBs served from cache, no canvas", flush=True)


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
        window.taps = [];
        window.buffers = new Set();
        const decode=OfflineAudioContext.prototype.decodeAudioData;
        OfflineAudioContext.prototype.decodeAudioData = async function(bytes) {
            const buffer=await decode.call(this,bytes);
            buffers.add(buffer);
            return buffer;
        };
        const start = AudioBufferSourceNode.prototype.start;
        AudioBufferSourceNode.prototype.start = function(when, offset, duration) {
            taps.push({offset, duration, rate:this.playbackRate.value, samples:this.buffer.length,
                buffer:[...buffers].indexOf(this.buffer)});
            return start.call(this,when,offset,duration);
        };
        const gl = WebGL2RenderingContext.prototype, draw = gl.drawElements;
        gl.drawElements = function(...args) {
            this.canvas.draws = (this.canvas.draws || 0) + 1;
            // 缓存命中时首帧极快。在真正绘制前取样，不用固定等待来猜测加载时长。
            const canvas = this.canvas;
            if (canvas.draws === 1 && canvas.closest('.v3-stage')) {
                const stage = canvas.closest('.v3-stage');
                canvas.beforeFrame = {
                    size: [stage.clientWidth, stage.clientHeight],
                    image: stage.querySelector('img')?.getAttribute('src'),
                    loading: !!stage.querySelector('.v3-model-loading'),
                    opacity: getComputedStyle(canvas).opacity,
                    ready: !!canvas.dataset.ready,
                };
                canvas.addEventListener('transitionrun', e => {
                    if (e.propertyName === 'opacity') canvas.faded = true;
                });
            }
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
              '.v3-card,dialog[open],.matrix-v3,.spec-popover:popover-open,.voice-compare-card,.voice-compare-item,.voice-listen-card,.v3-camera'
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

    def check_fade(item):
        stage = drawer.locator(".v3-stage")
        canvas = stage.locator("canvas")
        expect(canvas).to_have_css("opacity", "1")
        expect(stage.locator(".v3-model-loading")).to_have_count(0)
        first = canvas.evaluate("el=>el.beforeFrame")
        assert first["loading"] and not first["ready"] and first["opacity"] == "0", first
        assert first["image"] == item["studioRenderUrl"]
        assert first["size"] == stage.evaluate("el=>[el.clientWidth,el.clientHeight]")
        assert canvas.evaluate("el=>el.faded || matchMedia('(prefers-reduced-motion: reduce)').matches")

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
    # TEMP_TEST_ONLY 筛选、撤销与重置。
    only = rail.get_by_role("checkbox", name="仅看有实录")
    audio_rows = browse(only.check)
    assert audio_rows["total"] == 153 and all(r["audioClips"] for r in audio_rows["items"])
    print(width, "hasAudio", audio_rows["total"], flush=True)
    page.evaluate("scrollTo(0,0)")
    capture("has_audio")
    rail.get_by_text("收起 ×").click()
    capture("audio_grid")
    assert browse(lambda: page.locator('.catalog-filters [data-field="hasAudio"]').click())["total"] == 1129
    page.get_by_label("调整条件").click()
    browse(only.check)
    browse(lambda: rail.get_by_text("恢复默认", exact=False).click())
    page.get_by_label("调整条件").click()
    expect(only).not_to_be_checked()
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
    # 本机影棚现已全覆盖，只在这一页响应中撤掉一张图，仍验证缺图时的静态示意。
    def without_photo(route):
        response = route.fetch()
        data = response.json()
        data["items"][0].update(photo=None, realPhotoUrl=None, studioRenderUrl=None)
        route.fulfill(response=response, json=data)

    page.route(BROWSE, without_photo, times=1)
    second = browse(lambda: page.get_by_text("下一页", exact=True).click())
    expect(by_id(second["items"][0]).locator("svg.v3-keyboard")).to_be_visible()
    browse(lambda: page.get_by_text("上一页", exact=True).click())
    expect(page.locator("canvas")).to_have_count(0)
    assert not any(re.search(r"/(?:three|scene-|Keyboard3DCanvas-|studioRenderHost-)|\.glb", u) for u in requests)

    by_id(silent).locator(".picture").click()
    drawn(".v3-gallery canvas")
    check_fade(silent)
    expect(drawer.locator(".v3-camera")).to_contain_text("暂无同版实录")
    page.keyboard.press("KeyA")
    assert page.evaluate("taps.length") == 0
    drawer.get_by_text("关闭详情", exact=False).click()
    card = by_id(recorded)
    clips = recorded["audioClips"]
    expect(card.locator(".v3-clip")).to_have_count(len(clips))
    card.locator(".v3-clip").nth(1).click()
    expect(card.locator("audio")).to_have_attribute("src", clips[1]["url"])
    with page.expect_response("**/api/v1/media/v3/clips/*") as audio:
        card.locator(".v3-cover-play").click()
    expect(drawer).to_have_count(0)
    expect(card.locator(".v3-cover-play")).to_have_attribute("aria-pressed", "true")
    expect(card.locator("button button")).to_have_count(0)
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
    card.locator(".v3-cover-play").click()
    expect(card.locator(".v3-cover-play")).to_have_attribute("aria-pressed", "false")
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
    check_fade(recorded)
    expect(drawer.locator(".v3-camera")).to_contain_text("实体键盘")
    expect(drawer.locator(".v3-review-tag")).to_have_text("大键音待复核")
    capture("detail_3d")
    toggle = drawer.locator(".v3-cover-play")
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    canvas.click()
    page.wait_for_function("taps.length===1")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    # 不再点播放器取回焦点。部分 Chrome 版本会把焦点留给 dialog，显式覆盖失焦到 body。
    assert page.evaluate("""() => !document.activeElement.matches('input,textarea,select')
        && !document.activeElement.isContentEditable""")
    page.evaluate("document.activeElement.blur()")
    assert page.evaluate("document.activeElement === document.body")
    for code in ("Space", "KeyA"):
        before = page.evaluate("taps.length")
        page.keyboard.press(code)
        assert page.evaluate("taps.length") == before + 1, code
    print(width, "canvas → body → Space + KeyA OK", flush=True)
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Space")
    page.wait_for_function("taps.length===4")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    assert page.evaluate("taps.every(t=>t.buffer>=0 && t.rate===1 && t.duration>=.179 && t.duration<=.221 && t.samples>190000)")
    assert page.evaluate("buffers.size") == min(3, len(clips))
    page.keyboard.press("Control+KeyA")
    drawer.locator('input[type="range"]').first.focus()
    page.keyboard.press("KeyA")
    assert page.evaluate("taps.length") == 4
    canvas.hover()
    box = canvas.bounding_box()
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * .75, box["y"] + box["height"] * .4, steps=3)
    page.mouse.up()
    assert page.evaluate("taps.length") == 4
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
    check_fade(recorded)
    # 模拟图片解码失败，验证静图逐级回退且不重建已绘制的交互画布。
    image.dispatch_event("error")
    expect(image).to_have_attribute("src", recorded["realPhotoUrl"])
    image.dispatch_event("error")
    expect(drawer.locator(".v3-stage svg.v3-keyboard")).to_be_visible()
    expect(canvas).to_have_attribute("data-ready", "true")
    expect(drawer.locator(".v3-clip")).to_have_count(len(clips))
    expect(drawer.locator(".v3-review-tag")).to_be_visible()
    assert page.evaluate("buffers.size") == min(3, len(clips))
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
    # 同样失焦，但反馈弹窗位于详情之上，按键不应穿透。
    drawer.get_by_role("button", name="反馈资料", exact=True).click()
    feedback = page.get_by_role("dialog", name="反馈资料", exact=True)
    expect(feedback).to_be_visible()
    page.evaluate("document.activeElement.blur()")
    assert page.evaluate("document.activeElement === document.body")
    before = page.evaluate("taps.length")
    page.keyboard.press("KeyA")
    assert page.evaluate("taps.length") == before
    page.keyboard.press("Escape")
    expect(feedback).to_have_count(0)
    expect(drawer).to_be_visible()
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)

    # 多于三段的实录版本。核对分组、缓存复用、非重复抽样及同步触发延迟。
    separated = browse(lambda: search.fill("KM0020__抹茶拿铁轴_2a2ab0020c45"))["items"][0]
    assert len(separated["audioClips"]) > 3
    before = page.evaluate("buffers.size")
    by_id(separated).locator(".picture").click()
    drawn(".v3-gallery canvas")
    expect(drawer.locator(".v3-camera")).to_contain_text("已分大小键")
    assert page.evaluate("buffers.size") == before + 3
    capture("detail_separated")
    timings = page.evaluate("""() => {
        const elapsed=[], start=taps.length;
        for (const code of ['Space','Enter','ShiftLeft','KeyA','KeyA','Digit2','KeyB','KeyB']) {
            const e=new KeyboardEvent('keydown',{code,cancelable:true});
            const t=performance.now();
            window.dispatchEvent(e);
            elapsed.push(performance.now()-t);
        }
        return {elapsed, samples:taps.slice(start).map(t=>t.buffer+'@'+t.offset)};
    }""")
    samples = timings["samples"]
    assert len(samples) == 8 and set(samples[:3]).isdisjoint(samples[3:]), samples
    assert all(a != b for a, b in zip(samples[3:], samples[4:])), samples
    print(width, "warm dispatch ms", timings["elapsed"], flush=True)
    assert sorted(timings["elapsed"])[4] < 10
    drawer.get_by_text("关闭详情", exact=False).click()
    browse(search.clear)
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
    voice_compare(page, url, listing, silent, recorded, capture, drawn)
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
        check_idle_preload(browser, root)
        for size in (1440, 390):
            check(browser, root, size)

"""用临时回环端口和独立浏览器上下文复测本地构建。"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


# TEMP_TEST_ONLY 上线前随回听抽屉移除本函数和调用。
def check_voice_review(page, fits, width):
    """回听只读写本页的模拟记录，绝不清理维护者的本机录音。"""
    from playwright.sync_api import expect

    path = "/api/v1/dev/voice-traces"
    traces = [
        dict(
            traceId=f"{index:032x}",
            createdAt=f"2026-12-26T02:0{5-index}:00Z",
            durationMs=7000 if index == 1 else 1500,
            provider="cloud",
            model="qwen-audio-3.1-asr-flash-streaming",
            status=status,
            transcript=text,
            criteriaSummary="≤ 450 元 · 必须无线" if index == 1 else "",
            hasAudio=index <= 2,
        )
        for index, (status, text) in enumerate([
            ("completed", "预算四百五以内，必须无线，还想要安静一点的键盘。"),
            ("cancelled", "要数字区"),
            ("error", ""),
            ("recording", "五百以内"),
        ], 1)
    ]

    def review(route):
        target = route.request.url.split(path)[1]
        if route.request.method == "GET":
            if target.endswith("/audio"):
                route.fulfill(path="frontend/public/demo-typing.wav", content_type="audio/wav")
            else:
                route.fulfill(json={"items": traces})
            return
        assert route.request.method == "DELETE"
        matches = [t for t in traces if not target or target == "/" + t["traceId"]]
        assert matches
        if any(t["status"] == "recording" for t in matches):
            route.fulfill(status=409)
            return
        for trace in matches:
            traces.remove(trace)
        route.fulfill(json={"deleted": len(matches)})

    page.route("**" + path + "**", review)
    drawer = page.get_by_role("dialog", name="录音回听", exact=True)
    rows = drawer.locator(".voice-review-item")
    modal = page.locator("dialog.modal")

    def open_review():
        page.get_by_label("本机记录").click()
        page.get_by_role("button", name="录音回听（测试）").click()
        expect(drawer).to_contain_text("测试阶段临时工具 · 上线前移除")
        expect(rows).to_have_count(4)

    open_review()
    expect(drawer).to_have_css("width", f"{min(width, 460)}px")
    for index, status in enumerate(["已完成", "已取消", "异常", "录音中"]):
        expect(rows.nth(index)).to_contain_text(status)
    first = traces[0]
    expect(rows.first.locator("time")).to_have_attribute("datetime", first["createdAt"])
    for detail in ["00:07", "cloud", first["model"], first["transcript"], first["criteriaSummary"]]:
        expect(rows.first).to_contain_text(detail)
    expect(rows.nth(2)).to_contain_text("未识别出有效文字")
    players = drawer.locator("audio[controls]")
    expect(players).to_have_count(2)
    expect(players.first).to_have_attribute("src", f"{path}/{first['traceId']}/audio")
    fits("voice-review")
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)
    if width == 1440:
        open_review()
        page.mouse.click(4, 4)
        expect(drawer).to_have_count(0)

    # 同版键音与回听共用互斥播放控制。此处使用模拟媒体事件，不播放声音。
    product = page.locator('article [data-listen="K01"]')
    product.click()
    expect(product).to_have_attribute("data-playing", "true")
    open_review()
    players.first.evaluate("audio => audio.play()")
    expect(product).to_have_attribute("data-playing", "false")
    players.last.evaluate("audio => audio.play()")
    assert players.evaluate_all("list => list.map(a => a.paused)") == [True, False]

    remove = rows.first.get_by_role("button", name="删除", exact=True)
    remove.click()
    expect(modal.locator("button.danger")).to_have_text("确认删除")
    page.keyboard.press("Escape")
    expect(modal).to_have_count(0)
    expect(rows).to_have_count(4)
    remove.click()
    modal.get_by_role("button", name="确认删除").click()
    expect(rows).to_have_count(3)
    assert first not in traces
    expect(rows.first).to_contain_text("要数字区")

    # 冲突时保留所有录音，模拟录制结束后刷新并重新确认。
    clear = drawer.get_by_role("button", name="一键清空全部录音")
    clear.click()
    modal.get_by_role("button", name="确认删除").click()
    expect(drawer.get_by_role("alert")).to_contain_text("录音正在进行")
    expect(rows).to_have_count(3)
    traces[-1]["status"] = "completed"
    drawer.get_by_role("button", name="刷新列表").click()
    expect(rows.last).to_contain_text("已完成")
    expect(drawer.get_by_role("alert")).to_have_count(0)
    clear.click()
    expect(modal.locator("button.danger")).to_have_text("确认删除")
    assert len(traces) == 3
    modal.get_by_role("button", name="确认删除").click()
    expect(drawer).to_contain_text("暂无录音")
    expect(rows).to_have_count(0)
    assert not traces
    drawer.get_by_role("button", name="关闭录音回听").click()
    expect(drawer).to_have_count(0)


def check(browser, url, width):
    from playwright.sync_api import expect

    page = browser.new_page(viewport={"width": width, "height": 860})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("dialog", lambda dialog: (errors.append(dialog.type), dialog.dismiss()))
    page.route("**/api/v1/media/test/*", lambda route: route.fulfill(
        content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"/>'))
    page.goto(url)
    page.set_default_timeout(5000)

    def click(t):
        page.get_by_text(t, exact=True).first.click()

    def button(label):
        page.get_by_role("button", name=label, exact=True).click()

    cards = page.locator("article")
    expect(cards).to_have_count(12)

    def fits(scene):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        for panel in page.locator("dialog[open], .voice-popover, .voice-knowledge-card, .voice-compare-card, .voice-review").all():
            assert panel.evaluate("el => el.scrollWidth <= el.clientWidth"), scene
        if os.getenv("KEYMIND_UI_SCREENSHOTS"):
            page.wait_for_timeout(220)
            page.screenshot(path=f".local/ui/{width}-{scene}.png")

    def scroll_to(y):
        # 等待实际滚动事件，避免在浏览器派发 scroll 之前就断言存储状态。
        page.evaluate("""y => {
            window.observedScrollY = null;
            window.addEventListener("scroll", () => {
                window.observedScrollY = scrollY;
            }, {once: true});
            scrollTo(0, y);
        }""", y)
        page.wait_for_function("y => window.observedScrollY === y", arg=y)

    fits("catalog")
    feedback = []

    def report(route):
        payload = route.request.post_data_json
        feedback.append(payload)
        if len(feedback) == 1:
            route.fulfill(status=503)
        else:
            route.fulfill(json=dict(submissionId=payload["submissionId"], status="pending"))

    page.route("**/api/v1/feedback", report)
    page.get_by_label("查看 K01").click()
    fits("detail")
    page.locator(".drawer").get_by_text("申请补录").click()
    expect(page.get_by_label("反馈类型")).to_have_value("missing")
    page.keyboard.press("Escape")
    click("反馈资料")
    fits("feedback")
    page.get_by_label("反馈类型").select_option("correction")
    page.get_by_label("问题说明").fill("测试")
    click("提交反馈")
    expect(page.get_by_text("未提交，请重试")).to_be_visible()
    page.get_by_label("问题说明").fill("修改说明")
    expect(page.get_by_text("未提交，请重试")).to_have_count(0)
    click("提交反馈")
    expect(page.get_by_text("已提交待核验", exact=False)).to_be_visible()
    assert feedback[-1]["versionId"] == "K01" and feedback[-1]["kind"] == "correction"
    click("知道了")
    click("关闭详情 ×")
    button("调整条件")
    page.get_by_label("最高", exact=True).fill("-1")
    expect(page.get_by_role("alert")).to_be_visible()
    page.get_by_label("最高", exact=True).fill("499")
    expect(page.get_by_label("查看 K04")).to_have_count(0)
    page.get_by_label("最高", exact=True).fill("500")
    expect(page.get_by_label("查看 K04")).to_have_count(1)
    page.get_by_label("最高", exact=True).fill("1")
    expect(page.locator(".empty")).to_be_visible()
    click("↺ 恢复默认")
    expect(cards).to_have_count(12)
    # 主动操作已创建任务，滚动只保存阅读位置。
    scroll_to(240)
    assert page.evaluate("JSON.parse(localStorage.getItem('keymind.v2')).y") == 240
    page.reload()
    page.wait_for_function("scrollY === 240")
    scroll_to(0)
    cards.nth(0).get_by_text("＋ 对比").click()
    cards.nth(1).get_by_text("＋ 对比").click()
    button("进入对比 →")
    click("只看差异")
    click("换右款")
    cards.nth(3).get_by_text("换成这款").click()
    expect(page.locator(".pair small").first).to_have_text("K01")
    expect(page.locator(".pair")).to_contain_text("K04")
    click("只看差异")
    expect(page.locator(".matrix")).to_contain_text("声级不可比")
    expect(page.locator(".row").filter(has_text="声级 dBA")).to_contain_text("未知")
    fits("compare")

    def age_task(days):
        return page.evaluate("""days => {
            const task = JSON.parse(localStorage.getItem("keymind.v2"));
            task.at = Date.now() - days * 86400000;
            localStorage.setItem("keymind.v2", JSON.stringify(task));
            return task.at;
        }""", days)

    # 恢复不会续期，长期保留时跨过 90 天仍能恢复手选与对比页。
    saved_at = age_task(89)
    page.reload()
    expect(page.locator(".pair")).to_contain_text("K04")
    assert page.evaluate("JSON.parse(localStorage.getItem('keymind.v2')).at") == saved_at
    page.get_by_label("本机记录").click()
    expect(page.get_by_text("临时模式")).to_have_count(0)
    expect(page.locator(".temp-banner")).to_have_count(0)
    expect(page.get_by_text("录音回听（测试）")).to_have_count(0)
    page.get_by_label("长期保留").check()
    age_task(91)
    page.reload()
    expect(page.locator(".pair")).to_contain_text("K04")
    page.get_by_label("本机记录").click()
    expect(page.get_by_label("长期保留")).to_be_checked()
    page.get_by_label("本机记录").click()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    button("返回总览")
    button("智能导购对话")
    page.locator("#guide-input").fill(
        "450以内，为什么调大试听音量分贝没变"
    )
    button("发送")
    expect(page.locator(".float-messages")).to_contain_text("sample-playback", timeout=20000)
    expect(page.locator(".float-messages")).to_contain_text("已核查 1000")
    expect(page.locator(".float-messages")).to_contain_text("可以对比这两款")
    expect(page.locator(".float-messages")).to_contain_text("dBA")
    expect(page.locator(".pick-strip")).to_contain_text("松林 87")
    expect(page.locator(".guide-reference")).to_contain_text("sample-playback")
    page.locator(".guide-reference").first.scroll_into_view_if_needed()
    fits("agent")
    page.route("**/api/v1/catalog/versions", lambda route: route.fulfill(status=503), times=1)
    click("核对当前价")
    expect(page.locator(".toast")).to_contain_text("版本读取失败")
    expect(page.locator(".toast")).to_be_in_viewport()
    click("关闭并刷新")
    page.locator(".float-messages").get_by_text("换右款").first.click()
    expect(page.locator(".float-messages")).to_contain_text("对话内换款 · 手选保持不变")
    expect(page.locator(".pick-strip")).to_contain_text("K04")
    click("写入手选")
    fits("confirm")
    expect(page.locator(".modal")).to_contain_text("K01 / K04")
    page.keyboard.press("Escape")
    expect(page.locator(".pick-strip")).to_contain_text("K04")
    click("写入手选")
    click("确认")
    button("收起对话浮窗")
    expect(page.locator(".pick-strip")).not_to_contain_text("K04")
    cards.first.locator(".picture").click()
    click("选定这款")
    expect(page.locator(".drawer .toast")).to_contain_text("已选定")
    expect(page.locator(".drawer .toast")).to_be_in_viewport()
    click("知道了")
    click("关闭详情 ×")
    expect(page.locator(".dock-chosen")).to_contain_text("K01")
    click("轴体")
    expect(page.locator(".modal")).to_contain_text("清空手选")
    page.mouse.click(4, 4)
    expect(page.locator(".modal")).to_have_count(0)
    def curves(route):
        result = route.fetch().json()
        for item in result["items"]:
            item["curve"] = "/api/v1/media/test/" + item["versionId"] + "-curve.png"
        route.fulfill(json=result)
    page.route("**/api/v1/catalog/browse", curves)
    click("轴体")
    click("确认")
    page.get_by_label("查看 S02").click()
    expect(page.get_by_alt_text("S02 压力曲线")).to_have_attribute("src", "/api/v1/media/test/S02-curve.png")
    click("关闭详情 ×")
    page.unroute("**/api/v1/catalog/browse", curves)
    expect(page.locator(".dock-chosen")).to_have_count(0)
    button("调整条件")
    quantity = page.get_by_label("所需颗数")
    quantity.fill("")
    expect(quantity).to_have_value("")
    quantity.press_sequentially("87")
    expect(quantity).to_have_value("87")
    page.get_by_label("最高", exact=True).fill("230")
    expect(cards).to_have_count(2)
    expect(page.get_by_label("查看 S01")).to_have_count(0)
    cloud = cards.filter(has_text="S02")
    expect(cloud).to_contain_text("¥210")
    expect(cloud).to_contain_text("3 包")
    expect(cards.filter(has_text="S03")).to_contain_text("¥180")
    click("收起 ×")
    page.get_by_label("本机记录").click()
    click("删除记录")
    click("确认删除")
    expect(cards).to_have_count(12)
    assert page.evaluate("localStorage.getItem('keymind.v2')") is None
    # 仅模拟媒体事件，不需要测试录音或实际播放声音。
    def recordings(route):
        result = route.fetch().json()
        for item in result["items"][:2]:
            item["recording"] = "/sample/" + item["versionId"]
            item["photo"] = "/api/v1/media/test/" + item["versionId"] + ".png"
        route.fulfill(json=result)

    page.route("**/api/v1/catalog/browse", recordings, times=1)
    page.route("**/api/v1/catalog/versions", recordings)
    page.reload()
    expect(page.locator("article audio")).to_have_count(2)
    mock_media = """() => {
        const media = HTMLMediaElement.prototype;
        window.playCount = 0;
        Object.defineProperty(media, "paused", {get(){return !this.active}});
        media.play = async function(){
            if(window.failPlay) throw new Error("mock");
            window.playCount++;
            this.active = true;
            this.dispatchEvent(new Event("play"));
        };
        media.pause = function(){
            this.active = false;
            this.dispatchEvent(new Event("pause"));
        };
        media.load = () => {};
    }"""
    page.evaluate(mock_media)
    expect(cards.first.locator("img")).to_have_attribute("src", "/api/v1/media/test/K01.png")
    assert page.evaluate("Array.from(document.querySelectorAll('audio')).every(a=>a.paused)")
    cards.first.locator(".picture").click()
    detail = page.locator(".matrix.single")
    detail.get_by_text("▶ 试听").click()
    expect(detail.get_by_text("暂停")).to_be_visible()
    click("关闭详情 ×")
    cards.first.get_by_text("▶ 试听").click()
    cards.nth(1).get_by_text("▶ 试听").click()
    expect(cards.first.get_by_text("▶ 试听")).to_be_visible()
    expect(cards.nth(1).get_by_text("暂停")).to_be_visible()
    page.evaluate("window.failPlay=true")
    cards.first.get_by_text("▶ 试听").click()
    expect(cards.first).to_contain_text("播放异常")
    page.evaluate("window.failPlay=false")
    click("↺ 重试")
    expect(cards.first.get_by_text("暂停")).to_be_visible()
    cards.first.get_by_text("＋ 对比").click()
    cards.nth(1).get_by_text("＋ 对比").click()
    button("进入对比 →")
    pair = page.locator(".pair")
    expect(pair.locator("audio")).to_have_count(2)
    level = page.locator(".row").filter(has_text="声级 dBA")
    before_level = level.inner_text()
    pair.get_by_label("K01 播放音量").fill("0.3")
    assert pair.locator("audio").first.evaluate("a => a.volume") == 0.3
    assert level.inner_text() == before_level
    page.evaluate("window.failPlay=true")
    pair.get_by_text("▶ 试听").first.click()
    pair.get_by_text("反馈资料").click()
    expect(page.get_by_label("反馈类型")).to_have_value("playback")
    page.get_by_label("问题说明").fill("测试播放异常")
    click("提交反馈")
    expect(page.get_by_text("已提交待核验", exact=False)).to_be_visible()
    assert feedback[-1]["versionId"] == "K01" and feedback[-1]["kind"] == "playback"
    click("知道了")
    page.evaluate("window.failPlay=false")
    pair.get_by_text("重试").click()
    expect(pair.get_by_text("暂停")).to_be_visible()
    expect(pair).to_contain_text("K02")
    fits("audio")
    button("返回总览")
    page.unroute("**/api/v1/catalog/versions", recordings)
    # 从同一批样例恢复导购双列，核对历史卡片中的媒体与左右版本。
    page.evaluate("""() => {
        const task = JSON.parse(localStorage.getItem('keymind.v2'));
        task.history = [{text: "测试历史", result: {items: task.picks.map(versionId => ({
            versionId, name: versionId, category: "keyboard", simulated: true,
            photo: "/api/v1/media/test/" + versionId + ".png",
            recording: "/sample/" + versionId, subtotalFen: null, priceFen: null
        }))}}];
        localStorage.setItem('keymind.v2', JSON.stringify(task));
    }""")
    page.reload()
    button("智能导购对话")
    history_pair = page.locator(".float-messages .pair")
    expect(history_pair.locator("audio")).to_have_count(2)
    expect(history_pair.locator("img").first).to_have_attribute("src", "/api/v1/media/test/K01.png")
    expect(history_pair.locator("audio").last).to_have_attribute("src", "/sample/K02")
    button("收起对话浮窗")
    # 无麦克风和网络依赖，检查真实 React 发送路径及云端提示。
    features = dict(
        voice=True, simulatedCatalog=True, agent=True, voiceMode="cloud",
        voiceModel="qwen-audio-3.1-asr-flash-streaming", voiceLog=False,
    )
    page.route("**/api/v1/features", lambda route: route.fulfill(json=features))
    page.route("**/api/v1/voice/ticket", lambda route: route.fulfill(json={"ticket": "test"}))
    page.add_init_script("""
    navigator.mediaDevices.getUserMedia=async()=>{
        window.released=false;
        return {getTracks:()=>[{stop(){window.released=true}}]};
    };
    window.AudioContext=class {
        state="running";
        audioWorklet={addModule:async()=>{}};
        createMediaStreamSource(){return {connect(){}}}
        close(){this.state="closed"}
    };
    window.AudioWorkletNode=class {constructor(){window.meter=this} port={};connect(){}};
    window.WebSocket=class {
        static OPEN=1;
        readyState=1;
        bufferedAmount=0;
        revision=0;
        frames=[];
        constructor(){window.voiceSocket=this;queueMicrotask(()=>this.onopen())}
        emit(data){this.onmessage({data:JSON.stringify(data)})}
        send(data){
            if(data instanceof ArrayBuffer) this.frames.push(new Int16Array(data)[0]);
            else if(data==='finish' || data==='cancel') this.command=data;
            else this.auth=JSON.parse(data);
        }
        close(){this.readyState=3}
    }
    """)
    hud = page.locator(".voice-popover")
    track = hud.locator(".voice-track")
    timer = track.locator("time")
    rec = track.locator(".voice-rec")  # TEMP_TEST_ONLY 留存徽章
    final = hud.locator(".voice-final")
    partial = hud.locator(".voice-partial")
    hint = hud.locator(".voice-inline-hint")
    marks = final.locator("mark")
    chips = hud.locator(".voice-chips")

    def connect():
        page.evaluate("window.voiceSocket=null")
        button("语音筛选")
        page.wait_for_function("window.voiceSocket?.auth?.ticket === 'test'")
        expect(hud).to_have_attribute("data-phase", "connecting")
        expect(track).to_contain_text("正在连接")
        expect(hud).to_contain_text("提前开口会自动缓冲")

    def ready():
        msg = {"type": "ready"}
        if features["voiceLog"]:
            msg["voiceTraceId"] = "a" * 32
        page.evaluate("msg => voiceSocket.emit(msg)", msg)
        expect(hud).to_have_attribute("data-phase", "listening")
        expect(track).to_contain_text("正在听")

    def frame(text, segment=0, *, stable=False):
        page.evaluate("""([text,segmentId,isFinal]) => voiceSocket.emit({
            type:isFinal?'final':'partial', revision:++voiceSocket.revision,
            text, segmentId, isFinal
        })""", [text, segment, stable])

    def finish_command(text):
        connect()
        ready()
        frame(text + "，说完了。", stable=True)
        page.wait_for_function("voiceSocket.command==='finish' && window.released")
        expect(hud).to_have_attribute("data-phase", "finishing")
        expect(track).to_contain_text("正在定稿")

    page.reload()
    expect(page.locator(".voice-provider")).to_contain_text(features["voiceModel"])
    # TEMP_TEST_ONLY 对照关闭与开启留存的页面提示、回听入口和 REC 徽章。
    expect(page.locator(".voice-provider")).not_to_contain_text("自动留存")
    connect()
    expect(rec).to_have_count(0)
    # 只模拟本页录音时钟，保留真实定时器，下一次 reload 恢复。
    page.evaluate("performance.now = () => 0")
    ready()
    expect(rec).to_have_count(0)
    for seconds, elapsed in [(159, "02:39"), (160, "02:40"), (180, "03:00")]:
        page.evaluate("s => { performance.now = () => s * 1000 }", seconds)
        expect(timer).to_have_text(elapsed)
        if seconds < 160:
            expect(hint).to_have_count(0)
        else:
            expect(hint).to_contain_text(f"还剩 {180 - seconds} 秒")
            expect(page.get_by_role("button", name="停录并确认")).to_be_enabled()
            fits("voice-countdown")
    button("停录并确认")
    expect(hud).to_have_attribute("data-phase", "finishing")
    expect(hint).to_have_count(0)
    button("取消本轮")
    assert page.evaluate("window.released && voiceSocket.command==='cancel'")
    features["voiceLog"] = True
    page.reload()
    expect(page.locator(".voice-provider")).to_contain_text("自动留存")
    expect(cards).to_have_count(12)
    page.evaluate(mock_media)
    check_voice_review(page, fits, width)

    # 连接阶段已经采音，未收到 ready 时不发送 PCM，也不开始计时。
    connect()
    expect(rec).to_contain_text("自动留存·测试")  # TEMP_TEST_ONLY
    page.evaluate("""() => {
        for (const n of [1,2])
            meter.port.onmessage({data:{level:0.5,pcm:new Int16Array(1600).fill(n)}});
    }""")
    page.wait_for_timeout(1100)
    expect(timer).to_have_text("00:00")
    assert page.evaluate("voiceSocket.frames") == []
    fits("voice-connecting")
    ready()
    assert page.evaluate("voiceSocket.frames") == [1, 2]
    expect(timer).not_to_have_text("00:00")
    # TEMP_TEST_ONLY 动态偏好会关闭 REC 脉冲。
    expect(rec).to_contain_text("REC 留存中")
    assert rec.evaluate("el => el.getAnimations({subtree:true}).length > 0")
    page.emulate_media(reduced_motion="reduce")
    assert rec.evaluate("el => el.getAnimations({subtree:true}).length === 0")
    page.emulate_media(reduced_motion="no-preference")
    frame("500左右")
    expect(hint).to_contain_text("请说明明确的预算区间")
    frame("预算无线")
    expect(hint).to_contain_text("预算不限")
    expect(hint).to_contain_text("必须无线")
    fits("voice-hint")
    frame("1以内")
    expect(page.locator(".empty")).to_be_visible()
    expect(hint).to_contain_text("匹配")
    frame("500以内")
    expect(hint).to_have_count(0)
    expect(partial).to_have_text("500以内")
    expect(partial.locator("mark")).to_have_count(0)
    frame("500以内", stable=True)
    expect(marks).to_have_text("500以内")
    frame("必须无线", 1)
    expect(hud.locator(".voice-hint")).to_contain_text("匹配 310 款")
    expect(final).to_contain_text("500以内")
    expect(final).to_have_css("color", "rgb(30, 47, 29)")
    expect(final).to_have_css("font-style", "normal")
    expect(partial).to_have_text("必须无线")
    expect(partial).to_have_css("color", "rgb(112, 128, 110)")
    expect(partial).to_have_css("font-style", "italic")
    expect(chips).to_contain_text("必须无线")
    if os.getenv("KEYMIND_UI_SCREENSHOTS"):
        page.evaluate("""async () => {
            for(let i=0;i<28;i++) {
                meter.port.onmessage({data:{level:(i*7%13)/14,pcm:new Int16Array(1600)}});
                await new Promise(done=>setTimeout(done,100));
            }
        }""")
    fits("wave")
    expect(cards).to_have_count(12)
    frame("必须无线", 1, stable=True)
    expect(marks.last).to_contain_text("无线")
    wireless = chips.locator('[data-field="wireless"]')
    wireless.get_by_role("button", name="移除连接").click()
    expect(wireless.get_by_label("已手动锁定")).to_be_visible()
    expect(wireless).not_to_contain_text("必须无线")
    with page.expect_response(
        lambda r: r.url.endswith("/catalog/preview")
        and r.request.post_data_json["transcript"].endswith("还是必须无线")
    ) as repeated:
        frame("还是必须无线", 2)
    response = repeated.value
    assert response.request.post_data_json["locked"] == ["wireless"]
    assert response.json()["criteria"]["wireless"] is None
    expect(marks).to_have_text("500以内")
    expect(wireless).not_to_contain_text("必须无线")
    button("调整条件")
    page.get_by_label("最高", exact=True).fill("410")
    expect(chips.locator('[data-field="maxFen"]').get_by_label("已手动锁定")).to_be_visible()
    frame("450以内", 2, stable=True)
    expect(final).to_contain_text("450以内")
    expect(marks).to_have_count(0)
    expect(page.locator(".chips")).to_contain_text("410")
    click("收起 ×")
    fits("voice")
    click("取消本轮")
    expect(cards).to_have_count(12)
    assert page.evaluate("JSON.parse(localStorage.getItem('keymind.v2')).c") == {}
    # 同轮跨句保留原区间，真正说明端点后才改价、清除歧义。
    connect()
    ready()
    lower = chips.locator('[data-field="minFen"]')
    upper = chips.locator('[data-field="maxFen"]')
    frame("450到550", stable=True)
    expect(marks).to_have_text("450到550")
    frame("改到500", 1, stable=True)
    expect(hint).to_contain_text("要改预算下限还是上限？")
    expect(lower).to_contain_text("450")
    expect(upper).to_contain_text("550")
    expect(marks).to_have_text("450到550")
    frame("最高改到500", 2, stable=True)
    expect(upper).to_contain_text("500")
    expect(lower).to_contain_text("450")
    expect(marks).to_have_text("最高改到500")
    expect(hint).to_have_count(0)
    button("取消本轮")
    connect()
    ready()
    frame("450~550，75%，静音轴，数字区，安静，便宜，不要无线", stable=True)
    expect(marks).to_have_text(["450~550", "75%", "静音轴", "数字区", "安静", "便宜"])
    page.keyboard.press("Escape")
    expect(hud).to_have_count(0)
    expect(page.get_by_text("百炼云端", exact=False)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    requests = []
    page.on(
        "request",
        lambda r: (
            requests.append(r.post_data_json) if r.url.endswith("/ag-ui/run") else None
        ),
    )
    finish_command("450以内，为什么调大试听音量分贝没变")
    fits("voice-finishing")
    assert not requests
    with page.expect_request("**/ag-ui/run"):
        page.evaluate("voiceSocket.emit({type:'finished'})")
    assert [r["message"] for r in requests] == ["450以内，为什么调大试听音量分贝没变"]
    assert "mode" not in requests[0] and requests[0]["voiceTraceId"] == "a" * 32
    expect(page.locator(".float-messages")).to_contain_text("已核查", timeout=20000)
    expect(page.get_by_text("停止", exact=True)).to_have_count(0, timeout=20000)
    # 文字和语音共用页面序号、双列指代和购物车。未接通真实麦克风。
    page.reload()
    guide = page.locator("#guide-input")

    def submit(text):
        guide.fill(text)
        guide.press("Enter")
        expect(guide).to_have_value("")

    def speak(text):
        finish_command(text)
        page.evaluate("voiceSocket.emit({type:'finished'})")
        expect(guide).to_be_visible()

    submit("恢复默认")
    expect(page.locator(".pick-strip")).to_contain_text("K02")
    button("取消对比 K01")
    button("取消对比 K02")
    search = page.get_by_label("搜索品牌、型号或编号")
    search.fill(" k 1000 ")
    expect(cards).to_have_count(1)
    expect(cards.first).to_have_attribute("data-id", "K1000")
    search.fill("未收录型号")
    expect(page.locator(".empty")).to_be_visible()
    button("恢复默认")
    expect(search).to_have_value("")
    expect(cards).to_have_count(12)
    page.get_by_label("排序", exact=True).select_option("price")
    expect(cards.first).not_to_have_attribute("data-id", "K01")
    page.get_by_label("排序", exact=True).select_option("")
    expect(cards.first).to_have_attribute("data-id", "K01")
    cards.nth(1).get_by_text("＋ 对比").click()
    guide.fill("五百以内，必须无线")
    expect(page.locator(".count")).to_contain_text("310")
    expect(cards.nth(4)).to_have_attribute("data-id", "K07")
    guide.press("Enter")
    page.wait_for_function("JSON.parse(localStorage.getItem('keymind.v2')).c.maxFen===50000")
    expect(page.locator(".float-dialog")).to_have_count(0)
    speak("不对，最高改到450，取消一下无线的要求")
    expect(page.locator(".count")).to_contain_text("513")
    expect(page.locator(".pick-strip")).to_contain_text("K02")
    speak("500以内，必须无线")
    expect(page.locator(".count")).to_contain_text("310")
    expect(page.locator(".float-dialog")).to_have_count(0)
    submit("帮我看看第一款和第五款的区别")
    pair = page.locator(".guide-pair")
    expect(pair).to_contain_text("K01")
    expect(pair).to_contain_text("K07")
    expect(page.locator(".float-dialog")).to_contain_text("220")
    expect(page.locator(".pick-strip")).to_contain_text("K02")
    fits("pair")
    speak("把左边加入购物车")
    expect(pair.get_by_label("K01 已加入购物车")).to_be_disabled()
    submit("左边加入购物车")
    expect(page.get_by_label("购物车 1", exact=True)).to_be_visible()
    pair.get_by_label("K07 加入购物车").click()
    expect(page.get_by_label("购物车 2", exact=True)).to_be_visible()
    speak("我想听左边的声音")
    moving = pair.locator('.km-art[data-typing="true"]')
    expect(moving).to_have_count(1)
    expect(pair.locator('[data-listen="K01"]')).to_have_attribute("data-playing", "true")
    page.wait_for_function("""() => [...document.querySelectorAll('.guide-pair .km-keycap')]
        .some(key=>new DOMMatrix(getComputedStyle(key).transform).m42 > 0)""", timeout=4000)
    submit("我想听右边的声音")
    expect(pair.locator('[data-listen="K07"]')).to_have_attribute("data-playing", "true")
    expect(pair.locator('[data-listen="K01"]')).to_have_attribute("data-playing", "false")
    pair.get_by_text("暂停").click()
    expect(moving).to_have_count(0)
    button("收起对话浮窗")
    button("购物车 2")
    expect(page.locator(".cart-line")).to_have_count(2)
    expect(page.locator(".drawer")).to_contain_text("¥578")
    fits("cart")
    button("移除 K01")
    button("关闭购物车 ×")
    page.reload()
    expect(page.get_by_label("购物车 1", exact=True)).to_be_visible()
    cards.first.get_by_text("＋ 对比").click()
    button("进入对比 →")
    click("⇄ 换位")
    expect(page.locator(".pair small").first).to_have_text("K01")
    speak("我想听左边的声音")
    expect(page.locator('.pair [data-listen="K01"]')).to_have_attribute("data-playing", "true")
    submit("把左边加入购物车")
    expect(page.locator(".pair").get_by_label("K01 已加入购物车")).to_be_disabled()
    page.reload()
    expect(page.get_by_label("购物车 2", exact=True)).to_be_visible()
    expect(page.locator(".pair small").first).to_have_text("K01")
    assert page.evaluate("JSON.parse(localStorage.getItem('keymind.v2')).cart.map(i=>i.versionId)") == ["K07", "K01"]
    saved = page.evaluate("localStorage.getItem('keymind.v2')")
    page.get_by_label("本机记录").click()
    click("删除记录")
    page.keyboard.press("Escape")
    expect(page.locator(".modal")).to_have_count(0)
    assert page.evaluate("localStorage.getItem('keymind.v2')") == saved
    page.get_by_label("本机记录").click()
    click("删除记录")
    click("确认删除")
    expect(page.get_by_label("购物车 0", exact=True)).to_be_visible()
    expect(page.locator(".pick-strip")).to_have_count(0)
    expect(cards).to_have_count(12)
    assert page.evaluate("localStorage.getItem('keymind.v2')") is None
    scroll_to(240)
    assert page.evaluate("localStorage.getItem('keymind.v2')") is None
    page.reload()
    expect(cards).to_have_count(12)
    expect(page.get_by_label("购物车 0", exact=True)).to_be_visible()
    assert page.evaluate("localStorage.getItem('keymind.v2')") is None
    cards.nth(2).get_by_label("K03 加入购物车").click()
    expect(page.get_by_label("购物车 1", exact=True)).to_be_visible()
    expired_at = age_task(91)
    scroll_to(120)
    assert page.evaluate("JSON.parse(localStorage.getItem('keymind.v2')).at") == expired_at
    page.reload()
    expect(cards).to_have_count(12)
    expect(page.get_by_label("购物车 0", exact=True)).to_be_visible()
    assert page.evaluate("localStorage.getItem('keymind.v2')") is None
    # 先说约数再澄清时，定稿也按明确区间落地，不把「左右」误作双列指代。
    connect()
    ready()
    frame("500左右", stable=True)
    expect(hint).to_contain_text("请说明明确的预算区间")
    frame("450到550", 1, stable=True)
    expect(hint).to_have_count(0)
    expect(marks).to_have_text("450到550")
    button("停录并确认")
    page.wait_for_function("voiceSocket.command==='finish'")
    page.evaluate("voiceSocket.emit({type:'finished'})")
    page.wait_for_function("""() => {
        const criteria = JSON.parse(localStorage.getItem('keymind.v2'))?.c;
        return criteria?.minFen === 45000 && criteria.maxFen === 55000;
    }""")
    click("轴体")
    expect(cards).to_have_count(3)
    connect()
    ready()
    frame("87颗", stable=True)
    expect(marks).to_have_text("87颗")
    expect(chips.locator('[data-field="requiredQty"]')).to_contain_text("87")
    button("停录并确认")
    expect(hud).to_have_attribute("data-phase", "finishing")
    assert page.evaluate("voiceSocket.command==='finish' && window.released")
    page.evaluate("voiceSocket.emit({type:'finished'})")
    page.wait_for_function("JSON.parse(localStorage.getItem('keymind.v2')).c.requiredQty===87")
    click("键盘")
    expect(cards).to_have_count(12)
    # 只替换语义流，候选仍查本地目录。停在第二次的规则帧核对高亮与商品。
    features["semanticPreview"] = True
    page.reload()
    connect()
    ready()
    page.evaluate("""() => {
        const fetch = window.fetch;
        window.fetch = async (url, options) => {
            if (!url.endsWith("/catalog/preview/stream")) return fetch(url, options);
            const body = window.previewBody = JSON.parse(options.body);
            const {requestId, criteriaRevision, viewActionRevision, category} = body;
            const criteria = {maxFen:50000, layout:"75%", colors:["白色"], numpad:false, quiet:true};
            const second = body.transcript.endsWith("必须无线");
            if (second) criteria.wireless = "must";
            const response = await fetch("/api/v1/catalog/browse", {
                method:"POST", headers:{"Content-Type":"application/json"},
                body:JSON.stringify({requestId, criteriaRevision, viewActionRevision, category, criteria})
            });
            const result = await response.json();
            const explain = body.transcript.endsWith("98配列呢");
            if (explain) result.knowledgeCard = {
                query:"98配列", status:"ok", simulated:true,
                items:[
                    {title:"紧凑配列", summary:"保留数字区，缩小分区间距。",
                        category:"键盘", sourceId:"layout", passageId:"compact-98"},
                    {title:"键帽兼容性", summary:"购买前核对键位尺寸。",
                        category:"键帽", sourceId:"keycap", passageId:"x".repeat(100)}
                ]
            };
            if (body.transcript.endsWith("什么是ZXQ987")) result.knowledgeCard = {
                query:"ZXQ987", status:"empty", items:[]
            };
            const highlights = [["colors","白色"],["numpad","不需要有小键盘"],["quiet","静音的"]]
                .map(([field,spanText]) => {
                    const start = body.transcript.indexOf(spanText);
                    return {field,spanText,start,end:start+spanText.length,source:"explicit"};
                });
            return new Response(new ReadableStream({start(stream) {
                const send = s => stream.enqueue(new TextEncoder().encode(s));
                const emit = (semanticPending, highlights) =>
                    send("event: snapshot\\ndata: " + JSON.stringify({...result, criteria, semanticPending, highlights}) + "\\n\\n");
                window.completePreview = () => {
                    emit(false, highlights);
                    send("event: done\\ndata: {}\\n\\n");
                    stream.close();
                };
                if (second || explain) emit(true, []);
                else window.completePreview();
            }}));
        };
    }""")
    conditions = "500块钱以内的键盘，75配列，白色，不需要有小键盘，静音的"
    frame(conditions, stable=True)
    expect(cards).to_have_count(4)
    expect(marks).to_have_text(["白色", "不需要有小键盘", "静音的"])
    frame("嗯" * 1450 + "必须无线", 1, stable=True)
    expect(hud).to_contain_text("语义识别中")
    expect(cards).to_have_count(1)
    expect(cards.first).to_have_attribute("data-id", "K01")
    expect(marks).to_have_text(["白色", "不需要有小键盘", "静音的"])
    assert page.evaluate("previewBody.confirmedCriteria.numpad === false && !previewBody.criteria.quiet")
    page.evaluate("completePreview()")
    expect(hud).not_to_contain_text("语义识别中")
    button("停录并确认")
    page.evaluate("voiceSocket.emit({type:'finished'})")
    page.wait_for_function("JSON.parse(localStorage.getItem('keymind.v2')).c.wireless === 'must'")
    expect(cards).to_have_count(1)
    submit("恢复默认")
    expect(cards).to_have_count(12)
    # 新一轮追问只展示知识卡。关闭后等同一请求的终帧，再问未收录的词。
    connect()
    ready()
    frame(conditions, stable=True)
    expect(cards).to_have_count(4)
    candidates = cards.evaluate_all("els => els.map(el => el.dataset.id)")
    knowledge = page.get_by_role("region", name="实时术语知识卡")
    frame("98配列呢", 1, stable=True)
    expect(knowledge).to_be_visible()
    expect(hud).to_contain_text("语义识别中")
    for text in [
        "站内词卡", "关于「98配列」", "紧凑配列", "保留数字区，缩小分区间距。",
        "layout · compact-98", "键帽兼容性", "购买前核对键位尺寸。", "keycap · " + "x" * 100,
    ]:
        expect(knowledge).to_contain_text(text)
    expect(knowledge).not_to_contain_text("已审核")
    assert knowledge.evaluate("""el => {
        const hud = el.nextElementSibling;
        const a = el.getBoundingClientRect(), b = hud.getBoundingClientRect();
        return el.parentElement.matches(".command-dock") && hud.matches(".voice-popover")
            && a.top >= 0 && a.bottom <= b.top && a.left === b.left && a.width === b.width;
    }""")
    fits("voice-knowledge")
    button("关闭知识卡")
    expect(knowledge).to_have_count(0)
    page.evaluate("completePreview()")
    expect(hud).not_to_contain_text("语义识别中")
    expect(knowledge).to_have_count(0)
    frame("什么是ZXQ987", 2, stable=True)
    expect(knowledge).to_contain_text("站内词库暂未收录「ZXQ987」的可靠依据。")
    expect(hud).to_have_attribute("data-phase", "listening")
    expect(chips.locator('[data-field="layout"]')).to_contain_text("75%")
    assert cards.evaluate_all("els => els.map(el => el.dataset.id)") == candidates
    button("取消本轮")
    expect(knowledge).to_have_count(0)
    expect(hud).to_have_count(0)
    expect(cards).to_have_count(12)
    # 重载以移除上一轮的 fetch 替身。仅模拟语义流与播放，候选和差异取自同一个本地目录。
    page.reload()
    expect(cards).to_have_count(12)
    page.evaluate(mock_media)
    cards.nth(2).get_by_text("＋ 对比").click()
    cards.nth(3).get_by_text("＋ 对比").click()
    picks = "JSON.parse(localStorage.getItem('keymind.v2')).picks"
    assert page.evaluate(picks) == ["K03", "K04"]
    live_ids = ["K01", "K02"]
    versions = page.request.post(url + "/api/v1/catalog/versions", data={
        "requestId": "voice-pair", "versionIds": live_ids, "compare": True,
    }).json()
    compare = dict(kind="compare", actionKey="compare:K01:K02:0", result={**versions, "criteria": {}})
    overlay = page.locator(".voice-overlay-card")
    live_pair = page.locator(".voice-overlay-card.voice-compare-card")
    first_player = cards.first.locator('[data-listen="K01"]')
    # 预览读到 done 就会取消 reader，Chrome 偶尔不再通知 Playwright
    # response.finished()。在拆帧替身之前旁读同一份模拟响应，按请求核对结束帧。
    page.evaluate("""() => {
        const fetch = window.fetch;
        window.finishedPreviews = new Set();
        window.fetch = async (url, options) => {
            const response = await fetch(url, options);
            if (String(url).endsWith("/catalog/preview/stream")) {
                const {requestId} = JSON.parse(options.body);
                response.clone().text().then(body => {
                    if (body.endsWith("event: done\\ndata: {}\\n\\n")) finishedPreviews.add(requestId);
                });
            }
            return response;
        };
    }""")

    def live(text, segment, action, *, ids=None, card=None, criteria=None, missing_recording=False,
             stable=True, finish=False):
        def snapshots(route):
            body = route.request.post_data_json
            meta = {k: body[k] for k in ("requestId", "criteriaRevision", "viewActionRevision", "category")}
            result = page.request.post(url + "/api/v1/catalog/browse", data={
                **meta, "criteria": criteria or {},
            }).json()
            result.update(criteria=criteria or {})
            result["voiceAction"] = action(result, body["transcript"]) if callable(action) else action
            if missing_recording:
                result["items"][0].update(simulated=False, recording=None)
            if card:
                result["knowledgeCard"] = card
            stream = ""
            for pending in (True, False):
                result["semanticPending"] = pending
                stream += "event: snapshot\ndata: " + json.dumps(result) + "\n\n"
            route.fulfill(content_type="text/event-stream", body=stream + "event: done\ndata: {}\n\n")

        path = "**/catalog/preview/stream"
        page.route(path, snapshots, times=1)
        with page.expect_response(path) as response:
            frame(text, segment, stable=stable)
            if finish:
                page.evaluate("voiceSocket.emit({type:'finished'})")
        assert response.value.ok
        sent = response.value.request.post_data_json
        page.wait_for_function("id => finishedPreviews.has(id)", arg=sent["requestId"])
        assert sent.get("compareIds") == (ids or [])
        return sent

    def hold_final_frame():
        # 将下一次模拟响应拆成两帧，允许在完成帧之前暂停试听或关闭卡片。
        page.evaluate("""() => {
            const fetch = window.fetch;
            window.fetch = async (url, options) => {
                if (!url.endsWith("/catalog/preview/stream")) return fetch(url, options);
                window.fetch = fetch;
                const response = await fetch(url, options);
                const frames = (await response.text()).split("\\n\\n");
                return new Response(new ReadableStream({start(stream) {
                    const send = s => stream.enqueue(new TextEncoder().encode(s));
                    send(frames.shift() + "\\n\\n");
                    window.completePreview = () => {
                        send(frames.join("\\n\\n"));
                        stream.close();
                    };
                }}));
            };
        }""")

    def still_recording():
        expect(hud).to_have_attribute("data-phase", "listening")
        # 验证实际还有 PCM 发送，防止界面仍显示「正在听」但输入已静音。
        assert page.evaluate("""() => {
            const n = voiceSocket.frames.length;
            meter.port.onmessage({data:{level:0.4,pcm:new Int16Array(1600).fill(42)}});
            return !released && !voiceSocket.command && voiceSocket.frames.length === n + 1
                && voiceSocket.frames[n] === 42;
        }""")

    def stop_live():
        extra_previews = []

        def track_preview(request):
            if request.url.endswith("/catalog/preview/stream"):
                extra_previews.append(request.url)

        page.on("request", track_preview)
        button("停录并确认")
        page.evaluate("voiceSocket.emit({type:'finished'})")
        expect(hud).to_have_count(0)
        expect(overlay).to_have_count(0)
        expect(guide).to_have_value("")
        expect(page.locator(".float-dialog")).to_have_count(0)
        page.remove_listener("request", track_preview)
        assert not extra_previews

    def playback(index, start):
        item = versions["items"][index]
        return dict(kind="play", versionId=item["versionId"], name=item["name"],
                    actionKey=f"play:{item['versionId']}:{start}")

    connect()
    ready()
    command = "听一下第一个键盘的声音"
    live(command, 0, playback(0, 0))
    expect(first_player).to_have_attribute("data-playing", "true")
    still_recording()
    first_player.click()
    expect(first_player).to_have_attribute("data-playing", "false")
    # 同一指令重复推送及停录，都不能再次播放或提交到导购。
    live(command + "。", 0, playback(0, 0))
    stop_live()
    expect(first_player).to_have_attribute("data-playing", "false")

    connect()
    ready()
    compare_text = "第一个键盘和第二个键盘对比一下"
    live(compare_text, 0, compare)
    expect(live_pair).to_be_visible()
    expect(overlay).to_have_count(1)
    expect(live_pair).to_contain_text("实时对比")
    expect(live_pair).to_contain_text(f"价差 ¥{versions['difference']['priceFen'] / 100:g}")
    if versions["difference"]["dba"] is not None:
        expect(live_pair).to_contain_text(f"同条件声级差 {versions['difference']['dba']:g} dBA")
    columns = live_pair.locator(".voice-compare-item")
    expect(columns).to_have_count(2)
    for index, item in enumerate(versions["items"]):
        column = columns.nth(index)
        expect(column.locator(".km-art svg")).to_be_visible()
        expect(column).to_contain_text("左右"[index] + " · " + item["versionId"])
        expect(column).to_contain_text(item["name"])
        expect(column).to_contain_text(f"¥{item['subtotalFen'] / 100:g}")
        expect(column).to_contain_text(item["layout"])
        expect(column).to_contain_text(item["switchName"])
    assert live_pair.evaluate("""el => {
        const hud = el.nextElementSibling;
        const a = el.getBoundingClientRect(), b = hud.getBoundingClientRect();
        const columns = [...el.querySelectorAll(".voice-compare-item")];
        const [l,r] = columns.map(c=>c.getBoundingClientRect());
        const aligned = [".km-art", "p:first-of-type", "p:last-of-type", ":scope > small", ".km-listen-btn"]
            .every(selector => {
                const [x,y] = columns.map(c=>c.querySelector(selector).getBoundingClientRect());
                return x.top === y.top && x.width > 0 && y.width > 0 && x.height > 0 && y.height > 0
                    && x.left >= l.left && x.right <= l.right && y.left >= r.left && y.right <= r.right
                    && x.top >= a.top && Math.max(x.bottom, y.bottom) <= a.bottom;
            });
        return el.parentElement.matches(".command-dock") && hud.matches(".voice-popover")
            && a.top >= 0 && a.bottom <= b.top && a.left === b.left && a.width === b.width
            && l.top === r.top && l.right <= r.left && aligned
            && columns.every(c=>c.scrollWidth <= c.clientWidth);
    }""")
    still_recording()
    fits("voice-compare")
    assert page.evaluate(picks) == ["K03", "K04"]
    start = len(compare_text) + 1
    for index, text in enumerate(("听一下左边", "听一下右边")):
        last_play = playback(index, start)
        live(text, index + 1, last_play, ids=live_ids)
        expect(live_pair.locator('[data-playing="true"]')).to_have_attribute("data-listen", live_ids[index])
        expect(columns.nth(index).locator(".km-art")).to_have_attribute("data-typing", "true")
        expect(columns.nth(1 - index).locator(".km-art")).to_have_attribute("data-typing", "false")
        expect(first_player).to_have_attribute("data-playing", "false")
        still_recording()
        start += len(text) + 1
    # 新词卡接替对比，重复推送的旧词卡也不能抢回新对比的位置。
    term = dict(query="ZXQ987", status="empty", items=[])
    live("什么是ZXQ987", 3, last_play, ids=live_ids, card=term)
    expect(knowledge).to_be_visible()
    expect(overlay).to_have_count(1)
    start += len("什么是ZXQ987，")
    compare_again = dict(compare, actionKey=f"compare:K01:K02:{start}")
    live(compare_text, 4, compare_again, card=term)
    expect(live_pair).to_be_visible()
    expect(overlay).to_have_count(1)
    live_pair.get_by_text("写入手选").click()
    expect(page.locator(".modal")).to_contain_text("K03 / K04")
    page.keyboard.press("Escape")
    assert page.evaluate(picks) == ["K03", "K04"]
    live_pair.get_by_text("写入手选").click()
    click("确认")
    assert page.evaluate(picks) == live_ids
    still_recording()
    button("关闭对比卡")
    expect(live_pair).to_have_count(0)
    live(compare_text + "。", 4, compare_again)
    clarification = "未在当前候选里找到要试听的型号，请说页面序号或商品编号。"
    start += len(compare_text + "。，")
    live("听一下左边", 5, dict(kind="clarify", text=clarification, actionKey=f"clarify:{start}"))
    expect(hint).to_have_text(clarification)
    expect(live_pair).to_have_count(0)
    still_recording()
    button("取消本轮")

    # 新一轮的同一对比可以打开。停录不得再次发起临时对比或写入对话。
    connect()
    ready()
    live(compare_text, 0, compare)
    expect(live_pair).to_be_visible()
    stop_live()
    button("进入对比 →")
    expect(page.locator(".pair")).to_contain_text("K02")
    connect()
    ready()
    live("听一下右边", 0, playback(1, 0), ids=live_ids)
    expect(page.locator('.pair [data-listen="K02"]')).to_have_attribute("data-playing", "true")
    still_recording()
    # 本轮手选发生换位，不能把原来指向右侧的动作重放到另一款。
    click("⇄ 换位")
    expect(page.locator(".pair small").first).to_have_text("K02")
    live("听一下右边", 1, dict(kind="clarify", text=clarification, actionKey="clarify:6"))
    expect(hint).to_have_text(clarification)
    expect(page.locator('.pair [data-listen="K01"]')).to_have_attribute("data-playing", "false")
    still_recording()
    button("取消本轮")
    click("⇄ 换位")
    button("返回总览")
    expect(page.locator(".float-dialog")).to_have_count(0)

    connect()
    ready()
    live(command, 0, playback(0, 0), missing_recording=True)
    expect(hint).to_have_text("暂无可用的同版录音，请从商品详情申请补录。")
    still_recording()
    button("取消本轮")

    connect()
    ready()
    live("500以内，" + command, 0, playback(0, len("500以内，")), criteria={"maxFen": 50000})
    expect(first_player).to_have_attribute("data-playing", "true")
    expect(upper).to_contain_text("500")
    still_recording()
    first_player.click()
    expect(first_player).to_have_attribute("data-playing", "false")
    stop_live()
    expect(first_player).to_have_attribute("data-playing", "false")
    page.wait_for_function("JSON.parse(localStorage.getItem('keymind.v2')).c.maxFen === 50000")
    assert page.evaluate(picks) == live_ids
    submit("恢复默认")
    # 故意模拟服务端仍把旧原话绑定在最新候选上，独立验证前端的消费水位。
    def play_first(result, text):
        start = text.rindex(command)
        item = result["items"][0]
        return dict(kind="play", versionId=item["versionId"], name=item["name"],
                    actionKey=f"play:{item['versionId']}:{start}",
                    spanStart=start, spanEnd=start + len(command))

    def compare_first(result, text):
        start = text.rindex(compare_text)
        left, right = result["items"][:2]
        # 左侧模拟同版实物图，右侧保留模拟键盘示意图。
        items = [dict(left, photo=f"/api/v1/media/test/{left['versionId']}.png"), right]
        return dict(kind="compare", actionKey=f"compare:{items[0]['versionId']}:{items[1]['versionId']}:{start}",
                    result={**result, "items": items}, spanStart=start, spanEnd=start + len(compare_text))

    def expect_paused(first_id, count):
        expect(cards.first).to_have_attribute("data-id", first_id)
        expect(hud).not_to_contain_text("语义识别中")
        expect(page.locator('[data-playing="true"]')).to_have_count(0)
        assert page.evaluate("playCount") == count

    # 同一轮续说预算。刻意让模型重发旧区间、无区间的同一组词条和半句空结果。
    connect()
    ready()
    question = "98配列呢"
    passages = [
        dict(sourceId="layout", passageId="compact-98", title="紧凑配列",
             category="键盘", summary="保留数字区，缩小分区间距。" * 26),
        dict(sourceId="keycap", passageId="sizes", title="键帽兼容性",
             category="键帽", summary="购买前核对键位尺寸。" * 18),
    ]
    term98 = dict(query="98配列", status="ok", items=passages, spanStart=0, spanEnd=len(question))
    sent = live(question, 0, None, card=term98)
    assert sent["knowledgeOffset"] == 0
    expect(knowledge).to_contain_text("紧凑配列")
    node = knowledge.element_handle()
    node.evaluate("el => el.scrollTop = el.scrollHeight")

    def card_position():
        return node.evaluate("""el => {
            const a = el.getBoundingClientRect(), panel = document.querySelector(".voice-popover");
            const b = panel.getBoundingClientRect();
            const actions = panel.querySelector(".voice-actions").getBoundingClientRect();
            const subtitle = panel.querySelector(".voice-subtitle");
            if (!el.isConnected || a.top < 0 || a.bottom > b.top || b.bottom > innerHeight ||
                actions.bottom > b.bottom || subtitle.scrollWidth > subtitle.clientWidth ||
                [el, panel].some(e => e.scrollWidth > e.clientWidth ||
                    e.getBoundingClientRect().left < 0 || e.getBoundingClientRect().right > innerWidth))
                throw Error("知识卡重挂载、重叠或越界");
            return [a.top, a.bottom, el.scrollTop];
        }""")

    origin = card_position()
    assert origin[2] > 0, (width, origin)
    positions = [origin[:2]]

    def steady():
        expect(knowledge.locator("li").first).to_contain_text("紧凑配列")
        current = card_position()
        positions.append(current[:2])
        assert max(abs(x - y) for x, y in zip(origin, current)) <= 2, (width, origin, current)

    price = "我想要少于100块的"
    limit = {"maxFen": 10000}
    drift = dict(query="紧凑98键", status="ok", items=passages[::-1])
    sent = live(price, 1, None, card=drift, criteria=limit, stable=False)
    assert sent["knowledgeOffset"] == len(question) and sent["commandOffset"] == 0
    expect(upper).to_contain_text("100")
    steady()
    long_text = price + "，主要在办公室用" * 30 + "，白色、无线、静音、75配列"
    filters = dict(limit, colors=["白色"], wireless="must", quiet=True, layout="75%")
    hold_final_frame()
    live(long_text, 1, dict(kind="clarify", text=clarification, actionKey="clarify:budget"),
         card=dict(query="九八", status="empty", items=[]), criteria=filters, stable=False)
    expect(hud).to_contain_text("语义识别中")
    expect(hint).to_have_text(clarification)
    expect(chips.locator(".voice-chip")).to_have_count(len(filters))
    page.wait_for_function("""() => {
        const el = document.querySelector(".voice-subtitle");
        return el.scrollTop > 0 && el.scrollHeight - el.clientHeight - el.scrollTop <= 2;
    }""")
    steady()
    page.evaluate("completePreview()")
    expect(hud).not_to_contain_text("语义识别中")
    steady()
    historical = dict(term98, query="九十八键布局", items=passages[1:])
    sent = live(long_text, 1, None, card=historical, criteria=filters)
    expect(hud).not_to_contain_text(clarification)
    steady()
    fits("voice-knowledge-stable")
    top, bottom = (max(values) - min(values) for values in zip(*positions))
    print(f"{width}px 词卡最大位移 top={top:.2f}px bottom={bottom:.2f}px")
    assert max(top, bottom) <= 2

    # 新问题原位更新。关闭后，无区间的近义重发和带旧区间的改写都不能抢回浮层。
    later = "什么是PBT"
    start = len(sent["transcript"]) + 1
    pbt = dict(query="PBT", status="ok", items=[dict(passages[1], passageId="pbt", title="PBT 键帽")])
    live(later, 2, None, criteria=filters, card=dict(pbt, spanStart=start, spanEnd=start + len(later)))
    expect(knowledge).to_contain_text("PBT 键帽")
    assert node.evaluate("el => el.isConnected")
    button("关闭知识卡")
    sent = live("取消筛选", 3, None, card=dict(pbt, query=" PBT 是什么意思呢？", items=passages[1:]))
    assert sent["knowledgeOffset"] == start + len(later)
    expect(chips).to_have_count(0)
    expect(knowledge).to_have_count(0)
    live(compare_text, 4, compare_first)
    expect(live_pair).to_be_visible()
    live("500以内", 5, None, ids=live_ids, criteria={"maxFen": 50000}, card=dict(pbt, query="键帽材质"))
    expect(upper).to_contain_text("500")
    expect(live_pair).to_be_visible()

    def listen_first(result, text):
        clip = "a" * 64 + ".mp3"
        result["items"][0].update(simulated=False, audioClips=[
            dict(id=clip, url="/api/v1/media/v3/clips/" + clip),
        ])
        return play_first(result, text)

    live(command, 6, listen_first, ids=live_ids, criteria={"maxFen": 50000})
    listen = page.locator(".voice-listen-card")
    expect(listen).to_be_visible()
    sent = live("最高改到450", 7, None, criteria={"maxFen": 45000}, card=historical)
    expect(upper).to_contain_text("450")
    expect(listen).to_be_visible()
    expect(knowledge).to_have_count(0)
    # 关闭只消费旧原话。在新片段主动重问同一个术语时，允许相同词条再次出现。
    again = len(sent["transcript"]) + 1
    live(later, 8, None, criteria={"maxFen": 45000},
         card=dict(pbt, spanStart=again, spanEnd=again + len(later)))
    expect(knowledge).to_contain_text("PBT 键帽")
    expect(listen).to_have_count(0)
    sent = live("还要白色", 9, None, criteria={"maxFen": 45000, "colors": ["白色"]})
    assert sent["knowledgeOffset"] == again + len(later)
    still_recording()
    button("取消本轮")
    expect(hud).to_have_count(0)

    connect()
    ready()
    before = page.evaluate("playCount")
    hold_final_frame()
    live(command, 0, play_first)
    expect(hud).to_contain_text("语义识别中")
    expect(first_player).to_have_attribute("data-playing", "true")
    first_player.click()
    expect(first_player).to_have_attribute("data-playing", "false")
    page.evaluate("completePreview()")
    expect_paused("K01", before + 1)
    # 模拟库白色首款仍是 K01，黑色再限价和配列才能连续三次切换首款。
    black = {"colors": ["黑色"]}
    sent = live("要黑色的", 1, play_first, criteria=black)
    expect(chips.locator('[data-field="colors"]')).to_contain_text("黑色")
    expect_paused("K06", before + 1)
    assert sent["commandOffset"] == len(command)
    sent = live(compare_text, 2, compare_first, criteria=black)
    expect(live_pair).to_be_visible()
    assert sent["commandOffset"] == len(command)
    pair_end = len(sent["transcript"])
    black_ids = ["K06", "K95"]
    expect(columns.first.locator(".km-art img")).to_have_attribute("src", "/api/v1/media/test/K06.png")
    expect(columns.first.locator(".km-art img")).to_be_visible()
    expect(columns.last.locator(".km-art svg")).to_be_visible()
    budget = {**black, "maxFen": 50000}
    sent = live("500以内", 3, compare_first, criteria=budget, ids=black_ids)
    expect(upper).to_contain_text("500")
    expect_paused("K108", before + 1)
    assert sent["commandOffset"] == pair_end
    for index, version in enumerate(black_ids):
        expect(columns.nth(index)).to_have_attribute("data-version", version)
    # K06 已不在候选里，左右指代仍应使用打开的对比卡。
    side = "听一下左边"
    start = len(sent["transcript"]) + 1
    left = dict(kind="play", versionId="K06", name=columns.first.locator("strong").inner_text(),
                actionKey=f"play:K06:{start}", spanStart=start, spanEnd=start + len(side))
    live(side, 4, left, criteria=budget, ids=black_ids)
    left_player = live_pair.locator('[data-listen="K06"]')
    expect(left_player).to_have_attribute("data-playing", "true")
    left_player.click()
    expect_paused("K108", before + 2)
    button("关闭对比卡")
    narrowed = {**budget, "layout": "75%"}
    sent = live("75配列", 5, compare_first, criteria=narrowed)
    expect_paused("K169", before + 2)
    expect(live_pair).to_have_count(0)
    assert sent["commandOffset"] == left["spanEnd"]
    live(command, 6, play_first, criteria=narrowed)
    latest_player = cards.first.locator('[data-listen="K169"]')
    expect(latest_player).to_have_attribute("data-playing", "true")
    latest_player.click()
    still_recording()
    stop_live()
    expect(latest_player).to_have_attribute("data-playing", "false")
    assert page.evaluate("playCount") == before + 3
    saved = page.evaluate("JSON.parse(localStorage.getItem('keymind.v2')).c")
    assert all(saved[key] == value for key, value in narrowed.items())
    submit("恢复默认")

    # 澄清不能消费尚未说完的指令，同一片段补全后可开卡；用户关卡后完成帧不能重开。
    connect()
    ready()
    partial_compare = "对比第一个"
    full_compare = partial_compare + "和第二个"
    live(partial_compare, 0, dict(kind="clarify", text=clarification, actionKey="clarify:0",
                                  spanStart=0, spanEnd=len(partial_compare)))
    expect(hint).to_have_text(clarification)
    hold_final_frame()
    sent = live(full_compare, 0, dict(compare, spanStart=0, spanEnd=len(full_compare)))
    assert sent["commandOffset"] == 0
    expect(hud).to_contain_text("语义识别中")
    expect(live_pair).to_be_visible()
    button("关闭对比卡")
    page.evaluate("completePreview()")
    expect(hud).not_to_contain_text("语义识别中")
    expect(live_pair).to_have_count(0)
    stop_live()

    # 改短前后两次真实指令的全文起点恰好相同，不能只靠 actionKey 去重。
    connect()
    ready()
    prefix = "我想买一款机械键盘先帮我"
    assert len(prefix) == len(command) + 1
    live(prefix + command, 0, play_first, stable=False)
    expect(first_player).to_have_attribute("data-playing", "true")
    first_player.click()
    live(command, 0, None)
    expect(first_player).to_have_attribute("data-playing", "false")
    sent = live(command, 1, play_first)
    assert sent["commandOffset"] == len(command)
    expect(first_player).to_have_attribute("data-playing", "true")
    first_player.click()
    # 末段筛选与结束口令同时定稿，不能因本轮已有动作而跳过确认。
    sent = live("要黑色的，说完了", 2, None, criteria=black, finish=True)
    assert sent["commandOffset"] == len(command) * 2 + 1
    expect(hud).to_have_count(0)
    expect(cards.first).to_have_attribute("data-id", "K06")
    assert page.evaluate("JSON.parse(localStorage.getItem('keymind.v2')).c.colors") == ["黑色"]
    submit("恢复默认")
    features["semanticPreview"] = False
    page.reload()
    expect(cards).to_have_count(12)
    page.evaluate("() => {navigator.mediaDevices.getUserMedia=async()=>{throw new Error('no microphone')}}")
    button("语音筛选")
    expect(page.locator(".toast")).to_contain_text("请改用文字")
    expect(guide).to_be_editable()
    submit("500以内，必须无线")
    expect(page.locator(".count")).to_contain_text("310")
    assert len(requests) == 1
    assert not errors, errors
    print(width, "通过")
    page.close()


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    python = Path(".venv/Scripts/python.exe")
    server = subprocess.Popen(
        [
            str(python) if python.exists() else sys.executable,
            "-m",
            "backend.mock_site",
            str(port),
        ]
    )
    try:
        for _ in range(140):
            try:
                urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                    url
                ).close()
                break
            except OSError:
                time.sleep(0.25)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            for width in [1440, 390]:
                check(browser, url, width)
            browser.close()
    finally:
        server.terminate()
        server.wait()

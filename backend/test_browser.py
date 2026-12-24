"""用临时回环端口和独立浏览器上下文复测本地构建。"""

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


def check(browser, url, width):
    from playwright.sync_api import expect

    page = browser.new_page(viewport={"width": width, "height": 860})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.route("**/api/v1/media/test/*", lambda route: route.fulfill(
        content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"/>'))
    page.goto(url)
    page.set_default_timeout(5000)

    def click(t):
        page.get_by_text(t, exact=True).first.click()

    cards = page.locator("article")
    expect(cards).to_have_count(12)

    def fits(scene):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        for dialog in page.locator("dialog[open]").all():
            assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
        if os.getenv("KEYMIND_UI_SCREENSHOTS"):
            page.wait_for_timeout(220)
            page.screenshot(path=f".local/ui/{width}-{scene}.png")

    fits("catalog")
    page.evaluate("scrollTo(0, 240)")
    page.wait_for_function("JSON.parse(localStorage.getItem('keymind.v2'))?.y === 240")
    page.reload()
    page.wait_for_function("scrollY === 240")
    page.evaluate("scrollTo(0, 0)")
    if width < 960:
        click("筛选条件 ＋")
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
    cards.nth(0).get_by_text("＋ 对比").click()
    cards.nth(1).get_by_text("＋ 对比").click()
    click("进入对比 →")
    click("只看差异")
    click("换右款")
    cards.nth(3).get_by_text("换成这款").click()
    expect(page.locator(".pair small").first).to_have_text("K01")
    expect(page.locator(".pair")).to_contain_text("K04")
    click("只看差异")
    expect(page.locator(".matrix")).to_contain_text("声级不可比")
    expect(page.locator(".row").filter(has_text="声级 dBA")).to_contain_text("未知")
    fits("compare")
    page.reload()
    expect(page.locator(".pair")).to_contain_text("K04")
    page.wait_for_timeout(300)
    before = page.evaluate("localStorage.getItem('keymind.v2')")
    click("临时模式")
    expect(cards).to_have_count(12)
    cards.nth(4).get_by_text("＋ 对比").click()
    page.get_by_label("查看 K01").click()
    expect(page.get_by_text("反馈资料")).to_be_disabled()
    click("关闭详情 ×")
    after = page.evaluate("localStorage.getItem('keymind.v2')")
    import json

    assert after == before, {
        k: (v, json.loads(after).get(k))
        for k, v in json.loads(before).items()
        if v != json.loads(after).get(k)
    }
    with page.expect_request("**/ag-ui/runs/exit/cancel") as exit_request:
        click("退出临时模式")
    assert exit_request.value.post_data_json["mode"] == "temporary"
    expect(page.locator(".pair")).to_contain_text("K04")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    click("返回总览")
    click("智能导购对话")
    page.get_by_placeholder("输入预算、用途或参数问题").fill(
        "450以内，为什么调大试听音量分贝没变"
    )
    click("发送 ↵")
    expect(page.locator(".float-messages")).to_contain_text("sample-playback", timeout=20000)
    expect(page.locator(".float-messages")).to_contain_text("已核查 1000")
    expect(page.locator(".float-messages")).to_contain_text("可以对比这两款")
    expect(page.locator(".float-messages")).to_contain_text("dBA")
    expect(page.locator("footer")).to_contain_text("松林 87")
    fits("agent")
    page.route("**/api/v1/catalog/versions", lambda route: route.fulfill(status=503), times=1)
    click("核对当前价")
    expect(page.locator(".toast")).to_contain_text("版本读取失败")
    expect(page.locator(".toast")).to_be_in_viewport()
    click("关闭并刷新")
    page.locator(".float-messages").get_by_text("换右款").first.click()
    expect(page.locator(".float-messages")).to_contain_text("对话内换款 · 手选保持不变")
    expect(page.locator("footer")).to_contain_text("K04")
    click("写入手选")
    fits("confirm")
    expect(page.locator(".modal")).to_contain_text("K01 / K04")
    page.keyboard.press("Escape")
    expect(page.locator("footer")).to_contain_text("K04")
    click("写入手选")
    click("确认")
    click("收起 ⌄")
    expect(page.locator("footer")).not_to_contain_text("K04")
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
    if width < 960:
        click("筛选条件 ＋")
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
    click("本机记录")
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
    page.evaluate("""() => {
        const media = HTMLMediaElement.prototype;
        Object.defineProperty(media, "paused", {get(){return !this.active}});
        media.play = async function(){
            if(window.failPlay) throw new Error("mock");
            this.active = true;
            this.dispatchEvent(new Event("play"));
        };
        media.pause = function(){
            this.active = false;
            this.dispatchEvent(new Event("pause"));
        };
        media.load = () => {};
    }""")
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
    click("进入对比 →")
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
    click("返回总览")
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
    click("智能导购对话")
    history_pair = page.locator(".float-messages .pair")
    expect(history_pair.locator("audio")).to_have_count(2)
    expect(history_pair.locator("img").first).to_have_attribute("src", "/api/v1/media/test/K01.png")
    expect(history_pair.locator("audio").last).to_have_attribute("src", "/sample/K02")
    click("收起 ⌄")
    # 无麦克风和网络依赖，检查真实 React 发送路径及云端提示。
    page.route(
        "**/api/v1/features",
        lambda route: route.fulfill(
            json=dict(
                voice=True,
                agent=True,
                voiceMode="cloud",
                voiceModel="qwen3-asr-flash-realtime",
                voiceLog=True,
            )
        ),
    )
    page.route("**/api/v1/voice/ticket", lambda route: route.fulfill(json={}))
    page.add_init_script("""
    navigator.mediaDevices.getUserMedia=async()=>({getTracks:()=>[]});
    window.AudioContext=class {
        audioWorklet={addModule:async()=>{}};
        createMediaStreamSource(){return {connect(){}}}
        close(){}
    };
    window.AudioWorkletNode=class {port={};connect(){}};
    window.WebSocket=class {
        readyState=1;
        constructor(){window.voiceSocket=this;queueMicrotask(()=>this.onopen())}
        emit(data){this.onmessage({data:JSON.stringify(data)})}
        send(data){
            if(data==='finish'){window.stopped=true;return}
            this.emit({type:'ready'});
            if(data!=='cancel' && !window.previewTest)
                this.emit({type:'final',revision:1,segmentId:0,text:'450以内，说完了。',isFinal:true});
        }
        close(){}
    }
    """)
    page.reload()
    page.evaluate("window.previewTest=true")
    page.get_by_role("button", name="语音筛选").click()
    page.wait_for_function("window.voiceSocket")
    page.evaluate("voiceSocket.emit({type:'partial',revision:1,segmentId:0,text:'500以内',isFinal:false})")
    expect(page.locator(".voice-popover em")).to_have_text("500以内")
    expect(page.locator(".chips")).to_contain_text("500")
    expect(cards).to_have_count(2)
    if width < 960:
        click("筛选条件 ＋")
    page.get_by_label("最高", exact=True).fill("410")
    expect(page.get_by_label("已手动锁定")).to_be_visible()
    page.evaluate("voiceSocket.emit({type:'final',revision:2,segmentId:0,text:'450以内',isFinal:true})")
    expect(page.locator(".voice-popover")).to_contain_text("450以内")
    expect(page.locator(".chips")).to_contain_text("410")
    fits("voice")
    click("取消本轮")
    expect(cards).to_have_count(12)
    page.evaluate("window.previewTest=false")
    expect(page.get_by_text("百炼云端", exact=False)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    requests = []
    page.on(
        "request",
        lambda r: (
            requests.append(r.post_data_json) if r.url.endswith("/ag-ui/run") else None
        ),
    )
    page.get_by_role("button", name="语音筛选").click()
    page.wait_for_function("window.stopped===true")
    assert not requests
    with page.expect_request("**/ag-ui/run"):
        page.evaluate("voiceSocket.emit({type:'finished'})")
    assert [r["message"] for r in requests] == ["450以内"]
    expect(page.locator(".float-messages")).to_contain_text("已核查", timeout=20000)
    expect(page.get_by_text("停止", exact=True)).to_have_count(0, timeout=20000)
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

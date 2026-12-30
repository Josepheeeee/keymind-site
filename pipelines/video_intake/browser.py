"""Fetch 线程独占异步事件循环及专用 Chromium 上下文。仅显式登录可等待人工操作。"""
import asyncio
import os
from time import time
from urllib.parse import urlsplit
import warnings

from .config import IntakeConfig
from .download import _cookie_jar
from .providers.base import (
    CookieExpiredError, RiskControlError, SearchParseError, check_payload, check_status,
)


LOGIN_URLS = {
    "bilibili": "https://passport.bilibili.com/login",
    "douyin": "https://www.douyin.com/",
    "xiaohongshu": "https://www.xiaohongshu.com/explore",
}
_LOGIN_COOKIES = {"bilibili": "SESSDATA", "douyin": "sessionid", "xiaohongshu": "web_session"}


def _belongs_to(domain, platform):
    suffix = platform + ".com"
    return domain == suffix or domain.endswith("." + suffix)


def export_cookies(config, platform, cookies, *, refresh=False):
    """各平台单独导出，避免把其他站点凭据传给下载器。"""
    path = config.cookie_file(platform)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Netscape HTTP Cookie File"]
    active = set()
    for cookie in cookies:
        domain = cookie["domain"]
        if not _belongs_to(domain, platform):
            continue
        fields = [
            ("#HttpOnly_" if cookie.get("httpOnly") else "") + domain,
            "TRUE" if domain.startswith(".") else "FALSE",
            cookie.get("path") or "/",
            "TRUE" if cookie.get("secure") else "FALSE",
            str(max(0, int(cookie.get("expires", 0)))),
            cookie["name"], cookie["value"],
        ]
        if not any(c in field for field in fields for c in "\t\r\n"):
            lines.append("\t".join(fields))
            if cookie["value"] and (fields[4] == "0" or int(fields[4]) > time()):
                active.add((domain, fields[2], cookie["name"]))
    if refresh:
        # 批量检索只同步完整会话。游客响应或缺失旧字段时保留用户的导出文件。
        if not any(name == _LOGIN_COOKIES[platform] for _, _, name in active):
            return
        try:
            with warnings.catch_warnings(action="ignore"):
                previous = _cookie_jar(path)
        except (OSError, ValueError):
            return
        if any(c.value and (c.domain, c.path, c.name) not in active for c in previous):
            return
    temp = path.with_suffix(".tmp")
    temp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(temp, path)


async def _check_wall(page):
    # 只检测拦截页，不从 DOM 解析任何候选数据。
    url = urlsplit(page.url)
    if ("captcha" in url.path or "verify" in url.path or
            await page.locator('iframe[src*="captcha"]:visible, #captcha_container:visible, '
                               '[id*="captcha-verify"]:visible').first.is_visible() or
            await page.get_by_text("拖动滑块", exact=False).first.is_visible()):
        raise RiskControlError("浏览器出现人机验证")
    if ("/login" in url.path or await page.locator(
            '.login-container:visible, #login-pannel:visible, '
            '[data-e2e="login-modal"]:visible').first.is_visible()):
        raise CookieExpiredError("浏览器出现登录墙")


async def _wait_response(page, received, timeout):
    # 仅监听当前页面，不重新导航。等待客户端重载时及时识别可见的拦截页。
    try:
        async with asyncio.timeout(timeout):
            while True:
                try:
                    return await asyncio.wait_for(received.get(), timeout=1)
                except TimeoutError:
                    await _check_wall(page)
    except TimeoutError:
        await _check_wall(page)
        raise TimeoutError("未收到预期的搜索响应") from None


class BrowserSession:
    def __init__(self, config: IntakeConfig):
        self.config = config
        self._runner = asyncio.Runner()
        self._playwright = self._context = None
        self._navigation_timeout = TimeoutError

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            if self._context:
                self.run(self._context.close())
        finally:
            try:
                if self._playwright:
                    self.run(self._playwright.stop())
            finally:
                self._runner.close()

    def run(self, coro):
        return self._runner.run(coro)

    async def _open(self):
        if self._context is None:
            from playwright.async_api import TimeoutError as NavigationTimeout
            from playwright.async_api import async_playwright

            self._navigation_timeout = NavigationTimeout
            if self._playwright is None:
                self._playwright = await async_playwright().start()
            self.config.profile_dir.mkdir(parents=True, exist_ok=True)
            self._context = await self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.config.profile_dir.resolve()), headless=False,
            )
        return self._context

    def login(self):
        self.run(self._login())

    async def _login(self):
        ctx = await self._open()
        for platform in self.config.platforms:
            page = await ctx.new_page()
            await page.goto(LOGIN_URLS[platform], wait_until="domcontentloaded")
            await asyncio.to_thread(input, f"请在 {platform} 点击登录并扫码，保持窗口打开并按回车导出。")
            export_cookies(self.config, platform, await ctx.cookies())
            await page.close()

    def capture(self, platform, url, endpoints, page=1):
        """先注册监听，再导航。分页按浏览器收到的第 N 份搜索响应计数。"""
        if page < 1:
            raise ValueError("页码应从 1 开始")
        return self.run(self._capture(platform, url, endpoints, page))

    async def _capture(self, platform, url, endpoints, number):
        ctx = await self._open()
        page = await ctx.new_page()
        received = asyncio.Queue()

        def on_response(response):
            parsed = urlsplit(response.url)
            if (response.request.resource_type in ("xhr", "fetch")
                    and _belongs_to(parsed.hostname or "", platform)
                    and any(path in parsed.path for path in endpoints)):
                received.put_nowait(response)

        page.on("response", on_response)
        try:
            try:
                navigation = await page.goto(url, wait_until="domcontentloaded", timeout=25000)
            except self._navigation_timeout:
                await _check_wall(page)
                raise TimeoutError("搜索页面加载超时") from None
            except Exception as exc:
                if "net::ERR_" not in str(exc):
                    raise
                await _check_wall(page)
                if "net::ERR_ABORTED" not in str(exc):
                    raise ConnectionError("搜索页面网络连接失败") from None
                # 客户端重载可能中止首次导航，原监听仍有效。只等原页，不再发起导航。
                navigation = None
            if navigation:
                check_status(navigation.status)
            for index in range(number):
                if index:
                    await page.mouse.wheel(0, 10000)
                timeout = 35 if platform == "xiaohongshu" and index == 0 else 12
                response = await _wait_response(page, received, timeout)
                check_status(response.status)
                if response.status >= 400:
                    await _check_wall(page)
                    raise SearchParseError(f"搜索请求 HTTP {response.status}")
                try:
                    payload = await asyncio.wait_for(response.json(), timeout=15)
                except ValueError:
                    await _check_wall(page)
                    raise SearchParseError("搜索未返回 JSON") from None
                # 有些页面会在返回搜索卡后同时显示验证弹窗。
                await _check_wall(page)
                check_payload(payload)
            export_cookies(self.config, platform, await ctx.cookies(), refresh=True)
            return payload
        finally:
            await page.close()

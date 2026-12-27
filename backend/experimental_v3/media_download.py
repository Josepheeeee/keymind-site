"""采集与图片搜索共用的公网校验、逐跳限速和响应上限。"""

import ipaddress
import socket
import time
from threading import Lock
from urllib.parse import urljoin, urlsplit

import httpx

MAX_PAGE_BYTES = 3 * 1024 * 1024
MAX_IMAGE_BYTES = 12 * 1024 * 1024


def _http_url(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme in ("http", "https") and parts.hostname
                and parts.username is None and parts.port in (None, 80, 443))
    except ValueError:
        return False


def public_host(url, *, resolve=False):
    """解析结果先做静态过滤；每次发请求前还要检查实际 DNS 记录。"""
    if not isinstance(url, str) or not _http_url(url):
        return None
    try:
        host = httpx.URL(url).host.rstrip(".").lower()
    except (httpx.InvalidURL, UnicodeError):
        return None
    if not host or host.endswith(("localhost", ".local")):
        return None
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        if not resolve:
            return host
        ips = [ipaddress.ip_address(item[4][0]) for item in
               socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]
    if ips and all(ip.is_global and not ip.is_multicast for ip in ips):
        return host
    return None


class _Downloader:
    """共享连接池，逐跳检查页面、图片和重定向目标，限制响应大小与同站频率。"""

    def __init__(self, client, offline):
        self.client = client
        self.offline = offline
        self.lock = Lock()
        self.next_request = {}

    def _check_host(self, url):
        host = public_host(url, resolve=not self.offline)
        if not host:
            raise ValueError("跳过非公网地址")
        if self.offline:
            return
        with self.lock:
            start = max(time.monotonic(), self.next_request.get(host, 0))
            self.next_request[host] = start + 0.4
        time.sleep(max(0, start - time.monotonic()))

    def read(self, url, limit, *, before_request=None, api=False, method="GET", **options):
        # 含凭证的请求不重试、不跟跳，避免重复计费或向其他域发送凭证。
        for attempt in range(1 if api else 2):
            try:
                for _ in range(5):
                    self._check_host(url)
                    if before_request and not self.offline:
                        before_request()
                    with self.client.stream(method, url, **options) as response:
                        if response.has_redirect_location:
                            if api:
                                return None
                            url = urljoin(url, response.headers["location"])
                            continue
                        if response.status_code >= 500:
                            break
                        if not response.is_success:
                            return None
                        data = bytearray()
                        for chunk in response.iter_bytes(64 * 1024):
                            data.extend(chunk)
                            if len(data) > limit:
                                return None
                        return bytes(data), str(response.url), response.encoding or "utf-8"
                else:
                    return None
            except (httpx.HTTPError, OSError):
                pass
            except (httpx.InvalidURL, ValueError):
                return None
            if not api and not attempt and not self.offline:
                time.sleep(0.6)
        return None

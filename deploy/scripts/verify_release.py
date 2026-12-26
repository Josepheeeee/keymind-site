#!/usr/bin/env python3
"""核验 KeyMind 正式快照、语音留存、回听隔离与前端入口。"""

import argparse
import json
import math
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

FEATURES = "/api/v1/features"
TRACES = "/api/v1/dev/voice-traces"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        # 登录页、重定向后的首页或其他站点的 404 都不能替代原始响应。
        return None


def fetch(opener, url, path, timeout):
    try:
        response = opener.open(url + path, timeout=timeout)
    except HTTPError as error:
        response = error
    with response:
        # 即使误开放了回听接口，也不读取任何录音元数据。
        body = b""
        if response.status == 200 and path != TRACES:
            body = response.read(65536 if path == FEATURES else 4096)
        return response.status, response.headers, body


def check_features(data, revision=None, voice_mode=None):
    if not isinstance(data, dict):
        return ["需要 JSON 对象"]
    errors = []
    for name in ("simulatedCatalog", "voiceLog"):
        if data.get(name) is not False:
            errors.append(f"{name} 必须为 false")
    actual = data.get("catalogRevision")
    if (
        not isinstance(actual, str)
        or not re.fullmatch("[a-z0-9][a-z0-9_-]{0,63}", actual)
        or actual.startswith("sample")
    ):
        errors.append("catalogRevision 缺失或不是正式修订号")
    elif revision is not None and actual != revision:
        errors.append("catalogRevision 与预期修订号不符")
    if voice_mode is not None:
        enabled = voice_mode != "none"
        expected = voice_mode if enabled else None
        if "voiceMode" not in data or data["voiceMode"] != expected:
            errors.append(f"voiceMode 与预期模式 {voice_mode} 不符")
        if "voice" in data and data["voice"] is not enabled:
            errors.append("voice 开关与预期语音模式不符")
    return errors


def check_response(path, status, headers, body, revision=None, voice_mode=None):
    expected = 404 if path == TRACES else 200
    if status != expected:
        return [f"预期 HTTP {expected}，实际 {status}"]
    if path == TRACES:
        return []
    if path == "/":
        if headers.get_content_type() != "text/html" or not body.lstrip().startswith(b"<"):
            return ["首页未返回 HTML"]
        return []

    errors = []
    directives = ",".join(headers.get_all("Cache-Control", [])).lower().split(",")
    if "no-store" not in (value.strip() for value in directives):
        errors.append("Cache-Control 缺少 no-store")
    if headers.get_content_type() != "application/json":
        errors.append("Content-Type 必须为 application/json")
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        errors.append("无法解析 JSON")
        return errors
    return errors + check_features(data, revision, voice_mode)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="回环服务或 HTTPS 站点根地址")
    parser.add_argument("--expected-revision", help="已审核的 report.json 中的 revision")
    parser.add_argument("--expect-voice-mode", choices=("cloud", "local", "none"))
    parser.add_argument("--timeout", type=float, default=10, help="请求超时秒数，默认 10")
    args = parser.parse_args(argv)
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout 必须为有限正数")
    try:
        url = urlsplit(args.base_url)
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.port == 0
            or url.username is not None
            or url.query
            or url.fragment
            or url.path not in ("", "/")
        ):
            raise ValueError
    except ValueError:
        parser.error("--base-url 需要不含凭据、路径或查询参数的 HTTP(S) 根地址")

    opener = build_opener(ProxyHandler({}), NoRedirect())
    failed = False
    for path in (FEATURES, TRACES, "/"):
        try:
            response = fetch(opener, args.base_url.rstrip("/"), path, args.timeout)
            errors = check_response(path, *response, args.expected_revision, args.expect_voice_mode)
        except (OSError, HTTPException, ValueError, OverflowError) as exc:
            errors = [f"请求失败（{type(exc).__name__}）"]
        if errors:
            failed = True
            for message in errors:
                print(f"[失败] GET {path}  {message}")
        else:
            print(f"[通过] GET {path}  HTTP {response[0]}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())

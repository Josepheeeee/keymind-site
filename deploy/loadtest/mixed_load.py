"""按浏览、规则预览、知识查询三类请求压测。仅需 asyncio 和 httpx。

离线示例：python deploy/loadtest/mixed_load.py --in-process --max-requests 100
限时控制停止派发，已发出的请求计入耗时。错误率包含 429、其他非 2xx 和传输失败。
"""

import argparse
import asyncio
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path

import httpx

BASE_URL = "http://127.0.0.1:8788"
ROUTES = (
    "/api/v1/catalog/browse",
    "/api/v1/catalog/preview",
    "/api/v1/knowledge/lookup",
)


def offline_app():
    """真实 ASGI 路由，独立样本，不导入 composition 或初始化云服务。"""
    root = Path(__file__).resolve().parents[2]
    if not __package__:
        sys.path.insert(0, str(root))
    from backend.application.catalog import CatalogQueryUseCase
    from backend.domain.catalog import OfficialOffer, Version
    from backend.infrastructure.knowledge import Knowledge
    from backend.infrastructure.speech_preview import preview_transcript
    from backend.presentation.api import create

    catalog = CatalogQueryUseCase("sample-load", [
        Version(
            f"load-{i}", "keyboard", f"联调键盘 {i}",
            (OfficialOffer("website", 10000 + i * 1000),), wireless=i % 2 == 0,
        )
        for i in range(48)
    ])
    cards = json.loads((root / "backend/sample_cards.json").read_text(encoding="utf-8"))
    for card in cards:
        card.update(sourceId="sample-" + card["id"], passageId=card["id"],
                    status="sample", revoked=False)
    knowledge = Knowledge(cards)
    knowledge.root = None
    return create(catalog, None, None, preview_transcript, None, root / "frontend/dist",
                  knowledge=knowledge)


def _traffic(weights):
    """平滑加权轮询，同一组权重在不同并发度下生成相同的派发顺序。"""
    current = [0] * len(weights)
    total = sum(weights)
    while True:
        for i, weight in enumerate(weights):
            current[i] += weight
        selected = max(range(len(weights)), key=current.__getitem__)
        current[selected] -= total
        yield ROUTES[selected]


async def _send(client, route, number):
    if route == ROUTES[2]:
        return await client.get(route, params={"term": "无线"})
    body = {"requestId": f"load-{number}", "category": "keyboard"}
    if route == ROUTES[1]:
        body["transcript"] = "500 元以内的无线键盘"
    return await client.post(route, json=body)


async def run_load(*, base_url=BASE_URL, in_process=False, concurrency=5,
                   duration=10.0, weights=(70, 20, 10), max_requests=None):
    if type(concurrency) is not int or concurrency < 1:
        raise ValueError("并发度必须是正整数")
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("压测时长必须是有限正数")
    if max_requests is not None and (type(max_requests) is not int or max_requests < 1):
        raise ValueError("请求上限必须是正整数")
    if (len(weights) != 3 or any(type(w) is not int or w < 0 for w in weights)
            or not any(weights)):
        raise ValueError("按浏览、预览、知识查询指定三个非负整数权重，总和需大于零")

    transport = None
    if in_process:
        transport = httpx.ASGITransport(app=offline_app(), raise_app_exceptions=False)
        base_url = BASE_URL
    routes = _traffic(weights)
    status_counts, route_counts = Counter(), Counter()
    latencies = []
    sent = 0

    async def worker():
        nonlocal sent
        while time.perf_counter() < deadline and (max_requests is None or sent < max_requests):
            sent += 1
            route = next(routes)
            route_counts[route] += 1
            started = time.perf_counter()
            try:
                response = await _send(client, route, sent)
                status = str(response.status_code)
            except httpx.RequestError:
                status = "transport_error"
            latencies.append((time.perf_counter() - started) * 1000)
            status_counts[status] += 1

    async with httpx.AsyncClient(
        transport=transport, base_url=base_url, timeout=10, trust_env=False,
        limits=httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency),
    ) as client:
        start = time.perf_counter()
        deadline = start + duration
        await asyncio.gather(*(worker() for _ in range(concurrency)))
        elapsed = time.perf_counter() - start

    latencies.sort()

    def percentile(q):
        if not latencies:
            return None
        return round(latencies[math.ceil(q * sent) - 1], 3)

    failures = sum(n for code, n in status_counts.items() if not code.startswith("2"))
    return {
        "in_process": in_process,
        "concurrency": concurrency,
        "requests": sent,
        "elapsed_s": round(elapsed, 6),
        "qps": round(sent / elapsed, 3) if elapsed else 0,
        "p50_ms": percentile(0.50),
        "p95_ms": percentile(0.95),
        "p99_ms": percentile(0.99),
        "route_counts": dict(route_counts),
        "status_counts": dict(status_counts),
        "rate_limited_429": status_counts["429"],
        "error_rate": failures / sent if sent else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--in-process", action="store_true")
    parser.add_argument("--concurrency", type=int, default=5, help="建议依次使用 5、20、50")
    parser.add_argument("--duration", type=float, default=10, help="请求派发时长（秒）")
    parser.add_argument("--max-requests", type=int)
    parser.add_argument("--weights", default="70,20,10", help="浏览,预览,知识查询")
    args = parser.parse_args()
    try:
        args.weights = tuple(int(w) for w in args.weights.split(","))
        report = asyncio.run(run_load(**vars(args)))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

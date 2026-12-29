"""离线演练，每个场景注入一次故障，MTTR 为注入到恢复服务的实测毫秒数。

python deploy/loadtest/fault_drill.py --json report.json --markdown report.md
上游和 Redis 均使用进程内替身。降级策略由演练调用方执行，快照只在临时目录切换。
"""

import argparse
import asyncio
import io
import json
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import httpx
from redis.exceptions import ConnectionError as RedisConnectionError

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend import release
from backend.application.guard import SequencingTracker, Session
from backend.domain.catalog import SearchCriteria
from backend.domain.contracts import HarnessPolicy
from backend.infrastructure import store
from backend.infrastructure.harness import ToolResilienceMiddleware, chunk
from backend.infrastructure.speech_preview import preview_transcript


def _elapsed(started):
    return round((time.perf_counter() - started) * 1000, 3)


def _require(condition, message):
    if not condition:
        raise RuntimeError(message)


async def _upstream():
    guard = SequencingTracker(Session(), 0, 0, "drill")
    middleware = ToolResilienceMiddleware(guard)
    tool = SimpleNamespace(name="task_dispatch")
    key = (tool.name, "QueryAgent")
    threshold = HarnessPolicy.default().circuit_failure_threshold
    calls = []
    healthy = False

    def respond(request):
        calls.append(200 if healthy else 500)
        return httpx.Response(calls[-1], json={"status": "ok" if healthy else "error"})

    async def dispatch(agent):
        response = await client.post("/chat/completions", json={"agent": agent})
        response.raise_for_status()
        yield chunk(response.json())

    async def probe():
        stream = middleware.on_tool_call(tool, {"agent": key[1]}, dispatch)
        result, = [part async for part in stream]
        return json.loads(result.content[0].text)

    async with httpx.AsyncClient(
        base_url="http://127.0.0.1", transport=httpx.MockTransport(respond), trust_env=False,
    ) as client:
        started = time.perf_counter()
        for _ in range(threshold):
            _require("error" in await probe(), "上游 500 未触发工具失败")
        _require((await probe()).get("error") == "熔断中", "后续请求未被熔断")
        _require(calls == [500] * threshold, "熔断后仍调用上游")
        criteria, _ = preview_transcript("预算500元以内", SearchCriteria(), "keyboard")
        _require(criteria.maxFen == 50000, "本地规则未恢复预算筛选")
        mttr = _elapsed(started)
        # 模拟冷却到期，避免实等 15 秒。恢复时间以规则可用为准。
        healthy = True
        guard.session.until[key] = time.monotonic() - 1
        _require((await probe()).get("status") == "ok" and calls[-1] == 200
                 and not guard.session.failures[key], "冷却后上游未恢复")
    return dict(mttr_ms=mttr, http_500=threshold, circuit_open=True,
                fallback_max_fen=criteria.maxFen, upstream_recovered=True)


class _RestartingRedis:
    """模拟持久化取消标记在短暂不可达后重新可读。"""

    online = True

    def exists(self, key):
        if not self.online:
            raise RedisConnectionError("演练断连")
        return int(key == "keymind:cancel:drill:turn")


def _redis():
    from backend.infrastructure.redis_store import RedisCancelBus

    client = _RestartingRedis()
    bus = RedisCancelBus(client)

    def probe():
        # 取消标记无法读取时暂停执行，不能将连接错误当作“未取消”。
        try:
            return 200, bus.is_cancelled("drill", "turn")
        except RedisConnectionError:
            return 503, None

    _require(probe() == (200, True), "取消标记预检失败")
    started = time.perf_counter()
    client.online = False
    _require(probe() == (503, None), "断连时未安全暂停")
    client.online = True
    _require(probe() == (200, True), "重连后取消标记未恢复")
    return dict(mttr_ms=_elapsed(started), probe_statuses=[200, 503, 200],
                marker_recovered=True)


def _fixtures(root):
    # 仅构造发布模块读取所需的最小 SQLite、媒体和知识夹具，不接触正式数据。
    common = dict(verified=True, versionId="drill", configuration="临时夹具")
    evidence = dict(level=dict(**common, dba=40, device="测试", distance="30cm",
                               environment="临时"))
    for kind, file in [("photo", "fixture.png"), ("recording", "fixture.wav")]:
        (root / file).write_bytes(kind.encode())
        evidence[kind] = dict(**common, file=file)
    row = dict(
        versionId="drill", category="keyboard", name="演练", simulated=False,
        configuration=common["configuration"], evidence=evidence,
        offers=[dict(source="website", priceFen=10000, verifiedAt="2020-01-01")],
    )
    card = dict(
        sourceId="drill", passageId="rule", title="演练", keywords=["演练"],
        summary="临时词卡", claimIds=["test"], category="键盘", status="published",
        revoked=False,
    )
    for revision in ("before", "after"):
        release._write_snapshot([row], [card], root, root, revision)


def _snapshot():
    with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
        root = Path(tmp).resolve()
        pointer = root / "current.json"
        with release.maintenance(root):
            _fixtures(root)
            release.switch(root, "before")
            expected = {
                path: store.digest(path)
                for path in root.rglob("*") if path.is_file() and path != pointer
            }
            # 仅篡改临时报告中的摘要，确认正式切换函数拒绝且指针原样保留。
            report = root / "after/report.json"
            original, previous = report.read_bytes(), pointer.read_bytes()
            release.atomic(report, release.read(report) | {"sha256": "0" * 64})
            try:
                release.switch(root, "after")
            except ValueError as exc:
                _require("校验失败" in str(exc), "摘要不符未触发 SHA-256 校验")
            else:
                raise RuntimeError("摘要不符仍允许切换")
            _require(pointer.read_bytes() == previous, "校验失败改变了当前指针")
            report.write_bytes(original)
            release.switch(root, "after")
            _require(release.read(pointer) == {"current": "after", "previous": "before"},
                     "切换指针异常")
            # 模拟发现新版问题，走与 rollback 命令相同的原子替换路径。
            started = time.perf_counter()
            release.switch(root)
            state = release.read(pointer)
            _require(state == {"current": "before", "previous": "after"}, "回退指针异常")
            _require(store.published(root, state["current"])[0] == "before",
                     "回退后的修订不可读")
            mttr = _elapsed(started)
            _require(all(store.digest(path) == digest for path, digest in expected.items()),
                     "切换前后快照内容不一致")
    return dict(mttr_ms=mttr, sha256_rejected=True, current=state["current"],
                files_verified=len(expected), corruption=0)


def run_drills():
    """各演练独立判定，失败时继续其余场景，未恢复的耗时留空。"""
    drills = []
    for name, target_ms, action in (
        ("llm_500", 1000, lambda: asyncio.run(_upstream())),
        ("redis_restart", 1000, _redis),
        ("snapshot_rollback", 3000, _snapshot),
    ):
        result = dict(name=name, target_ms=target_ms, passed=False, mttr_ms=None)
        try:
            result.update(action())
            result["passed"] = result["mttr_ms"] <= target_ms
            if not result["passed"]:
                result["error"] = "恢复耗时超标"
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        drills.append(result)
    return {"passed": all(d["passed"] for d in drills), "drills": drills}


def render_markdown(report):
    lines = [
        "# 本地故障演练", "",
        "每个场景一次。分别计时至规则可用、取消标记恢复可读、回退修订可读。", "",
        "| 场景 | MTTR (ms) | 目标 (ms) | 结果 |",
        "| --- | ---: | ---: | --- |",
    ]
    for row in report["drills"]:
        status = "通过" if row["passed"] else "失败 " + row["error"]
        mttr = row["mttr_ms"] if row["mttr_ms"] is not None else "—"
        lines.append(f'| {row["name"]} | {mttr} | {row["target_ms"]} | {status} |')
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--markdown", type=Path)
    args = parser.parse_args()
    report = run_drills()
    output = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json:
        args.json.write_text(output + "\n", encoding="utf-8")
    if args.markdown:
        args.markdown.write_text(render_markdown(report), encoding="utf-8")
    print(output)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())

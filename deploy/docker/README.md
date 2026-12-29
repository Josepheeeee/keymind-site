# KeyMind 本机容器联调

从仓库根目录执行以下 Bash 命令。需要 Docker Compose v2.17 以上及 Linux 容器。首次构建需能访问镜像和依赖源。此配置只在本机回环地址发布端口，未配置公网 TLS。

**当前保持单进程。** Wave 1 提供 Redis 适配器与监控配置。现有应用入口仍使用进程内状态，尚未挂载 `/metrics`。Redis 健康不代表应用已共享状态。

## 构建和启动

默认配置读取已校验的快照。没有正式数据时，先用宿主机 Node 24 和 Python 3.12 生成教学库，显式叠加样例配置。给样例使用独立 Compose 项目名以隔离反馈和 Redis 卷。

```bash
python -m backend.seed
export KEYMIND_IMAGE_TAG=local
docker build -f deploy/docker/Dockerfile -t keymind-api:local .
sample=(docker compose -p keymind-sample -f deploy/docker/docker-compose.yml -f deploy/docker/compose.sample.yml)
"${sample[@]}" config --quiet
"${sample[@]}" up -d --no-build --wait
curl -fsS http://127.0.0.1:8080/api/v1/features
```

样例应显示 `simulatedCatalog=true`、`voiceLog=false`。Nginx 透传原始 Host，同源 POST 的 Origin 必须含端口。SSE 和流式预览关闭缓冲，语音使用 WebSocket 升级。内部指标和调试路由不对外开放。

有正式快照时，先用 `"${sample[@]}" down` 释放端口，随后独立启动。快照根目录应有 `current.json`、修订目录与相应媒体，容器内 UID 10001 需可读取。主机路径可用 `KEYMIND_SNAPSHOT_HOST` 指定。容器只读挂载到 `/data/snapshots`，指针或校验失败会阻止启动。

```bash
export KEYMIND_SNAPSHOT_HOST="$PWD/.local/snapshots"
export KEYMIND_IMAGE_TAG="$(git rev-parse --short HEAD)"
stack=(docker compose -p keymind -f deploy/docker/docker-compose.yml)
"${stack[@]}" config --quiet
"${stack[@]}" up -d --build --wait
"${stack[@]}" ps
"${stack[@]}" exec nginx nginx -t
curl -fsS http://127.0.0.1:8080/api/v1/features
```

逐项核对 `simulatedCatalog=false`、`catalogRevision` 与发布报告一致、`voiceLog=false`。失败时用 `"${stack[@]}" logs --tail=80 keymind-api nginx redis` 查看启动错误。反馈与向量缓存保留在 `runtime` 卷。镜像和配置均不注入真实模型密钥。

## Wave 2 接入 Redis 后再启用多进程

Compose 向 API 传入 `REDIS_URL` 和 `KEYMIND_REDIS_URL`，默认均指向 `redis://redis:6379/0`。后者可以独立覆盖。Wave 2 在每个进程的装配入口执行以下调用，并将各端口注入使用方。

```python
import os
from backend.infrastructure.redis_store import build_runtime_ports

ports = build_runtime_ports(os.getenv("KEYMIND_REDIS_URL", "").strip() or None)
```

进程关闭时先停止队列消费者，再执行 `await ports.aclose()`，释放订阅线程和连接池。接入 `run_store`、`ticket_store`、`cancel_bus`、`rate_limiter`、`cost_breaker` 和 `queue` 后，用下列命令联调双进程。验证跨进程 SSE 续读、取消、语音票据单次消费、并发配额、限流与队列确认。多进程还需聚合所有 worker 的指标。

```bash
"${stack[@]}" exec redis redis-cli ping
UVICORN_WORKERS=2 "${stack[@]}" up -d --no-build --wait
```

Redis 通过 AOF 写入独立卷，数据上限 192 MiB，容器内存上限 384 MiB。达到数据上限时会拒绝新写入，保留未处理的任务和票据。不要在各 worker 中单独回退内存模式。

各进程使用相同的时区和费用策略。成本按本地自然日计账，`allow()` 只检查当前余额，不预留并发调用的额度。轮次和取消标记的默认有效期为 900 秒，追加事件会续期轮次。取消通知可能来自订阅线程，唤醒 asyncio 任务时使用 `loop.call_soon_threadsafe`。轮次结束后调用退订函数。

### 队列运行与恢复

应用启动时按需注册异步处理器。处理器接收 `QueueJob`，用 `jobId` 保证重复投递不会产生重复副作用。下面的示例由 Wave 2 在事件循环内接入，三个处理器由应用提供。

```python
import asyncio
from backend.infrastructure.task_queue import TaskWorker

worker = TaskWorker(ports.queue, {
    "feedback_notify": feedback_notify,
    "snapshot_verify": snapshot_verify,
    "replay_audit": replay_audit,
}, concurrency=2, max_retries=2, handler_timeout_s=15)
consumer = asyncio.create_task(worker.run())
# 应用关闭时依次执行
worker.stop()
await consumer
await ports.aclose()
```

每次处理超时或抛出异常时原地重试，达到上限后将原始任务及失败类别写入 `keymind:queue:dlq`。未注册的任务类型直接进入死信队列。排查时用 `redis-cli LLEN keymind:queue:dlq` 查看数量，避免把任务负载写进日志。

若消费者崩溃或确认时断连，先停止全部消费者并核对 `keymind:queue:processing`。确认任务可安全重复执行后，在重启消费循环前由一个维护进程执行一次 `await ports.queue.recover_processing()`。此操作只适用于 Redis 队列，会把全部未确认任务移回队首。处理器可能已产生外部副作用，需核对执行记录。

## 可选监控

在启动 Grafana 前，使用终端隐藏输入设置首次初始化的管理员密码，已有 Grafana 卷保留原密码。样例环境可将下方命令中的 `stack` 换成 `sample`。

```bash
read -rs -p 'Grafana 管理员密码 ' KEYMIND_GRAFANA_PASSWORD
export KEYMIND_GRAFANA_PASSWORD
"${stack[@]}" --profile observability up -d --no-build
unset KEYMIND_GRAFANA_PASSWORD
```

访问 [Prometheus 抓取状态](http://127.0.0.1:9090/targets) 检查 `keymind-api:8788/metrics`，登录 [Grafana 总览](http://127.0.0.1:3000/d/keymind-overview) 使用账号 `admin`。数据源和面板自动加载。入口接线前预期抓取失败、面板无数据。接线后先确认 `up{job="keymind-api"}` 为 1。面板使用 5 分钟窗口，约定下列指标。

| 面板 | 对应指标 |
| --- | --- |
| QPS | `keymind_http_requests_total` |
| 单轮 P50 / P95 | `keymind_turn_duration_seconds_bucket` |
| 护栏拒绝 | `keymind_harness_rejects_total{reason}` |
| 降级率 | `keymind_turn_fallback_total` 除以 `keymind_turn_duration_seconds_count`，每轮最多一次降级计数 |
| Token 与人民币费用 | `keymind_llm_tokens_total{direction}`、`keymind_llm_cost_rmb_total` |
| 语音背压 | `keymind_voice_backpressure_total` |

## 压测和故障演练

使用已安装后端依赖的宿主机 Python。首条命令在进程内发出 10 次请求，第二条针对本机容器，第三条只使用本地替身与临时快照。

```bash
python deploy/loadtest/mixed_load.py --in-process --concurrency 5 --duration 1 --max-requests 10
python deploy/loadtest/mixed_load.py --base-url http://127.0.0.1:8080 --concurrency 20 --duration 10 --weights 70,20,10
mkdir -p .local
python deploy/loadtest/fault_drill.py --json .local/drill.json --markdown .local/drill.md
```

压测按浏览、预览、知识查询混合，分别观察 5、20、50 并发下的延迟与吞吐量。当前应用有 POST 限流，`error_rate` 包含 429，需同时检查 `rate_limited_429`。

演练计时从注入故障开始，分别到规则筛选可用、取消标记恢复可读、旧快照回退后可读为止。脚本对这三项设置的本机目标分别为 1000、1000、3000 毫秒。HTTP 500 和 Redis 断连由替身注入，规则回退与 503 由演练调用方执行。快照校验和原子切换使用真实发布模块。计时不含容器重启、网络故障持续时间或生产流量排队。

## V3 索引审计

在宿主机对离线台账执行审计。默认只读源库，在内存副本上比较三条筛选 SQL 的执行计划和平均耗时。显式指定一个尚不存在的输出路径才会导出优化副本。

```bash
python -m backend.tools.audit_v3_indexes .local/catalog_v3.db --iterations 20
python -m backend.tools.audit_v3_indexes .local/catalog_v3.db --copy-to .local/catalog_indexed.db
```

核对 JSON 的 `ok`、`before`、`after` 和 `recommendations`。如果优化后仍出现全表扫描或结果条数变化，脚本返回非零退出码，不导出副本。新库须重新走构建校验，不能直接替换已签发快照中的文件。

## 回退

1. **运行时异常**。先停止新请求并排空在途任务。在 Wave 2 已接线的环境中执行 `KEYMIND_REDIS_URL='' REDIS_URL='' UVICORN_WORKERS=1 "${stack[@]}" up -d --no-build --wait`。进程内模式不会继承 Redis 中的续读状态、票据或任务，保留原卷供恢复时核对。
2. **快照异常**。在宿主机执行 `python -m backend.release rollback "$KEYMIND_SNAPSHOT_HOST"`，确认指针已恢复，再执行 `"${stack[@]}" restart keymind-api`。若无上一修订，停止对外服务。保留撤销清单。
3. **镜像异常**。将 `KEYMIND_IMAGE_TAG` 设为本地仍保留的上一已验证标签，执行 `"${stack[@]}" up -d --no-build --wait`。回退后重新核对功能接口、修订号、目录浏览和媒体访问。
4. **停止联调**。执行 `"${stack[@]}" --profile observability down`，保留命名卷。样例项目使用 `"${sample[@]}" --profile observability down`。

# 08 · 部署运维与 CI/CD 设计

[返回架构总纲](../技术设计与架构.md) · [01 总体架构](01-总体架构与网站嵌入设计.md) · [03 实时语音调度](03-实时语音与Skydive调度设计.md) · [06 接口契约](06-接口契约与演进路线.md) · [07 前端架构与 UI 交互设计](07-前端架构与UI交互设计.md) · [上线与维护](../上线与维护.md)

> **文档定位**：本文档定义 KeyMind v2.0（React/Vite + FastAPI + AgentScope 2.x + AG-UI + 实时语音）的生产部署拓扑、反向代理配置要点、CI/CD 分层流水线以及代码与数据快照分离发布/回退规范。具体执行命令与日常排障手册见 [上线与维护](../上线与维护.md)。
>
> **状态边界**：仓库已落地离线门禁与 GitHub Actions 工作流（[.github/workflows/ci.yml](../../.github/workflows/ci.yml)）及本地快照构建/切换/回退链路（[backend/release.py](../../backend/release.py)）；**正式公网部署、真实首发商品快照与线上监控尚未上线**，文中生产拓扑与反代配置为上线前工程规范。
>
> [Ubuntu 22.04 2C2G 部署包](../../deploy/README.md)提供单进程服务、反代、独立反馈与向量缓存目录及发布核验模板。**未公开发布**。

---

## 1. 环境隔离与发布边界

KeyMind 严格区分**代码构建产物**、**权威只读数据快照**与**运行时密钥/写入状态**，四类环境职责与隔离边界如下：

| 环境 | 目标与使用者 | 数据与凭据边界 | 门禁要求 |
| :--- | :--- | :--- | :--- |
| **本机联调** | 开发者修改代码、调试 UI/Agent/语音 | `.local/sample.db`（由 [seed.py](../../backend/seed.py) 从教学目录生成）；可选本机 `.env`（不入库） | 跑通前端构建、Node/Python 离线回归与 `backend.test_browser` |
| **CI 离线门禁** | 每次 `push` / `pull_request` 自动执行 | **零真实密钥、零外部计费**；使用模拟目录与回环模型替身（[mock_site.py](../../backend/mock_site.py)） | 格式化检查、TS 编译、前端/后端单测、双宽度浏览器回归全部通过 |
| **预验收 / 手动冒烟** | 维护者发版前核验真模型、云端 ASR 与真实快照 | 独立测试凭据（GitHub Secrets / 受限环境）；独立预发快照与反馈库，不污染正式库 | `smoke_live`、`smoke_cloud`、`backend.release check` 及真人 V01–V09 验收 |
| **正式生产（规划）** | 面向访客的电脑端网页服务 | 仅挂载通过 V09 的正式只读快照（`simulatedCatalog=false`）；强制 `KEYMIND_VOICE_LOG=0` | 经发布授权后按先数据验证、后服务切换、核对 `/api/v1/features` 放行 |

**静态发布边界不变**：根目录 [netlify.toml](../../netlify.toml) 仅面向 v0.1 静态教学站（发布 `public/`）；v2.0 生产部署由 FastAPI 同源托管 `frontend/dist` 与 `/api/v1/*`，严禁把仓库根目录、`.env`、`.local/`、`docs/` 或测试样本暴露给公网。

---

## 2. v2.0 生产部署拓扑与单进程约束

### 2.1 推荐生产拓扑（首版单机单进程形态）

```mermaid
flowchart LR
    Browser["电脑端浏览器\n(React SPA + SSE + WebSocket)"]
    Proxy["反向代理\n(Nginx / Caddy · HTTPS 终结)"]
    App["FastAPI + Uvicorn\n(backend.composition:app · --workers 1)"]
    Dist["静态构建产物\nfrontend/dist (只读)"]
    Snap["正式快照目录 KEYMIND_SNAPSHOT_DIR\ncurrent.json · <rev>/catalog.db · <rev>/media/ · revoked.json (服务账号只读)"]
    Feedback["工单持久化\n.local/feedback.db (服务账号受限可写)"]
    LLM["对话 / 向量模型 API\n(OpenAI 兼容 · 可选)"]
    ASR["实时语音识别\n(百炼 DashScope WS 或本机 Zipformer · 可选)"]

    Browser -->|HTTPS / WSS| Proxy
    Proxy -->|"HTTP/1.1 + Host透传\nSSE 无缓冲 · WS Upgrade"| App
    App --> Dist
    App --> Snap
    App --> Feedback
    App -.->|出向 HTTPS| LLM
    App -.->|出向 WSS / 本地推理| ASR
```

### 2.2 必须遵守的单进程约束（基于当前代码实现）

当前 v2.0 服务端以下状态保存在单进程内存中，**部署 Uvicorn 时必须固定单工作进程（`--workers 1`）**：

1. **AG-UI 会话与续读状态**（[composition.py](../../backend/composition.py) / `Orchestrator`）：`(sessionId, turnId)` 正式提交去重、SSE 事件队列与 `cursor` 断线续读、以及 `/api/v1/ag-ui/runs/{turn}/cancel` 取消信号均在进程内存维护。多进程会导致续读或取消路由到无状态的另一进程。
2. **一次性语音票据与并发配额**（[speech.py](../../backend/infrastructure/speech.py)）：`POST /api/v1/voice/ticket` 签发的 30 秒一次性票据（`pop` 消费）和 `asyncio.Semaphore(3)` 并发语音槽位保存在进程内。多进程会导致 `/voice/ticket` 与 `/voice/stream` 命中不同进程而报 `1008` 鉴权关闭。
3. **POST 限流窗口**（[api.py](../../backend/presentation/api.py)）：进程内 `deque` 滑动窗口限制 60 秒最多 480 次 `POST` 请求（超限返回 `429`）。
4. **快照启动锁定**（[store.py](../../backend/infrastructure/store.py)）：服务启动时加载 `current.json` 指向的 `catalog.db`（`?mode=ro&immutable=1`）并校验 SHA-256 与媒体文件，**运行期不热切换目录快照**；执行 `switch` 或 `rollback` 后必须重启服务进程，只有 `revoked.json` 撤销清单在检索与引用回查时实时合并生效。

> **未来横向扩展前置条件**：当并发超过单进程能力需要多实例部署时，必须先将语音票据、AG-UI 轮次去重/事件流、取消广播与限流外置至 Redis，并完成跨实例断线重连与取消回归测试后，再放开多进程/多副本。

### 2.3 文件系统权限隔离

- **服务运行账号**：对 `frontend/dist` 与 `KEYMIND_SNAPSHOT_DIR`（含 `current.json`、`revoked.json`、`<rev>/catalog.db`、`<rev>/media/`）仅授予**只读权限**；仅对 `.local/feedback.db` 所在目录授予写入权限。
- **离线维护账号**：单独持有 `KEYMIND_SNAPSHOT_DIR` 写权限，用于执行 `backend.release build / switch / rollback / revoke`。

---

## 3. 反向代理与长连接配置要点（SSE / WebSocket / Origin）

v2.0 同时使用普通 JSON API、HTTP `Range` 音频媒体、AG-UI SSE 流和实时语音 WebSocket，反向代理配置需严格满足以下 4 条硬约束：

| 机制与路径 | 后端实际行为（源码位置） | 反代配置要点（踩坑点） |
| :--- | :--- | :--- |
| **同源校验**（全部 `POST` 与 `WS`） | [api.py](../../backend/presentation/api.py) 中 `valid_origin` 要求请求头 `Origin` 必须等于 `http(s)://<Host>`，否则 `POST` 返回 `403`、`WS` 关闭码 `1008` | **必须原样透传外部 `Host` 头**（Nginx 用 `proxy_set_header Host $http_host;`），绝不可改写为 `127.0.0.1:8788` |
| **AG-UI SSE 流**（`POST /api/v1/ag-ui/run`） | [api.py](../../backend/presentation/api.py) 返回 `text/event-stream` 与 `X-Accel-Buffering: no`，等待期间每 10 秒发送 `: ping\n\n` 保活 | 强制 `proxy_http_version 1.1`、`proxy_buffering off`、`gzip off`、`proxy_read_timeout 180s`；禁止 CDN/代理缓存或合并响应块 |
| **实时语音 WS**（`WS /api/v1/voice/stream`） | [speech.py](../../backend/infrastructure/speech.py) 设单次录音总超时 `100s`、首帧鉴权 `5s`、建连/录音空闲超时 `25s / 30s` | 必须透传 `Upgrade` 与 `Connection "upgrade"`；设置 `proxy_read_timeout 120s`、`proxy_send_timeout 120s`；客户端 PCM 单帧受 `BLOCK` 限制，反代 `client_max_body_size` 保持 `2m` 即可 |
| **同版媒体流**（`GET/HEAD /api/v1/media/{rev}/{name}`） | [api.py](../../backend/presentation/api.py) 通过 `FileResponse` 返回实物图/曲线/录音，支持 `Range` 拖拽试听，带 `X-Content-Type-Options: nosniff` | 保留 `Range` / `Accept-Ranges` 透传；勿剥离 `X-Content-Type-Options`；全局中间件统一附带 `Cache-Control: no-store` |

### Nginx 参考配置模板（上线前按实际域名与 TLS 证书调整）

```nginx
upstream keymind_app {
    server 127.0.0.1:8788;
    keepalive 16;
}

server {
    listen 443 ssl http2;
    server_name keymind.example.com;

    # TLS 证书配置略；禁止在公网明文传输语音与接口数据
    client_max_body_size 2m;

    # 1. AG-UI SSE 流：关闭缓冲与压缩，延长读取超时
    location = /api/v1/ag-ui/run {
        proxy_pass http://keymind_app;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_cache off;
        gzip off;
        chunked_transfer_encoding on;
        proxy_read_timeout 180s;
    }

    # 2. 实时语音 WebSocket：透传 Upgrade 与 Host
    location = /api/v1/voice/stream {
        proxy_pass http://keymind_app;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 120s;
        proxy_send_timeout 120s;
    }

    # 3. 其余 API、同版媒体与静态前端
    location / {
        proxy_pass http://keymind_app;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### 3.1 静态资源与媒体加速演进（OSS与CDN规划）

> **当前状态**：第 2 步「响应缓存策略拆分 + Nginx Gzip 压缩」已在本机完成落地并通过回归（[cache_headers.py](../../backend/presentation/cache_headers.py)、[keymind.conf](../../deploy/nginx/keymind.conf)、[test_cache_headers.py](../../backend/test_cache_headers.py)）；第 1 步「OSS + CDN 外置加速」保持文档规划，待后续采购对象存储后再按需接入（见 [TASKS.md](../TASKS.md) 与 [设计文档 13 第 3.4 节](13-真实商品照片3D建模与新版卡片交互设计.md#34-已知性能瓶颈与优化方向3d-模型冷启动加载慢)）。

当前单机部署下，[cache_headers.py](../../backend/presentation/cache_headers.py) 已将响应缓存头从全局 `no-store` 拆分为分级策略（`/assets/*`、V3 内容寻址媒体及带 `?v=` 版本号的 `/models/keyboard3d/*` 返回 `public, max-age=31536000, immutable`；未版本化模型与片段返回 `public, max-age=86400`；动态 `/api/v1/*`、`index.html` 与 `>= 400` 响应仍严格 `no-store`），同时 [keymind.conf](../../deploy/nginx/keymind.conf) 已启用 `gzip_comp_level 5`（覆盖 JS/CSS/JSON/SVG/GLB，且在 `/api/v1/ag-ui/run` 保留 `gzip off`）。未来如遇更高公网并发，仍可平滑升级至 OSS + CDN：

1. **静态大资源外置 OSS + CDN（后续演进，暂未实施）**：将不可变资产——包括带内容哈希的 `frontend/dist/assets/*`、带版本目录的 `models/keyboard3d/*`（GLB/纹理）以及按 SHA-256 命名的 V3 照片、正俯拍静图与同版录音——同步至对象存储（OSS）并接入 CDN 加速；前端与目录接口通过可配置基址输出静态资源 URL，彻底卸下应用机公网出口带宽压力（音频资源需确保 CDN 正确支持 `Range` 请求与 `CORS`/`Timing-Allow-Origin` 配置）。
2. **拆分响应缓存策略（已本机落地）**：仅对 `/api/v1/*` 动态接口、入口 `index.html` 与错误响应维持 `Cache-Control: no-store`（保证接口实时性与发版即时生效）；对带内容哈希/版本号的静态 JS/CSS、GLB 模型、WebP 图片与音视频切段配置长效强缓存（`Cache-Control: public, max-age=31536000, immutable`）并开启 Gzip 压缩（覆盖 `model/gltf-binary`）。

---

## 4. 运行时配置矩阵与密钥边界

[config.py](../../backend/infrastructure/config.py) 在启动时仅从仓库根目录可选 `.env` 加载 `KEYMIND_*` 与 `DASHSCOPE_API_KEY`，且**已有进程环境变量优先级高于 `.env`**（空值也会保留，便于显式关闭可选能力）。

| 环境变量 | 敏感度 | 默认值 / 行为 | 生产建议与降级作用 |
| :--- | :--- | :--- | :--- |
| `KEYMIND_SNAPSHOT_DIR` | 非敏感 | 空（回退读 `.local/sample.db`） | **生产必填**，指向只读正式快照根目录；配置后若指针缺失或校验失败则拒绝启动（绝不静默退回模拟库） |
| `KEYMIND_API_KEY` | **机密** | 空（关闭智能体导购） | 仅通过受控密钥管理器或服务进程环境注入；清空并重启即一键降级为纯手动选购 |
| `KEYMIND_MODEL` | 非敏感 | 空（关闭智能体导购） | 需支持同轮并行工具调用；与 `KEYMIND_API_KEY` 同时非空才启用 `Orchestrator` |
| `KEYMIND_MODEL_URL` | 非敏感 | 空（SDK 默认地址） | OpenAI 兼容基础地址（通常 `/v1` 结尾）；`api.deepseek.com` + `deepseek-flash` 自动附带非思考模式与 `temperature=0` |
| `KEYMIND_EMBEDDING_MODEL` | 非敏感 | 空（仅 BM25 + 词卡别名） | 设为 `text-embedding-v4` 等开启混合检索；清空并重启立即回退纯词法检索 |
| `KEYMIND_EMBEDDING_URL` | 非敏感 | 按模型自动推断 | `text-embedding-v*` 默认走百炼兼容地址；自定义地址时必须显式提供 `KEYMIND_EMBEDDING_API_KEY` |
| `KEYMIND_EMBEDDING_API_KEY` | **机密** | 空 | 自定义向量地址专用凭据；默认百炼地址使用 `DASHSCOPE_API_KEY` |
| `KEYMIND_VOICE` | 非敏感 | `1`（开启语音） | 设为 `0` 并重启即可**一键关闭语音入口**，前端自动回退文字输入 |
| `KEYMIND_ASR_PROVIDER` | 非敏感 | `local` | 可选 `local`（本机 Zipformer）或 `dashscope`（百炼云端），按 Phase 3 真人实验择优后固定配置 |
| `KEYMIND_ASR_MODEL` | 非敏感 | `qwen3-asr-flash-realtime` | `dashscope` 模式下生效，可选 Qwen / Fun-ASR / Paraformer |
| `KEYMIND_ASR_VOCABULARY_ID` | 非敏感 | 空（首轮按前缀创建/复用） | 切换云端 ASR 模型时须同步更换或清空热词表 ID |
| `DASHSCOPE_API_KEY` | **机密** | 空 | 百炼云端 ASR 与 `text-embedding-v*` 共用凭据 |
| `KEYMIND_ASR` | 非敏感 | 本机默认 Zipformer 模型目录 | `local` 模式下指向含 `tokens.txt` 与三个 int8 ONNX 文件的目录 |
| `KEYMIND_VOICE_LOG` | 非敏感 | `1`（默认开启） | 只有显式 `0` 关闭，联调需事先告知并获同意。**生产和 CI 固定 `0`**，上线前[移除回听工具](../上线与维护.md)，确认 `voiceLog=false` 且回听路由不可访问 |

**密钥安全红线**：禁止将任何 API Key 写入前端构建（`VITE_*`）、HTML、日志、CLI 启动参数或版本库；禁止在 CI 普通 PR 流程中注入生产或付费模型凭据。

---

## 5. CI/CD 分层流水线设计

持续集成流水线已落地于 [.github/workflows/ci.yml](../../.github/workflows/ci.yml)，采用**三层隔离**策略：

```mermaid
flowchart TD
    Trigger1["push / pull_request"] --> J1["Job 1 · static-and-frontend\nPrettier · tsc+Vite build · Node 回归"]
    Trigger1 --> J2["Job 2 · backend-unit\nseed · backend unittest · experiments 回归"]
    J1 -->|"上传 frontend-dist 产物"| J3["Job 3 · browser-e2e\nPlaywright + Chrome · 1440px / 390px"]
    J2 --> J3

    Trigger2["workflow_dispatch\n(维护者手动选择 smoke_mode)"] --> J4["Job 4 · manual-smoke\nsmoke_live / smoke_cloud\n(强校验 Secret · 仅手动计费)"]
```

### 5.1 自动离线门禁（`push` / `pull_request`）

- **权限最小化与防堆积**：工作流声明 `permissions: contents: read`，并通过 `concurrency` 自动取消同一 PR/分支上陈旧的排队运行。
- **Job 1 · `static-and-frontend`**（Node 24 + pnpm 11）：
  1. `pnpm --dir frontend install --frozen-lockfile`（校验锁文件一致性）
  2. `pnpm --dir frontend exec prettier --check "src/**/*.{ts,tsx,css}"`（格式一致性）
  3. `pnpm --dir frontend run build`（TypeScript 类型检查 + Vite 生产打包）
  4. `node --test tests/*.test.js frontend/voice.test.mjs`（教学站基线、本地目录工具、学习进度脚本与前端语音状态机全量回归）
  5. 上传 `frontend/dist` 作为构建产物供下游端到端测试直接消费（保证测的就是编出来的同一份产物）。
- **Job 2 · `backend-unit`**（Python 3.12 + Node 24）：
  1. 安装 `backend/requirements.txt` 并执行 `python -m backend.seed` 生成隔离联调库 `.local/sample.db`。
  2. 显式固定 `KEYMIND_ASR_PROVIDER=local`、`KEYMIND_VOICE_LOG=0`、`KEYMIND_EMBEDDING_MODEL=""`，运行 `python -m unittest discover -s backend -p "test_*.py" -v`（覆盖目录核价、Agent 编排、Harness 护栏、语音协议与 Phase 4 发布门禁）。
  3. 运行 `python -m unittest discover -s demo/experiments -v`，防止归档实验脚本回归破坏。
- **Job 3 · `browser-e2e`**（依赖前两项通过）：
  1. 下载 `frontend-dist` 产物，执行 `python -m backend.seed`，安装 Playwright 与 Chrome。
  2. 设置 `KEYMIND_UI_SCREENSHOTS=1` 运行 `python -m backend.test_browser`，验证 1440 × 860 与 390 × 860 双宽度下总览、筛选、双列对比、手选保护、本机任务恢复和删除、模拟回听、模拟导购、模拟语音与媒体试听。
  3. 仅在失败时上传 `.local/ui/` 截图，便于快速定位视觉或布局回归。

### 5.2 手动真模型冒烟（`workflow_dispatch`）

- **不随 PR 自动触发**：避免第三方 PR 泄漏凭据或无控产生 API 费用。
- **输入参数**：维护者在 GitHub Actions 页面手动选择 `smoke_mode`（`none` / `live` / `cloud` / `all`）及非敏感模型配置（`model_url`、`model_name`、`asr_model`）。
- **禁止静默跳过假绿灯**：`smoke_live.py` 与 `smoke_cloud.py` 在本机缺凭据时默认打印跳过并返回 `0`；工作流在执行前会显式断言对应 GitHub Secret（`KEYMIND_API_KEY` / `DASHSCOPE_API_KEY`）非空，缺失即直接标红失败，确保绿灯代表真实调用通过。

### 5.3 为什么不把数据发布写进自动 CD？

KeyMind 的商品事实与知识出处要求**人工逐版本核验 + V09 首发全量门禁**（[PRD 第 4 节](../PRD.md)），代码提交不应自动覆盖生产数据快照。因此 **代码 CI/CD** 与 **数据快照发布（`backend.release`）** 严格解耦：
- **代码更新**：经 PR 过 CI → 合并 `main` → 打语义化版本标签（如 `v2.0.1`）→ 构建一次镜像/产物 → 预验收复核 → 替换服务进程并重启。
- **数据/知识更新**：离线执行 `backend.release check` → `build`（生成不可变新修订目录，失败不污染旧版）→ 复核 `report.json` → `switch` 原子更新 `current.json` → 重启服务进程。

---

## 6. 迭代发布、核验与分级回退规范

### 6.1 每次发版的核验清单

每次版本上线（或预发切换）均按固定顺序执行，重启服务后**必须**立即核对 `GET /api/v1/features` 返回值：

1. `simulatedCatalog` 为 `false`（确认未回退到 `.local/sample.db` 或混入虚构样本）；
2. `catalogRevision` 与本次发布 `report.json` 中的修订号完全一致；
3. `agent`、`voice`、`voiceMode`、`voiceModel` 与本次配置预期一致；
4. `voiceLog` 为 `false`（生产环境严禁误开录音落盘）；
5. 人工抽查键盘/键帽/轴体三品类浏览、D 版双列对比、站内试听与一条知识引用回查。

### 6.2 分级应急止血与回退矩阵

故障发生时优先**最小范围降级或回退**，恢复服务后再在独立分支补回归测试修复源码：

| 故障范围 | 应急止血 / 回退动作 | 生效方式 | 恢复后必查项 |
| :--- | :--- | :--- | :--- |
| **仅语音识别异常**（云端超时、热词报错、本地模型故障） | 设置 `KEYMIND_VOICE=0` | 重启服务 | `/api/v1/features` 中 `voice=false`，文字导购与手动筛选正常 |
| **仅向量检索异常** | 清空 `KEYMIND_EMBEDDING_MODEL`（服务本身已支持超时/故障自动回退 BM25） | 重启服务 | 知识问答仍带出处正常回复，无 5xx 报错 |
| **模型 / AG-UI 异常或误导风险** | 清空 `KEYMIND_MODEL` 或 `KEYMIND_API_KEY` | 重启服务 | `agent=false`，手动总览、筛选、D 版对比与站内试听完全可用 |
| **单条知识来源有误或撤权** | 运行 `python -m backend.release revoke <root> <sourceId>` | **即时生效（无需重启）** | 历史引用复核 `/api/v1/knowledge/reference` 返回 404，SSE 续读与新问答不再返回该来源 |
| **新目录快照报价/媒体异常** | 运行 `python -m backend.release rollback <root>` 回退 `current.json` 至 `previous` | 重启服务 | `/api/v1/features` 的 `catalogRevision` 恢复上一可用版本；已撤销来源继续保持禁用（绝不恢复旧 `revoked.json`） |
| **新代码版本引发严重缺陷** | 切换回上一已验证代码版本/镜像或通过 Git Revert 恢复 `main` | 重启服务 | 重新核对 `/api/v1/features` 与核心路径；若涉及反馈表结构变更，需先按备份演练再操作 |

> **铁律**：首次上线不存在上一可用正式快照时，如触发严重缺陷应直接暂停对外访问并修复，**绝不允许把 `.local/sample.db` 联调库当作正式回退目标**。

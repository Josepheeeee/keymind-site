# E21 · 语音冷启动、实时 RAG 稳态与 3D 模型压缩冷启动实验报告

2026-12-28 · 分支 `codex/e19-semantic-skydive` · 对应提交：`6d7dd0a`（Task A · 实时 RAG 防跳动）、`646f9ef`（Task B · 语音冷启动预热与并行建连）、`35509da`（Task C · 3D 模型冷启动与分级缓存）

关联文档：[任务清单](../../TASKS.md) · [03 实时语音与 Skydive 调度设计](../../technical/03-实时语音与Skydive调度设计.md) · [08 部署运维与 CI/CD 设计](../../technical/08-部署运维与CICD设计.md) · [13 真实商品照片 3D 建模与新版卡片交互设计](../../technical/13-真实商品照片3D建模与新版卡片交互设计.md)

---

## 1. 实验总结与落地结论

1. **实时 RAG 知识卡稳态（Task A，`6d7dd0a`）**：通过后端 `knowledgeOffset` + `{"q", "w"}` 原文区间定位与术语规范化、前端无 React 依赖状态机 [knowledgeState.ts](../../../frontend/src/features/voice/knowledgeState.ts) 及固定语音条高度，双视口 Chrome（1440×860 / 390×860）实测录音期间词卡垂直最大位移均为 **`top=0.00px, bottom=0.00px`**，彻底消除旧问重弹、空卡闪覆与上下跳动。
2. **语音冷启动优化（Task B，`646f9ef`）**：新增独立异步预热模块 [warmup.py](../../../backend/infrastructure/warmup.py) 经由 FastAPI `lifespan` 并发预热本机 Zipformer、百炼热词表 ID、Qdrant 内存向量索引/连接池及语义预览连接池与 1-token 前缀；前端 [SpeechAdapter](../../../frontend/src/voice.ts) 改为麦克风采音与票据/WebSocket 并行建连（缓冲扩至 40 帧 / 4 秒，后端队列 64 帧）。离线 5 轮中位数显示：模拟开麦就绪 **`323.13 → 121.02 ms`（-62.5%）**、模拟 LLM 首包 **`123.80 → 22.94 ms`（-81.5%）**、本机 Qdrant 首次检索 **`22.03 → 2.20 ms`（-90.0%）**、本机 Zipformer 首完整编码窗口 **`20.17 → 12.36 ms`（-38.7%）**。
3. **3D 模型三路压缩与冷启动对照（Task C，`35509da`）**：在真实 Headless Chrome（1920×1200、独立进程、禁用缓存）完成 **54 次**冷启动对照实验（Original vs Meshopt vs Draco）。最终选定 **Meshopt + 16 位高精度量化 + 离线 `softenLip` 法线烘焙** 并配合分级缓存（[cache_headers.py](../../../backend/presentation/cache_headers.py)）、Nginx Gzip-5、4096px 字符图集离屏缓存、首屏空闲预加载（[preload.ts](../../../frontend/src/features/keyboard3d/preload.ts)）及详情静图占位淡入：
   - 全部 38 个 GLB 原始体积 **`19.48 → 4.14 MiB`（-78.74%）**，逐文件 Gzip-5 传输 **`9.58 → 2.69 MiB`（-71.92%）**；
   - Chrome 10 Mbps / 30 ms 限速首帧中位数：75% Standard Cherry **`4,015.9 → 2,975.4 ms`（-25.91%）**，75% MOA 球帽 **`4,423.5 → 2,151.5 ms`（-51.36%）**；
   - 双样板渲染画质 PSNR 分别为 **57.07 dB**（Standard）与 **57.26 dB**（MOA），无肉眼可见高光断裂、倒角失真或字符偏移；
   - 目录空闲预拉 15 个高频 75%/80% 模型后，Chrome 实测二次访问 **15/15 命中缓存（0 网络传输）**。

---

## 2. 实验一：语音冷启动离线基准（Task B）

### 2.1 实验口径与隔离边界

- **复现入口**：`.venv\Scripts\python.exe -m backend.bench_voice_coldstart`（源码：[bench_voice_coldstart.py](../../../backend/bench_voice_coldstart.py)）。
- **实验设计**：每轮新建服务实例，预热步骤严格在计时区间外完成；冷、热两组交替执行 5 轮取中位数，消除主机瞬时负载漂移；不读取 `.env`、不产生任何付费云端 API 调用、网络审计非回环 DNS/连接尝试为 0。
- **固定模拟网络/权限延迟参数**：`mic = 120 ms`、`ticket = 35 ms`、`vocab = 100 ms`、`WS = 65 ms`、`TLS+prefix = 100 ms`、`token = 20 ms`。Qdrant（64 条 × 256 维向量）与本机 Zipformer ONNX（14M int8）均执行真实本机计算。

### 2.2 独立复验实测结果（5 轮中位数，单位 ms）

| 测量阶段 | 优化前（串行 / 冷态） | 优化后（并行 / 已预热） | 延迟降低 |
| :--- | ---: | ---: | ---: |
| Mic + ASR ready（模拟） | 323.13 | **121.02** | **-62.5%** |
| LLM first reply（模拟） | 123.80 | **22.94** | **-81.5%** |
| Qdrant 64×256 首次检索（本机实测） | 22.03 | **2.20** | **-90.0%** |
| Zipformer 首个 100ms 块（本机 ONNX） | 1.07 | **0.91** | **-14.6%** |
| Zipformer 首个完整编码窗口（本机 ONNX） | 20.17 | **12.36** | **-38.7%** |

### 2.3 局限与待测项

- 云端热词表、WebSocket 握手与 LLM 首包延迟基于离线固定模拟参数，**真实百炼 ASR 与 DeepSeek 公网环境下冷/热启动真人 P50/P95 时延仍需在预览机实测补充**。
- 生产环境启用云端语义模型且未设 `KEYMIND_LLM_WARMUP=0` 时，每次进程启动会发一次 `max_tokens=1` 的系统前缀预热请求（输入前缀可能计费）；应急关闭可直接设 `KEYMIND_STARTUP_WARMUP=0` 或 `KEYMIND_LLM_WARMUP=0` 重启。

---

## 3. 实验二：3D 模型三路压缩与冷启动对照（Task C）

### 3.1 实验口径与可复现条件

- **源文件基准**：固定从压缩前 Git 提交 `646f9ef5fcb18d4350821cce1577c70ea5e3d835` 读取全部 **38 个未压缩 GLB**（`cases/` 7 个、`keycaps/standard/` 20 个、`keycaps/moa/` 11 个），严禁从已量化工作树重复压缩。
- **三组配置**：
  - **Original**：原始未压缩 GLB + 运行时执行 `softenLip(geometry)`；
  - **Meshopt**：先对 20 个标准键帽离线烘焙 `softenLip` 法线（[geometry.ts](../../../frontend/src/features/keyboard3d/geometry.ts) 共用数学实现，228,001 顶点中 9,649 顶点平滑调整，量化前法线往返最大分量误差 **`5.96 × 10⁻⁸`**），移除未使用的源 UV，执行 `EXT_meshopt_compression`（`level: "medium"`，位置与法线均 16 位量化，避免 `high` 模式降到 8 位法线）；
  - **Draco**：同上离线烘焙与去冗余 UV，执行 `KHR_draco_mesh_compression`（`edgebreaker`、`encodeSpeed: 0`、`decodeSpeed: 5`，位置与法线 16 位量化）。
- **浏览器执行环境**：Chrome 159.0.8154.113 Headless、1920×1200 WebGL2 画布、每轮每组启动全新 Chrome 进程、禁用 HTTP 缓存与 GPU 着色器磁盘缓存；三组各自构建独立 Vite 场景包（[build_keyboard_bench.mjs](../../../tools/build_keyboard_bench.mjs)），仅替换 [modelLoader.ts](../../../frontend/src/features/keyboard3d/modelLoader.ts)，不互相污染包体；本地回环 HTTP 实发逐文件 Gzip-5 响应。
- **测试样板**：
  - **75% Standard Cherry**：带旋钮、小屏与逐键多色（实测加载 13 个 GLB）；
  - **75% MOA 球帽**：含高面数 `MOA_6_25u.glb`（实测加载 8 个 GLB）。
- **样本量**：本机不限速每配列每组交错 6 轮（36 次）+ Chrome CDP 限速 10 Mbps / 30 ms RTT 每配列每组交错 3 轮（18 次），合计 **54 次独立冷启动**。

### 3.2 体积与压缩传输量（字节，Gzip 等级 5）

| 方案 | 全部 38 个 GLB | 全部 Gzip-5 | Standard 13 个 | Standard Gzip-5 | MOA 8 个 | MOA Gzip-5 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 20,421,732 (19.48 MiB) | 10,049,247 (9.58 MiB) | 5,126,848 | 2,635,409 (2.51 MiB) | 5,950,196 | 2,867,195 (2.73 MiB) |
| **Meshopt（落地）** | **4,340,720 (4.14 MiB)** | **2,822,179 (2.69 MiB)** | **1,392,804** | **1,076,523 (1.03 MiB)** | **976,020** | **481,573 (0.46 MiB)** |
| Draco | 2,574,988 (2.46 MiB) | 2,189,623 (2.09 MiB) | 828,300 | 747,276 (0.71 MiB) | 574,468 | 463,363 (0.44 MiB) |

解码器增量开销对比（字节）：

| 方案 | Vite 场景包相对 Original 增量 | 增量 Gzip-5 | 独立静态解码文件 | 独立文件 Gzip-5 |
| :--- | ---: | ---: | ---: | ---: |
| Original | 0 | 0 | 0 | 0 |
| **Meshopt（落地）** | **26,247** | **7,358** | **0** | **0** |
| Draco | 7,408 | 2,610 | 250,876（wrapper 58,456 + wasm 192,420） | 76,059 |

### 3.3 Headless Chrome 冷启动首帧中位数（单位 ms）

> 口径：`ready` 与 `首帧` 均从创建画布起算，分别到 `await studio.ready` 与 `studio.renderOnce()` 返回；`GPU 同步后` 额外等待 `gl.readPixels` 读回 1 像素；`含导入首帧` 从动态 `import("/bench.js")` 起算。

**（1）本机不限速回环（每组 6 轮中位数）**

| 75% 样板 | 方案 | 动态导入 | `ready` | 首帧 | GPU 同步后 | 含导入首帧 |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| Standard Cherry | Original | 49.6 | 1,014.3 | 2,043.2 | 2,066.4 | 2,092.7 |
| Standard Cherry | **Meshopt** | 48.1 | **985.8** | **1,971.7** | **1,994.8** | **2,019.8** |
| Standard Cherry | Draco | 52.9 | 1,087.5 | 2,129.3 | 2,148.1 | 2,178.1 |
| MOA 球帽 | Original | 56.5 | 1,061.2 | **1,788.9** | **1,798.8** | **1,845.4** |
| MOA 球帽 | **Meshopt** | 58.3 | **1,050.9** | 1,843.9 | 1,865.3 | 1,900.7 |
| MOA 球帽 | Draco | 50.6 | 1,129.9 | 1,911.5 | 1,920.6 | 1,962.1 |

**（2）Chrome 模拟公网限速 10 Mbps 下行、30 ms RTT（每组 3 轮中位数）**

| 75% 样板 | 方案 | 动态导入 | `ready` | 首帧 | GPU 同步后 | 含导入首帧 | 相对 Original 首帧变化 |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Standard Cherry | Original | 217.1 | 3,017.5 | 4,015.9 | 4,039.4 | 4,233.0 | 基线 |
| Standard Cherry | **Meshopt** | 223.7 | 1,826.2 | **2,975.4** | 3,006.4 | 3,199.1 | **-25.91%** |
| Standard Cherry | Draco | 231.3 | 1,609.9 | 2,860.4 | 2,890.2 | 3,084.4 | -28.77% |
| MOA 球帽 | Original | 227.6 | 3,445.2 | 4,423.5 | 4,436.8 | 4,651.1 | 基线 |
| MOA 球帽 | **Meshopt** | 230.2 | **1,309.1** | **2,151.5** | **2,176.7** | **2,376.7** | **-51.36%** |
| MOA 球帽 | Draco | 225.8 | 1,726.3 | 2,772.1 | 2,783.0 | 2,994.5 | -37.33% |

> 如实说明：MOA 在本机不限速回环下 Meshopt 首帧比原版慢约 55 ms（+3.08%），原因是本机回环传输几乎零耗时，且 WebGL 上下文初始化、PMREM 贴图和首次着色器编译仍占大头；在真实 5–10 Mbps 受限公网带宽下，体积缩减带来 25.9%–51.4% 的显著加速，且配合 `?v=2` 强缓存与空闲预拉，二次打开模型传输耗时降为 0。

### 3.4 画质核验（1920×1200 全画幅 RGB 对比，2,304,000 像素）

| 75% 样板 | 方案 | PSNR (dB) ↑ | MAE ↓ | 最大通道差 | 任一通道差 >8 的像素数 |
| :--- | :--- | ---: | ---: | ---: | ---: |
| Standard Cherry | Original | ∞ | 0.000000 | 0 | 0 |
| Standard Cherry | **Meshopt** | **57.07** | 0.006356 | 57 | 554 (0.024%) |
| Standard Cherry | Draco | 58.60 | 0.005533 | 61 | 499 (0.022%) |
| MOA 球帽 | Original | ∞ | 0.000000 | 0 | 0 |
| MOA 球帽 | **Meshopt** | **57.26** | 0.007574 | 56 | 416 (0.018%) |
| MOA 球帽 | Draco | 57.52 | 0.007065 | 56 | 350 (0.015%) |

并排视觉对比（左 Original / 中 Meshopt / 右 Draco）：

![75% Standard Cherry 三路对比](compare_standard.png)

![75% MOA 球帽三路对比](compare_moa.png)

### 3.5 最终选型依据

- 计入解码器增量后，MOA 冷传输 Meshopt（488,931 B）反而小于 Draco（542,032 B），限速首帧快 **620.6 ms**；不限速下两款样板的 Meshopt 中位数均快于 Draco。
- Meshopt 解码器直接由 `three/addons/libs/meshopt_decoder.module.js` 随包内联（Gzip 后仅 7.4 KB），**无需额外托管 250 KB 的 `/draco/` WASM 文件或维护 Worker 池**，且两款画质 PSNR 均超过 57 dB，肉眼零差异。
- 因此生产方案最终落地 **Meshopt**，Draco 保留在独立离线实验脚本中供未来复测。

---

## 4. 一键复现与回退

```powershell
# 1. 语音冷启动离线基准（零付费、零外网）
.venv\Scripts\python.exe -m backend.bench_voice_coldstart

# 2. 3D 模型三路压缩对照实验（首次需先按 tools/optimize_keyboard_glb.mjs 注释在 $env:TEMP\km-glb-tools 安装编码器）
.venv\Scripts\python.exe -m backend.bench_3d_coldstart
.venv\Scripts\python.exe -m backend.bench_3d_coldstart --mbps 10 --rounds 3

# 3. 实时 RAG 词卡位移 + 3D 空闲预加载与淡入双视口 Chrome 回归
$env:PYTHONUTF8 = "1"
.venv\Scripts\python.exe -m backend.test_browser
.venv\Scripts\python.exe -m backend.test_browser_v3
```

- **回退方式**：按任务粒度分别执行 `git revert 35509da`（Task C）、`git revert 646f9ef`（Task B）、`git revert 6d7dd0a`（Task A）；或仅通过环境变量 `KEYMIND_STARTUP_WARMUP=0` 应急停用后端语音预热。

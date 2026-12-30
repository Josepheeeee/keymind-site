<div align="center">

# ⌘ KeyMind · 机械键盘与配件嵌入式智能导购工作台

**把“填表比参数”重构为“实时语音边说边筛 + 录音中听音/对比/科普 + 零幻觉双专家 + 3D 事实对比”**  
用交互降维打破机械键盘入行壁垒，让新手也能看清事实、听见差异、直接选定。

<p>
  <img src="https://img.shields.io/badge/React-19-263e2b?style=flat-square&logo=react&logoColor=white" alt="React 19" />
  <img src="https://img.shields.io/badge/Tailwind_CSS-v4-356849?style=flat-square&logo=tailwindcss&logoColor=white" alt="Tailwind CSS v4" />
  <img src="https://img.shields.io/badge/Three.js-3D_Studio-2f5238?style=flat-square&logo=threedotjs&logoColor=white" alt="Three.js 3D" />
  <img src="https://img.shields.io/badge/FastAPI-0.168-435e43?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/AgentScope-2.0.13-4a5549?style=flat-square&logoColor=white" alt="AgentScope 2.x" />
  <img src="https://img.shields.io/badge/Protocol-AG--UI_SSE_%2B_WS-60695e?style=flat-square" alt="AG-UI + WS" />
  <img src="https://img.shields.io/badge/Status-V3_台账预览站_(双Worker%2BRedis)_·_正式核价V09待完成-79491b?style=flat-square" alt="V3 台账预览站 (双Worker+Redis) · 正式核价V09待完成" />
</p>

<p>
  <a href="#situation">痛点与对比</a> ·
  <a href="#task">目标与硬边界</a> ·
  <a href="#action">核心交互创新</a> ·
  <a href="#result">验证与边界</a> ·
  <a href="#quickstart">快速开始</a> ·
  <a href="#docs">文档索引</a>
</p>

<img src="docs/assets/pine-search.gif" alt="KeyMind 实时语音边说边筛与全库动态检索实录" width="960" />

<sub>▲ Playwright 实机录屏：语音与条件实时检索联动——输入中途驱动声波电平、关键词字幕高亮与全库命中数（<code>1,000 → 620 → 241 → 43</code>）及候选网格同步刷新。</sub>

</div>

---

<a id="situation"></a>
## 为什么做：降低机械键盘的入行门槛

机械键盘（含键帽、轴体）是一个**概念极度繁杂、入行门槛极高**的垂直品类：

- **入门门槛高（概念太多太碎）**：新手选一把键盘往往同时卡在四个维度——
  - **轴体类型多**：线性 / 段落 / 有声段落 / 磁轴 / 矮轴 / 静音轴、触发压力、声级 `dBA` 与按包向上取整计价；
  - **比例、配列与高度多**：`60% / 65% / 75% / TKL / 98% / 100%` 比例配列、前高与倾角差异；
  - **结构与材质多**：Gasket / Top / Tray 结构、定位板材质、PBT / ABS 键帽高度，以及“铝坨坨”金属套件与塑料壳体的质感/价位分水岭。
- **传统电商表单割裂**：层层勾选、来回翻页、手动记录规格，想听键音还要跳出站外搜测评；每改一个条件就得重看一遍列表。
- **通用 LLM 聊天框不可信**：虽然听得懂人话，但容易编造型号、混淆官网与第三方报价、把“缺失参数”脑补成满足条件，而且文字对话与商品对比页面完全割裂。

<div align="center">
  <img src="docs/assets/interaction-comparison.svg" alt="传统筛选表单 vs 通用 LLM 聊天框 vs KeyMind 嵌入式语音工作台对比" width="960" />
</div>

---

<a id="task"></a>
## 核心目标与工程硬边界

KeyMind 的目标不是再做一个“电商后台”或“套壳客服机器人”，而是通过**重构导购交互方式**把专业选品门槛降下来，同时守住五条工程硬边界：

| 维度 | KeyMind 的工程承诺 |
| :--- | :--- |
| **降门槛的交互** | 不预设用户懂行话；支持**边说边筛**、录音中直接**听音/对比/问术语**、点标签直达科普与全库同屏对比 |
| **零幻觉与确定性** | 价格、规格、声级唯一来自服务端只读目录与确定性查询引擎；硬条件缺证一律标**未知**，双列「只看差异」永不隐藏未知项 |
| **价格口径与门禁隔离** | 正式发布仅采信官网/官方旗舰店核价并经 V09 全量门禁；V3 真实实验台账的视频口述参考价显式标明 `视频参考`，与正式快照物理隔离 |
| **严格同版试听解耦** | 点击即播、全站互斥；V3 真库**仅播放精确匹配本版本的同版实录**（缺音不播放、绝不回退模拟音）；调音量只改听感，不改写实测 `dBA` |
| **决策权归用户** | 对比表**只呈现事实、不打主观分**；语音实时对比、AI 回复内对比与手选区状态严格隔离，写入手选或高代价换轴必须显式确认 |

---

<a id="action"></a>
## 核心交互重构与工程架构

我们从“人去适应复杂表单”转向“**界面实时响应人的自然意图**”，围绕四大核心交互重构全栈架构：

### 1. 交互创新 ①：Skydive 实时语音「边说边筛」与 E19 流式语义预览

不等用户把整段话说完或点发送——开麦说话的**中途**，页面即实现 **① 实时字幕高亮 + ② 条件标签 + ③ 全库实时命中数与候选卡** 三联动刷新；同时支持随时插话改口、手动锁定局部字段与自然口令定稿。

<div align="center">
  <img src="docs/assets/voice-duplex-flow.svg" alt="KeyMind 实时语音双工调度与双修订号隔离流程图" width="960" />
</div>

- **E19 v2 规则先行 + 流式语义预览**：本地规则（`< 1 ms`）先给出确定性条件，再按需通过 SSE NDJSON 逐字段补充语义条件与可撤销推断（如“办公室别吵”“适合女生用”）；统一采用 `minYuan / maxYuan` 元单位线协议由服务端确定性转分，原生结合 BM25 动态 Schema 检索与分层短超时（超时保留已确认规则与已验证字段），并支持 **5 档语音排序**（含 `price_desc` 高价优先）。
- **双修订号隔离与防续说回跳**：`criteriaRevision` 追踪语义条件，`viewActionRevision` 追踪翻页浏览，配合单字段手动锁定标记与 `confirmedCriteria` 保护，解决流式识别中“停顿/语气词续说导致条件回跳”或“旧请求晚到覆盖新条件”的问题；单轮录音支持 **3 分钟**（`02:40` 起提示剩余秒数，转写上限 2000 字）。
- **自然口令定稿与可逆操作**：句尾识别 `说完了 / 结束语音 / 就这些 / 就这么多 / 先这样 / 就这样吧` 等口令时自动剥离（保留句中、否定、疑问与预算短语防误触）；纯筛选直接确认条件，推荐与复杂问答提交一次 `MainAgent` 核验；随时可`撤销一步`、`转文字编辑`或`取消本轮`。

---

### 2. 交互创新 ②：录音中途「听第一个和第二个 → 双列实时对比 → 穿插术语科普 / RAG」

无需反复停录、切页面或跳出站外搜资料——**在同一次开麦说话的过程中**，可以直接串联**筛选 → 试听第一款与第二款 → 把第一款和第二款拉起对比 → 顺口追问不懂的术语**，全程不中断麦克风采音，也不静默覆盖已有手选：

<div align="center">
  <img src="docs/assets/v3-voice-compare.png" alt="录音中实时语音试听与同层双列对比卡实机截图" width="960" />
  <br />
  <sub>▲ 本机 V3 真实台账实机截图：录音中说出「500 以内，听一下第一个和第二个的声音，再拿第一个和第二个对比一下，先听一下左边」——语音条正上方同层弹出实时双列对比卡（WOBKEY Rainy 75 雪墨轴 vs 黑爵 AK820 Pro 海盐轴，起价差 ¥220），左款正在播放同版实录并激活实时 3D 键盘敲击模型，点击「写入手选」并确认后才更新手选栏。</sub>
</div>

<br />

<div align="center">
  <img src="docs/assets/v3-voice-knowledge.png" alt="录音中同层实时术语知识卡与追问防误改筛选实机截图" width="960" />
  <br />
  <sub>▲ 本机 V3 真实台账实机截图：录音筛选「500 以内，75 配列」中途追问「Gasket 结构是什么，98 配列呢」——追问受语境保护绝不覆写已生效的 <code>75%</code> 条件，同时语音条正上方直连知识库混合检索弹出最多 2 条已审核词卡与出处。</sub>
</div>

- **单次流式 NDJSON 驱动 + 消费水位防重放**：`POST /api/v1/catalog/preview/stream` 在同一次流中依次解析筛选条件、`q`（术语追问）与 `cmd`（`play` 试听 / `compare` 对比）。服务端按当前预览页序号、可见双列左右、商品编号或唯一全名确定性核验并回查版本差异；前端与后端通过 `commandOffset` 与转写 `spanStart / spanEnd` 消费水位联动，保证**同轮继续追加筛选时不会重复播放旧试听或篡改当前对比卡**。
- **录音中快查与 RAG Agent 双层协同**：
  - **录音中途快查（低时延同层知识卡）**：直连共享 `Knowledge.retrieve()`（向量 + BM25 + 别名 + 加权 RRF + 可选 Rerank，不二次阻塞调用 `RAGAgent`），在语音条正上方弹出带出处词卡，无可靠依据时明确提示缺据。
  - **对话提交 / 复杂混合问答（`MainAgent` 编排 `RAGAgent`）**：当用户停录提交或在底部输入框发起复合问答（例如比较两款差异并追问原理/规则）时，由 `MainAgent` 通过 `task_dispatch` 同轮并发调度 `QueryAgent` 与 `RAGAgent`，完成服务端强核验后的结构化结论与证据展开。

---

### 3. 交互创新 ③：嵌入式双专家导购 + 统一 Harness 护栏

AI 导购不占用固定侧栏挤压商品网格，而是以悬浮工作区叠加在主舞台上方，支持同一句话同时处理**商品查询/对比 + 术语原理解释**（例如：“*450 以内，为什么调大试听音量分贝没变*”）：

<div align="center">
  <img src="docs/assets/pine-agent.png" alt="嵌入式 KeyMind 智能导购浮窗与同轮选品科普效果" width="920" />
  <br />
  <sub>▲ 本地模型替身联调：<code>MainAgent</code> 同轮并发调用 <code>QueryAgent</code> 与 <code>RAGAgent</code>，导购浮窗同屏展示两款临时对比、参考小计、声级差、同类备选及带来源的知识卡出处。</sub>
</div>

后端采用 **FastAPI + AgentScope 2.x + AG-UI（POST + SSE 游标续读）** 五层架构，`MainAgent` 通过 `task_dispatch`（`SubAgent as Tool`）并发隔离调度两位专家子智能体，并由会话级 `HarnessToolMiddleware` + `ToolResilienceMiddleware` 统一守门：

<div align="center">
  <img src="docs/technical/01-系统总体架构图.svg" alt="KeyMind 系统总体架构图" width="960" />
</div>

- **`QueryAgent`（商品查询子智能体）**：负责口语条件归一化，只能调用确定性查询引擎（整数分 `Money` 计算、官方参考价、整包取整、同级偏好并排取舍、双列对比与同类备选）。
- **`RAGAgent`（知识问答子智能体）**：负责术语、声级测试规范、配列尺寸、键帽工艺与核价规则解释。基于 `knowledge/` 结构化知识库（398 张已核验词卡），采用 **`title/aliases/body` 全文倒排 + 共享加权 RRF + 向量缓存（4 并发批量编码与连接池复用）+ 可选 Rerank 融合召回**，支持跨品类联动检索，严格只读且强制回查 `sourceId` / `passageId` 出处。
- **统一 Harness 三段式护栏**：`Pre-Call`（权限/顺序硬拦截）→ `In-Call`（超时/熔断/改口即时取消）→ `Post-Call`（Schema 校验、`LoopDetector`、L3 注入过滤与服务端 ID/价格/出处强核验）。

---

### 4. 交互创新 ④：V3 真实商品台账、开源 3D 键盘建模与 4 块分层事实对比

面向真实商品数据落地，KeyMind 新增了可按环境变量只读切换的 **V3 真实键盘台账预览模式（`KEYMIND_CATALOG_V3`）**，将 **184 款型号 / 1,129 张独立版本卡**、**纯白正俯拍与 Three.js 3D 影棚建模**、**标签科普联动筛选**与 **4 块分层详情/对比** 融为一体（与旧版模拟库及正式 V09 发布门禁物理隔离）：

<div align="center">
  <img src="docs/assets/v3-catalog-popover.png" alt="V3 真实键盘台账网格、纯白正俯拍封面与点击规格标签科普联动筛选" width="960" />
  <br />
  <sub>▲ V3 真实键盘台账总览（1,129 版本）：卡片统一采用 960×600 纯白正俯拍静图（白底实拍优先，缺图或人工调色由 AgX 柔光箱 3D 影棚补齐），点击 <code>Gasket</code> 等规格标签先弹出带出处的白话科普，再由用户一键「按此条件筛选」。</sub>
</div>

<br />

<div align="center">
  <img src="docs/assets/v3-detail-3d.png" alt="V3 4 块分层版本详情抽屉：3D 交互键盘、三视角切换、同版多段实录与真实评测口碑" width="960" />
  <br />
  <sub>▲ 新版 4 块分层详情抽屉：顶部支持「3D 交互模型（拖拽旋转/缩放/点按试敲）· 正俯拍静图 · 官方实拍原图」三视角切换与多段同版实录试听；下方依次展开真实评测口碑（可点开视频原话、BV 号与时间戳）、核心 24 项规范参数表与底部长尾细节折叠栏。</sub>
</div>

<br />

<div align="center">
  <img src="docs/assets/v3-compare-matrix.png" alt="V3 双列事实对比矩阵：跨款参考起价差、多段同版实录试听与 24 项核心参数" width="960" />
  <br />
  <sub>▲ V3 手选双列事实对比（WOBKEY Rainy 75 雪墨轴 vs 黑爵 AK820 Pro 海盐轴）：顶部并排展示起价差、同版实录试听与换位操作，下方共享真实评测口碑与 4 组 24 项核心参数表（「只看差异」永不隐藏未知项）。</sub>
</div>

<br />

<div align="center">
  <img src="docs/assets/pine-typing.gif" alt="全站互斥试听与按键波浪下压反馈实录" width="920" />
  <br />
  <sub>▲ 模拟目录互斥试听动效实录：点击左款触发 75% 配列按键波浪下压，点击右款自动互斥接管并切换至 98% 键盘反馈；在 V3 真库中，列表和语音对比卡仅在播放<strong>同版实录</strong>时按需加载 Three.js 3D 敲击模型，缺同版录音不播放且绝不回退模拟音。</sub>
</div>

- **纯白正俯拍三层管线与开源 3D 影棚（T1 / T3 / T5 / T6）**：复用 MIT 许可的六配列 Blender GLB 模具与 Three.js AgX 柔光箱棚光，支持从俯拍图逐键取色与顶面刻字；静态封面优先直出白底正俯拍实拍、可选显式离线 AI 转正、质检未过或手动调色自动使用 3D 影棚；配套仅本机开关（`KEYMIND_MEDIA_REVIEW=1`）可见的相册式挑图与配色微调工作台。
- **扩展筛选与跨字段联合拒答**：V3 模式补齐轴体类型、外壳材质、结构、连接方式细分、旋钮与小屏筛选，接入跨品类双轨近似召回引擎与跨字段成对联合可行性拒答（组合无解时拒绝返回虚假匹配；单字段缺证允许宽松放行并显式展示黄色待核实提醒）；键帽/轴体页签在真库整理完成前展示明确过渡提示，不与模拟库混显。
- **本机记录、购物车与语音留存**：同一浏览器按目录模式独立恢复任务、对话、手选、[本机购物车](docs/assets/pine-cart.png)和滚动位置（`keymind.v2` / `keymind.v3`），默认保留 90 天，支持长期保留与删除；生产环境设置 `KEYMIND_VOICE_LOG=0` 关闭语音留存，临时回听抽屉与 `TEMP_TEST_ONLY` 标记已移除（核验见[维护手册](docs/上线与维护.md#测试录音与上线前清理)）。

---

<a id="result"></a>
## 工程化架构与核心亮点

Wave 0 定义公共契约，Wave 1 按九个工程维度并行开发，Wave 2 集成，Wave 3 接通运行时并在真实台账上验证。分支取舍及集成问题见 [ADR-001](docs/adr/ADR-001-agent-engineering-multi-branch-review.md)。

- **编排与 Loop**。确定性前置路由直接处理“怎么用”等请求，复杂任务按显式 DAG 调度。终止工具返回后省去最后一次模型调用，层次化 Deadline 树把取消与超时传到 SQLite，打断执行中的查询。
- **多 Agent、上下文与记忆**。专家按类型化契约交付结果，默认 `GroundedSynthesizer` 将回答锚定到已核验事实。三层上下文压缩配合 KV Prefix Cache，`MemoryLedger` 在断线后恢复约束，漏斗状态机推进选购。手动筛选、导购、语音定稿零匹配时均可一键放宽。
- **统一 Harness 与安全**。调用前、中、后分层防注入，配合三级 Redis 限流、全站每日费用熔断和生产 Fail-Closed。全局日志脱敏，OTel 与 Prometheus 记录链路和指标，脱敏 `TurnCassette` 支持离线回放。
- **标准协议与分布式基建**。基于 `mcp 2.4.1` 提供[只读 Server](backend/mcp_bridge/server.py) 与 [Client](backend/mcp_bridge/client.py)，通过 `/.well-known/agent.json` 公布 A2A 能力。Redis 6.0/7.x 覆盖全部运行态端口与异步反馈队列，Docker Compose 可启动可观测栈。
- **EvalOps 与实测基准**。[E22 工程基准总报告](docs/experiments/E22_engineering_benchmark/REPORT.md)记录五维离线 **90/90**、真模型 **8/10**（计划 12 例，累计 3 个降级轮次后停跑）。三项红线均为 0，KV 前缀命中率 **96.04%**，花费 **¥0.01984**。两例失败分别涉及漏澄清和引用结构错误。ECS 浏览与健康检查混合负载 **160/160** 返回 200，吞吐 **38.4 QPS**。

在仓库根目录激活虚拟环境后按需单独运行。MCP 使用 stdio，回放路径替换为已有脱敏文件。

```bash
python -m backend.mcp_bridge
python -m backend.harness_replay path/to/cassette.json
python -m deploy.loadtest.mixed_load --in-process --concurrency 20
python -m evals.suite_runner --mode offline
```

## 工程验证与当前边界

### 当前进度

- **核心索引与规划入口**：[产品任务清单](docs/TASKS.md) · [通用台账与近似召回设计](docs/technical/12-通用商品台账与泛化近似召回设计.md) · [真实照片/3D/新版卡片设计](docs/technical/13-真实商品照片3D建模与新版卡片交互设计.md) · [商品检索索引与缺口](docs/research/2026-12-24/README.md) · [视频批采 V3 方案](docs/technical/11-商品视频批量采集方案.md)
- **知识库与混合 RAG**：[知识库](knowledge/README.md)已扩充到 398 张核验词卡，E22 真模型评测使用此版本。以下保留扩充前 78 张词卡、94 题的历史对照。
  - 离线词法替身（`OfflineVectors / OfflineRank`）：加权 RRF 与 RRF+Rerank 均达 **Top-3 81/81（100.0%）与拒答 13/13（100.0%）**；
  - 真实百炼 `text-embedding-v4` 全量检索（连接池复用 + 4 并发批量编码优化后）：78 条词卡冷启动编码由 `32.06s` 降至 **`3.33s`**，94 题全量检索 **`P50 378.9 ms / P95 799.6 ms`**，**Top-1 81/81、拒答 13/13、降级 0**。
- **实时语音与 E19 v2 语义预览**：[E18 四模型对照](docs/experiments/E18/README.md)选定百炼 `qwen-audio-3.1-asr-flash-streaming`（断句 300 ms，未指定提供商时默认本地离线 Zipformer）；[E19 v2 杭州 ECS 万字段流式对照](docs/experiments/E19/REPORT.md)中，`deepseek-flash` 流式 `hybrid` 达到整例 **40/43（93.0%）**、实际条件 **41/43（95.3%）**、零代码鼠标 **7/7**、Schema Recall@20 **43/43**（召回 P50 `0.75 ms`）、首语义 P50 **`467.9 ms`**、定稿 P50 **`523.9 ms`**、0 错误（真人端到端改口 P95 与 3 分钟满时长仍待实测）。
- **V3 真实商品实验台账、媒体与 E20 离线盲测**：
  - 已从视频采集原料落库 **184 款键盘型号 / 1,129 张独立版本卡**（`.local/experimental_v3/catalog_v3.db`，其中 **153 张**绑定 **436 段**同版实录 WAV），T1–T6 已完成本机审阅提交（十款真库试点 7 款白底实拍 + 3 款 AgX 3D 影棚），T6.5 搜图补源进行中；
  - [E20 四维 OOD 离线盲测](docs/experiments/E20/REPORT.md)已通过防泄漏审计（`146/146`），标注硬条件下 6,750 张返回卡零硬违规、零证据污染，但**离线词法替身下泛化排序与端到端解析未达标**（待在预览机执行真实向量/重排 `--live` 五路评测）；
  - 全品类采集清单已覆盖 **167 品牌/工作室、1,088 条型号**，但通过 **V09 官网核价完整终验**的正式首发版本仍为 **0 款**（正式发布待 V09）。

### 本机验证基线与 CI 入口

| 验证维度 | 覆盖内容 | 校验方式与入口 |
| :--- | :--- | :--- |
| **前端工程与格式门禁** | Prettier 格式检查、TypeScript 类型检查、Three.js / Vite 按需分包构建 | `pnpm --dir frontend exec prettier --end-of-line auto --check "src/**/*.{ts,tsx,css}"`<br>`pnpm --dir frontend run build` |
| **Node 离线单测** | 静态目录筛选、语音状态机、指令消费水位、持久化隔离、播放器与 V3 目录/3D 单测 | `node --test tests/*.test.js frontend/*.test.mjs` |
| **后端与实验离线单测** | 领域核价、Harness、AG-UI/双专家、RRF 检索、E19 语义预览、V3 建库/召回/媒体/3D、Phase 4 发布门禁、E18/E19 与视频采集流水线 | `python -m unittest discover -s backend -p "test_*.py"`<br>`python -m unittest discover -s docs/experiments/E19 -p "test_*.py"`<br>`python -m unittest discover -s pipelines/video_intake -p "test_*.py"` |
| **双宽度 Chrome 端到端回归** | 1440×860 与 390×860 模拟库全流程回归 + **V3 1,129 版本真库回归**（标签科普筛选、3D 详情/试听、24 参数只看差异、实时语音对比卡） | `python -m backend.test_browser`<br>`python -m backend.test_browser_v3` |
| **知识库与商品召回评测** | RAG 离线/`--live` 评测；E20 OOD 防泄漏审计与五路对照 | `python -m backend.knowledge_eval`<br>`python -m evals.product_recall.check_ood_leakage` |
| **真模型与云端冒烟（显式触发）** | DeepSeek Flash 四项场景（V03/V05/V06/V07）、DashScope `text-embedding-v4` 与百炼流式收音 | `backend/smoke_live.py` / `backend/smoke_cloud.py`<br>（详见 [CI/CD 工作流](.github/workflows/ci.yml)） |

### 当前阶段边界声明（如实披露）

> - **工程基线与 V3 本机预览已就绪**：v2.0 前后端模块化架构（React 19 + Tailwind CSS v4 + Three.js + FastAPI + AgentScope 2.x + AG-UI + Skydive/E19 实时语音试听/对比/词卡 + Phase 4 发布门禁 + GitHub Actions 离线 CI）及 V3 真实键盘台账只读预览均已通过本机离线与双宽度浏览器回归。
> - **V3 已部署至阿里云 2C2G ECS 预览环境**。本机默认使用模拟目录。预览站展示视频口述参考价，正式发布仍需全量官网核价与同版媒体终验（V09）、真人验收及发布授权。E20 真向量评测和真人多轮语音、3 分钟上限实测仍待完成，见[产品任务](docs/TASKS.md)与[上线与维护](docs/上线与维护.md)。

---

<a id="quickstart"></a>
## 快速开始

### 1. v2.0 本机全栈工作台（默认模拟目录）

环境要求：**Python 3.12**、**Node.js 24**、**pnpm 11**（完整环境变量与 `.env` 说明见 [上线与维护](docs/上线与维护.md#1-本机联调与运行配置v20)）：

```powershell
# 1. 创建虚拟环境并安装后端依赖
python -m venv .venv
.venv/Scripts/python -m pip install --no-cache-dir -r backend/requirements.txt

# 2. 生成本机联调只读快照（.local/sample.db）
.venv/Scripts/python -m backend.seed

# 3. 安装依赖并构建前端工作台
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend run build

# 4. 启动服务（默认托管 frontend/dist，单进程模式）
.venv/Scripts/python -m uvicorn backend.composition:app --host 127.0.0.1 --port 8788 --no-access-log
```

启动后访问 `http://127.0.0.1:8788`。如需接入 DeepSeek 对话与语义预览、百炼实时语音或兼容向量/重排服务，在仓库根目录配置 `.env` 后重启即可；未配置密钥时，手工浏览、对比、规则筛选与试听仍可离线运行。

### 2. 只读接入 V3 真实键盘台账与本机挑图台（可选）

当本机已准备好 `.local/experimental_v3/catalog_v3.db` 及媒体目录时，可单独启用 V3 真实台账预览（无需重建模拟库，详情与回退见 [主站只读接入 V3 台账](docs/上线与维护.md#主站只读接入-v3-台账) 与 [本机挑图与配色工作台](docs/上线与维护.md#本机挑图与配色工作台)）：

```powershell
$env:KEYMIND_CATALOG_V3 = (Resolve-Path .local/experimental_v3/catalog_v3.db).Path
$env:KEYMIND_VOICE_LOG = '0'
.venv/Scripts/python -m uvicorn backend.composition:app --host 127.0.0.1 --port 8788 --no-access-log
```

### 3. v0.1 纯静态教学基线

直接打开 [public/index.html](public/index.html) 即可离线体验纯前端版 1000 款模拟键盘筛选与双款对比，也可运行教学基线测试：

```powershell
node --test tests/search.test.js tests/price-pilot.test.js
node learn/progress.js
```

---

<a id="docs"></a>
## 文档与仓库导航

<details>
<summary><b>点击展开：完整架构专题文档（01–13b）、实验报告、知识库与产品/运维手册索引</b></summary>

| 想了解的内容 | 文档入口 |
| :--- | :--- |
| 产品目标、核心交互、硬规则与验收用例 | [产品需求文档（PRD）](docs/PRD.md) · [产品任务](docs/TASKS.md) |
| 系统架构总纲、术语表与架构决策记录（ADR） | [技术设计与架构](docs/技术设计与架构.md) · [系统总体架构图](docs/technical/01-系统总体架构图.svg) · [领域术语表](GLOSSARY.md) |
| 宿主网站嵌入与前后端职责分层 | [01 · 总体架构与网站嵌入设计](docs/technical/01-总体架构与网站嵌入设计.md) |
| `MainAgent` 与 `QueryAgent` / `RAGAgent` 编排 | [02 · 多智能体编排设计](docs/technical/02-多智能体编排设计.md) |
| 实时语音、Skydive 双工调度与 E18 / E19 实验 | [03 · 实时语音与 Skydive 调度设计](docs/technical/03-实时语音与Skydive调度设计.md) · [E18 语音对照](docs/experiments/E18/README.md) · [E19 流式语义报告](docs/experiments/E19/REPORT.md) |
| 统一 Harness 护栏与防幻觉边界 | [04 · Harness 与安全护栏设计](docs/technical/04-Harness与安全护栏设计.md) |
| 确定性查询引擎与混合检索 RAG | [05 · 商品查询引擎与知识库 RAG 设计](docs/technical/05-商品查询引擎与知识库RAG设计.md) · [知识库维护与评测](knowledge/README.md) |
| AG-UI / 语音接口契约与演进路线 | [06 · 接口契约与演进路线](docs/technical/06-接口契约与演进路线.md) |
| 前端模块化架构、Design Tokens 与 UI 规范 | [07 · 前端架构与 UI 交互设计](docs/technical/07-前端架构与UI交互设计.md) · [09 · 前端视觉与交互设计提案](docs/technical/09-前端视觉与交互设计提案.md) |
| 生产部署拓扑、反代、CI/CD 与 Ubuntu 部署包 | [08 · 部署运维与 CI/CD 设计](docs/technical/08-部署运维与CICD设计.md) · [上线与维护](docs/上线与维护.md) · [Ubuntu 22.04 部署手册](deploy/README.md) |
| 通用商品台账、双轨近似召回与 E20 OOD 盲测 | [10 · 商品混合召回规划](docs/technical/10-商品混合召回现状与后续计划.md) · [12 · 通用商品台账与泛化近似召回设计](docs/technical/12-通用商品台账与泛化近似召回设计.md) · [E20 盲测报告](docs/experiments/E20/REPORT.md) · [A–K 实验与修复总报告](docs/experiments/resume-eval/README.md) |
| 真实商品照片、开源 3D 影棚建模与新版卡片交互 | [13 · 照片/3D/新版卡片设计](docs/technical/13-真实商品照片3D建模与新版卡片交互设计.md) · [13b · 图片搜索补源设计](docs/technical/13b-图片搜索补源步骤设计.md) |
| 键盘与轴体视频采集方案与全品类调研台账 | [11 · 商品视频批量采集方案](docs/technical/11-商品视频批量采集方案.md) · [目录索引与缺口](docs/research/2026-12-24/README.md) · [参数采集规范](docs/商品详细参数采集规范.md) · [全品类清单](docs/键盘全品类品牌型号清单.md) |
| 旧版文档、视频采集 V1/V2 与 E01–E17 归档 | [历史文档与实验归档](docs/archive/README.md) · [video_intake V2 归档](docs/archive/video_intake_v2/README.md) |
| 个人工程学习主线与仓库协作约定 | [九条学习主线](learn/README.md) · [建站实操](docs/建站实操.md) · [协作约定](AGENTS.md) · [变更记录](CHANGELOG.md) |

</details>

<details>
<summary><b>点击展开：仓库目录结构树（<code>keymind-site/</code>）</b></summary>

```text
keymind-site/
├── .github/workflows/ci.yml               GitHub Actions 离线 CI 门禁与手动真模型冒烟
├── README.md                              项目总览、实机演示与索引入口
├── AGENTS.md                              协作约定
├── CHANGELOG.md                           变更记录
├── GLOSSARY.md                            领域术语表
├── backend/                               v2.0/V3 Python + FastAPI + AgentScope 后端（DDD 分层）
│   ├── presentation/                      AG-UI SSE、实时语音 WS、目录/知识速查/媒体与本机挑图台接口
│   ├── application/                       Orchestrator、MainAgent / QueryAgent / RAGAgent、查询用例
│   ├── domain/                            商品目录、官方核价、整包预算与硬条件领域模型
│   ├── infrastructure/                    Harness 护栏、只读快照、E19 语义预览、V3 适配器、RRF 检索、ASR
│   ├── experimental_v3/                   跨品类台账建库、双轨近似召回、照片采集、3D 影棚批渲染与 AI 转正
│   ├── composition.py                     服务装配入口（托管 frontend/dist，支持 KEYMIND_CATALOG_V3）
│   ├── knowledge_build.py / knowledge_eval.py  知识库构建校验与 94 题离线/真向量评测工具
│   ├── release.py                         Phase 4 首发门禁检查、构建、切换、撤销与回退工具
│   ├── seed.py                            本机联调快照构建器（生成 .local/sample.db）
│   ├── smoke_live.py / smoke_cloud.py     显式真模型与百炼云端冒烟脚本
│   └── test_*.py                          后端单测（含 test_browser.py / test_browser_v3.py 双宽度回归）
├── frontend/                              v2.0/V3 React 19 + TypeScript + Tailwind CSS v4 + Three.js 工作台
│   ├── public/models/keyboard3d/          MIT 开源 Blender 六配列 GLB 模具与许可声明
│   ├── src/                               styles / services / app / features（catalog / compare / keyboard3d / voice / agent）
│   └── *.test.mjs                         语音状态机、指令解析、持久化、3D 与 V3 目录离线测试
├── knowledge/                             结构化键盘领域知识库与 94 题评测集
│   ├── sources.json                       52 条可追溯来源台账（verified / blocked_or_403 状态）
│   ├── rule.json / official.json / community.json  站内规则、技术百科与社区主观用语词卡（398 张已核验）
│   ├── eval.tsv                           94 题跨品类正例与拒答负例回归题集
│   └── README.md                          词卡登记、复核与评测说明
├── evals/
│   └── product_recall/                    E20 四维 OOD 盲测集（dev/blind_test）、冻结清单与防泄漏审计脚本
├── pipelines/
│   └── video_intake/                      B 站视频采音与字幕切段流水线 V2 及离线测试
├── deploy/                                Ubuntu 22.04 2C2G 部署脚本、Nginx 反代、systemd 与发布核验
├── docs/                                  核心文档体系、实验报告、调研台账与视觉资产
│   ├── assets/                            README 对比图、语音流图、实机 GIF 与 V3 高清截图
│   ├── technical/                         01–13b 架构/召回/采音/3D 专题文档 + SVG 总体架构图
│   ├── adr/                               架构决策记录（双修订号、手选隔离、语义 Design Tokens）
│   ├── experiments/                       E18 语音对照、E19 流式语义预览、E20 OOD 盲测与 E22 工程基准
│   ├── research/2026-12-24/               1,088 款全品类商品检索台账与缺口清单（CSV）
│   ├── archive/                           旧版文档、视频采集 V1/V2 与历史实验（E01–E17）归档
│   ├── *-catalog-checklist.csv            全量/键盘/轴体/键帽采集核验清单
│   └── PRD.md / TASKS.md / 上线与维护.md / 建站实操.md / 商品详细参数采集规范.md / 键盘全品类品牌型号清单.md
├── demo/                                  历史过渡试用原型与离线实验测试
├── public/                                v0.1 静态教学站发布目录
├── tools/                                 本地 SQLite 试验工具
├── tests/                                 Node 离线自动化测试
├── learn/                                 个人工程学习主线
└── netlify.toml                           v0.1 静态教学站发布配置
```

</details>

<div align="center">

# ⌘ KeyMind · 机械键盘与配件嵌入式智能导购工作台

**把“填表比参数”重构为“实时语音边说边筛 + 零幻觉多智能体 + 事实双列对比”**  
用交互降维打破机械键盘入行壁垒，让新手也能看清事实、听见差异、直接选定。

<p>
  <img src="https://img.shields.io/badge/React-19-149eca?style=flat-square&logo=react&logoColor=white" alt="React 19" />
  <img src="https://img.shields.io/badge/Tailwind_CSS-v4-06b6d4?style=flat-square&logo=tailwindcss&logoColor=white" alt="Tailwind CSS v4" />
  <img src="https://img.shields.io/badge/FastAPI-0.168-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/AgentScope-2.0.13-ff5a1f?style=flat-square" alt="AgentScope 2.x" />
  <img src="https://img.shields.io/badge/Protocol-AG--UI_SSE_%2B_WS-6366f1?style=flat-square" alt="AG-UI + WS" />
  <img src="https://img.shields.io/badge/Status-v2.0_工程基线_(模拟目录)-ffb95f?style=flat-square" alt="v2.0 工程基线" />
</p>

<p>
  <a href="#situation">痛点与对比</a> ·
  <a href="#task">目标与硬边界</a> ·
  <a href="#action">核心交互创新</a> ·
  <a href="#result">验证与边界</a> ·
  <a href="#quickstart">快速开始</a> ·
  <a href="#docs">文档索引</a>
</p>

<img src="docs/assets/pine-catalog.png" alt="KeyMind 商品总览" width="960" />

<sub>▲ KeyMind v2 本机模拟库。顶部搜索、排序和购物车，底部可语音或键入条件。需要回答时，导购在输入框上方展开。</sub>

</div>

---

<a id="situation"></a>
## 🎯 S · Situation（为什么做：降低高门槛与旧交互之痛）

机械键盘（含键帽、轴体）是一个**概念极度繁杂、入行门槛极高**的垂直品类：

- **入门门槛高（概念太多太碎）**：新手选一把键盘往往同时卡在四个维度——
  - **轴体类型多**：线性 / 段落 / 静音轴、触发压力、声级 `dBA` 与按包向上取整计价；
  - **比例、配列与高度多**：`60% / 65% / 75% / TKL / 98%` 比例配列、前高与倾角差异；
  - **键帽与壳体类型多**：PBT / ABS 等键帽材质与高度、键位覆盖，以及“铝坨坨”金属套件与塑料壳体的质感/价位分水岭。
- **传统电商表单割裂**：层层勾选、来回翻页、手动记录规格，想听键音还要跳出站外搜测评；每改一个条件就得重看一遍列表。
- **通用 LLM 聊天框不可信**：虽然听得懂人话，但容易编造型号、混淆官网与第三方报价、把“缺失参数”脑补成满足条件，而且文字对话与商品对比页面完全割裂。

<div align="center">
  <img src="docs/assets/interaction-comparison.svg" alt="传统筛选表单 vs 通用 LLM 聊天框 vs KeyMind 嵌入式语音工作台对比" width="960" />
</div>

---

<a id="task"></a>
## 🧭 T · Task（核心目标与硬边界）

KeyMind 的目标不是再做一个“电商后台”或“套壳客服机器人”，而是通过**重构导购交互方式**把专业选品门槛降下来，同时守住四条工程硬边界：

| 维度 | KeyMind 的工程承诺 |
| :--- | :--- |
| **降门槛的交互** | 不预设用户懂行话；支持**边说边筛**、对话内直达科普、全库同屏对比与站内互斥试听 |
| **零幻觉与确定性** | 价格、规格、声级唯一来自服务端只读目录与确定性查询引擎；硬条件缺证一律标**未知**，不放行推荐 |
| **官网优先核价** | 优先采用品牌官网公开标价，无报价时采用官方旗舰店标价，不采信第三方报价；轴体按整包向上取整、运费单列 |
| **决策权归用户** | 对比表**只呈现事实、不打主观分**；AI 回复内对比与底部手选区状态隔离，写入手选或切换高代价方案必须显式确认 |

---

<a id="action"></a>
## ⚡ A · Action（重构交互方式与工程架构）

我们从“人去适应复杂表单”转向“**界面实时响应人的自然意图**”，围绕三大核心交互重构整个全栈架构：

### 1. 交互创新 ①：Skydive 实时语音「边说边筛」

不等用户把整段话说完或点发送——开麦说话的**中途**，页面即实现 **① 实时字幕 + ② 条件标签 + ③ 全库实时命中数与候选卡** 三联动刷新；同时支持随时插话改口、手动锁定局部字段与口令定稿。

<div align="center">
  <img src="docs/assets/voice-duplex-flow.svg" alt="KeyMind 实时语音双工调度与双修订号隔离流程图" width="960" />
</div>

- **双修订号隔离防覆盖**：`criteriaRevision` 追踪语义条件，`viewActionRevision` 追踪翻页浏览，配合单字段手动锁定标记，彻底解决流式识别中“旧请求晚到覆盖新条件”或“页面刷新反抢麦克风”的问题。
- **口令定稿与可逆操作**：句尾识别 `说完了` / `结束语音` / `就这些` 时自动剥离口令，纯筛选直接确认条件，推荐与问答提交一次 `MainAgent` 核验；语音预览过程绝不改写手选对比与历史记录，随时可`撤销一步`、`转文字编辑`或`取消本轮`。

<div align="center">
  <img src="docs/assets/pine-wave.png" alt="语音输入的电平与识别高亮" width="920" />
  <br />
  <sub>▲ 模拟转写和电平测试。识别到「500 以内」后高亮预算并刷新列表，模拟库命中 620 款。</sub>
</div>

---

### 2. 交互创新 ②：嵌入式双专家导购 + 统一 Harness 护栏

AI 导购不再占用固定侧栏挤压商品网格，而是以悬浮工作区叠加在主舞台上方，支持同一句话同时处理**筛选条件改动 + 术语原理解释**（例如：“*450 以内，为什么调大试听音量分贝没变*”）：

<div align="center">
  <img src="docs/assets/pine-agent.png" alt="嵌入式 KeyMind 智能导购浮窗与同轮选品科普效果" width="920" />
  <br />
  <sub>▲ 本地模型替身联调。导购浮窗展示两款的参考小计、声级差和知识卡出处。</sub>
</div>

后端采用 **FastAPI + AgentScope 2.x + AG-UI（POST + SSE 游标续读）** 五层架构，`MainAgent` 通过 `task_dispatch`（`SubAgent as Tool`）并发隔离调度两位专家子智能体，并由会话级 `HarnessToolMiddleware` + `ToolResilienceMiddleware` 统一守门：

<div align="center">
  <img src="docs/technical/01-系统总体架构图.svg" alt="KeyMind 系统总体架构图" width="960" />
</div>

- **`QueryAgent`（商品查询子智能体）**：负责口语条件归一化，只能调用确定性查询引擎（整数分 `Money` 计算、官网优先核价、整包取整、同级偏好并排取舍）。
- **`RAGAgent`（知识问答子智能体）**：负责术语、声级测试规范与核价规则解释（BM25 / 别名 + 可选 Qdrant 向量混合检索），严格只读且强制回查 `sourceId` / `passageId` 出处。
- **统一 Harness 三段式护栏**：`Pre-Call`（权限/顺序硬拦截）→ `In-Call`（超时/熔断/改口即时取消）→ `Post-Call`（Schema 校验、`LoopDetector`、L3 注入过滤与服务端 ID/价格/出处强核验）。

---

[商品混合召回尚未实施](docs/technical/10-商品混合召回现状与后续计划.md)，待真实商品数据采集、核验完成后另行评估。

### 3. 交互创新 ③：D 版事实双列对比 + 站内互斥试听

在模拟库输入「五百以内，必须无线」，再问「第一款和第五款的区别」。[临时对比](docs/assets/pine-pair.png)中可以要求「把左边加入购物车」或「我想听左边的声音」。[本机购物车](docs/assets/pine-cart.png)只记选购清单。模拟键盘图和通用示范音用于交互演示。

把原本分散在多页的参数表收敛成统一的 **D 版事实双列对比矩阵**（详情抽屉、手选对比与导购回复共用一套组件）：

<div align="center">
  <img src="docs/assets/pine-compare.png" alt="D 版事实双列对比视图" width="920" />
  <br />
  <sub>▲ 手选双列可按左右加购和试听。「只看差异」保留未知项和测量条件不同的声级行。</sub>
</div>

- **事实透明**：每一列绑定稳定 `versionId`，明确标示核价来源（官网 / 旗舰店）、核价日期与测量条件；轴体同时展示同版压力曲线。
- **站内试听与分贝解耦**：点击即播、全站互斥播放；调整试听播放器音量仅影响听感，绝不改写实测 `dBA` 行，播放异常支持原位重试与一键反馈待核验。
- **双模式状态保护**：普通模式同机同浏览器自动恢复任务与滚动位置（默认 90 天，支持长期保留/删除）；**临时模式**纯内存运行，退出即丢弃且零统计、零语音日志落盘。

---

<a id="result"></a>
## 📊 R · Result（工程验证与当前边界）

### 当前进度

- [新版前端与剩余任务](docs/TASKS.md) · [商品检索索引与缺口](docs/research/2026-12-24/README.md) · [商品混合召回计划](docs/technical/10-商品混合召回现状与后续计划.md)
- [E18 四模型对照](docs/experiments/E18/README.md)中，Qwen Audio 3.1 命中 54/63 个关键词，术语组 19/19。显式开启百炼时默认采用该模型，断句 300 ms。未指定提供商时使用本地识别。真人端到端 P95 待测。

### 本机验证基线与 CI 入口

| 验证维度 | 覆盖内容 | 校验方式与当前基线 |
| :--- | :--- | :--- |
| **前端工程与交互回归** | TypeScript 类型检查、Prettier 格式、Vite 构建、1440px / 390px 双宽度 Chrome 全流程回归（总览/筛选/详情/D 版对比/临时模式/弹窗/模拟语音与试听） | `pnpm --dir frontend run build`<br>`python -m backend.test_browser`（1440 / 390 双宽度通过） |
| **核心筛选与语音状态机** | 1000 款目录边界筛选、静音优先、未知项隔离、Skydive 一步撤销与改口防覆盖 | `node --test tests/*.test.js frontend/*.test.mjs`（36/36 通过） |
| **后端领域、Harness 与发布门禁** | 确定性核价、整包取整、Main/Query/RAG 并发与拒答、Pre/In/Post 护栏、Phase 4 首发核验/只读快照原子切换与跨修订撤销 | `python -m unittest discover -s backend -p "test_*.py"`（35/35 通过，本地 ASR 离线配置） |
| **真模型与云端冒烟（显式触发）** | DeepSeek Flash 四项模拟目录场景（V03/V05/V06/V07）与百炼流式建连收音（当前默认 `qwen-audio-3.1-asr-flash-streaming`） | `backend/smoke_live.py` / `backend/smoke_cloud.py`<br>（详见 [CI/CD 工作流](.github/workflows/ci.yml)） |

### ⚠️ 当前阶段边界声明（如实披露）

> - **工程基线已就绪**：v2.0 前后端模块化架构（React 19 + Tailwind CSS v4 + FastAPI + AgentScope 2.x + AG-UI + Skydive 语音调度 + Phase 4 发布门禁 + GitHub Actions 离线 CI）已完成本地开发与离线回归。
> - **尚未公开上线**：当前默认内置**1000 款模拟键盘与少量样例词卡**供联调与架构验证；**真实首发商品快照、正式审核知识库替换、真人多轮改口延迟及公网发布**仍待最终验收与授权（见 [产品任务](docs/TASKS.md) 与 [上线与维护](docs/上线与维护.md)）。

---

<a id="quickstart"></a>
## 🚀 快速开始

### v2.0 本机全栈工作台（推荐）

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

# 4. 启动服务（默认托管 frontend/dist）
.venv/Scripts/python -m uvicorn backend.composition:app --host 127.0.0.1 --port 8788 --no-access-log
```

启动后访问 `http://127.0.0.1:8788`。如需接入 DeepSeek 对话模型、百炼实时语音或兼容向量检索，在仓库根目录配置 `.env` 后重启即可；未配置密钥时，手工浏览、对比与确定性筛选仍可完整离线运行。

### v0.1 纯静态教学基线

直接打开 [public/index.html](public/index.html) 即可离线体验纯前端版 1000 款模拟键盘筛选与双款对比，也可运行教学基线测试：

```powershell
node --test tests/search.test.js tests/price-pilot.test.js
node learn/progress.js
```

---

<a id="docs"></a>
## 📚 文档与仓库导航

<details>
<summary><b>点击展开：完整架构专题文档（01–08）与产品 / 运维手册索引</b></summary>

| 想了解的内容 | 文档入口 |
| :--- | :--- |
| 产品目标、核心交互、硬规则与验收用例 | [产品需求文档（PRD）](docs/PRD.md) |
| 系统架构总纲与技术选型边界 | [技术设计与架构](docs/技术设计与架构.md) · [系统总体架构图](docs/technical/01-系统总体架构图.svg) |
| 宿主网站嵌入与前后端职责分层 | [01 · 总体架构与网站嵌入设计](docs/technical/01-总体架构与网站嵌入设计.md) |
| `MainAgent` 与 `QueryAgent` / `RAGAgent` 编排 | [02 · 多智能体编排设计](docs/technical/02-多智能体编排设计.md) |
| 实时语音与 Skydive 双工调度机制 | [03 · 实时语音与 Skydive 调度设计](docs/technical/03-实时语音与Skydive调度设计.md) |
| 统一 Harness 护栏与防幻觉边界 | [04 · Harness 与安全护栏设计](docs/technical/04-Harness与安全护栏设计.md) |
| 确定性查询引擎与混合检索 RAG | [05 · 商品查询引擎与知识库 RAG 设计](docs/technical/05-商品查询引擎与知识库RAG设计.md) |
| AG-UI / 语音接口契约与演进路线 | [06 · 接口契约与演进路线](docs/technical/06-接口契约与演进路线.md) · [产品任务](docs/TASKS.md) |
| 前端模块化架构、Design Tokens 与 UI 规范 | [07 · 前端架构与 UI 交互设计](docs/technical/07-前端架构与UI交互设计.md) |
| 生产部署拓扑、反代、CI/CD 与分级回退 | [08 · 部署运维与 CI/CD 设计](docs/technical/08-部署运维与CICD设计.md) · [上线与维护](docs/上线与维护.md) |
| 旧版文档、Demo 1.1–1.4.1 与 E01–E17 归档 | [历史文档与实验归档](docs/archive/README.md) |
| 个人工程学习主线与仓库协作约定 | [九条学习主线](learn/README.md) · [建站实操](docs/建站实操.md) · [协作约定](AGENTS.md) · [变更记录](CHANGELOG.md) |

</details>

<details>
<summary><b>点击展开：仓库目录结构树（<code>keymindsite/</code>）</b></summary>

```text
keymindsite/
├── .github/workflows/ci.yml               GitHub Actions 离线 CI 门禁与手动真模型冒烟
├── README.md                              项目入口（STAR 结构化展示）
├── AGENTS.md                              协作约定
├── CHANGELOG.md                           变更记录
├── backend/                               v2.0 Python + FastAPI + AgentScope 后端（DDD 分层）
│   ├── presentation/                      AG-UI SSE、实时语音 WS、目录与媒体 HTTP 接口
│   ├── application/                       Orchestrator、MainAgent / QueryAgent / RAGAgent、查询用例
│   ├── domain/                            商品目录、官方核价、整包预算与硬条件领域模型
│   ├── infrastructure/                    Harness 中间件、只读快照、混合 RAG、Zipformer / 百炼 ASR
│   ├── composition.py                     服务装配入口（托管 frontend/dist）
│   ├── release.py                         Phase 4 首发门禁检查、构建、切换、撤销与回退工具
│   ├── seed.py                            本机联调快照构建器（生成 .local/sample.db）
│   ├── smoke_live.py / smoke_cloud.py     显式真模型与百炼云端冒烟脚本
│   └── test_*.py                          后端单测、发布门禁测试与双宽度浏览器回归
├── frontend/                              v2.0 React 19 + TypeScript + Tailwind CSS v4 工作台
│   ├── src/                               styles / services / app / features / components 分层
│   └── voice.test.mjs                     语音预览与状态机离线测试
├── docs/                                  核心文档体系与视觉资产
│   ├── assets/                            README 对比图、语音流图与实机界面截图
│   ├── technical/                         8 篇高内聚架构与运维专题 + SVG 总体架构图
│   ├── archive/                           旧版文档、历史实验（E01–E17）与评审草稿归档
│   └── PRD.md / TASKS.md / 上线与维护.md / 建站实操.md
├── demo/                                  历史过渡试用原型与离线实验测试
├── public/                                v0.1 静态教学站发布目录
├── tools/                                 本地 SQLite 试验工具
├── tests/                                 Node 离线自动化测试
├── learn/                                 个人工程学习主线
└── netlify.toml                           v0.1 静态教学站发布配置
```

</details>

# KeyMind · 机械键盘与配件嵌入式智能导购

[产品需求（PRD）](docs/PRD.md)　·　[技术设计与架构](docs/技术设计与架构.md)　·　[系统总体架构图](docs/technical/01-系统总体架构图.svg)　·　[产品任务](docs/TASKS.md)　·　[上线与维护](docs/上线与维护.md)　·　[学习看板](learn/README.md)　·　[变更记录](CHANGELOG.md)

> **当前状态说明**：
> - **v2.0 架构与工程基线**（React 19 + Tailwind CSS v4 + FastAPI + AgentScope 2.x + AG-UI + 实时语音/Skydive + Phase 4 离线发布门禁 + GitHub Actions CI）已在本地通过离线回归与模拟资料 DeepSeek 冒烟；**真实首发商品快照、正式知识库替换、真人语音择优与公网发布尚未完成**。本机联调与回退见 [上线与维护](docs/上线与维护.md)，CI/CD 与生产部署规范见 [08 · 部署运维与 CI/CD 设计](docs/technical/08-部署运维与CICD设计.md)。
> - **v0.1 纯静态教学站**保留在 `public/` 供入门跟练与基线回归；**历史过渡 Demo（1.1–1.4.1）** 与旧文档、实验证据完整归档于 [docs/archive/](docs/archive/README.md)。

## 你想解决什么问题？

| 想做的事 | 从这里进入 |
| :--- | :--- |
| 了解产品目标、核心交互与硬规则 | [产品需求文档（PRD）](docs/PRD.md) |
| 看懂嵌入式智能体与实时语音架构 | [技术设计与架构](docs/技术设计与架构.md) · [系统总体架构图](docs/technical/01-系统总体架构图.svg) |
| 了解宿主网站嵌入与前后端职责分层 | [01 · 总体架构与网站嵌入设计](docs/technical/01-总体架构与网站嵌入设计.md) |
| 了解主智能体如何调用 QueryAgent / RAGAgent | [02 · 多智能体编排设计](docs/technical/02-多智能体编排设计.md) |
| 了解实时语音与 Skydive 双工调度 | [03 · 实时语音与 Skydive 调度设计](docs/technical/03-实时语音与Skydive调度设计.md) |
| 了解统一 Harness 护栏与防幻觉边界 | [04 · Harness 与安全护栏设计](docs/technical/04-Harness与安全护栏设计.md) |
| 了解确定性核价筛选与知识库 RAG | [05 · 商品查询引擎与知识库 RAG 设计](docs/technical/05-商品查询引擎与知识库RAG设计.md) |
| 查看前后端接口契约与分阶段落地计划 | [06 · 接口契约与演进路线](docs/technical/06-接口契约与演进路线.md) · [产品任务](docs/TASKS.md) |
| 查看前端模块化架构、Design Tokens 与 UI 规范 | [07 · 前端架构与 UI 交互设计](docs/technical/07-前端架构与UI交互设计.md) |
| 查看 v2 生产部署拓扑、反代要点、CI/CD 与回退 | [08 · 部署运维与 CI/CD 设计](docs/technical/08-部署运维与CICD设计.md) · [上线与维护](docs/上线与维护.md) |
| 查阅旧版 PRD、Demo 1.1–1.4.1 实验与草稿 | [历史文档与实验归档](docs/archive/README.md) |
| 继续个人工程学习主线与协作规范 | [九条学习主线](learn/README.md) · [建站实操](docs/建站实操.md) · [协作约定](AGENTS.md) |

## 快速开始

### v2.0 本机工作台（推荐）

在仓库根目录使用 Python 3.12、Node 24 与 pnpm 11（完整配置与环境变量见 [上线与维护](docs/上线与维护.md#1-本机联调与运行配置v20)）：

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install --no-cache-dir -r backend/requirements.txt
.venv/Scripts/python -m backend.seed
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend run build
.venv/Scripts/python -m uvicorn backend.composition:app --host 127.0.0.1 --port 8788 --no-access-log
```

### v0.1 静态教学基线

直接打开 [public/index.html](public/index.html) 即可离线体验 1000 款模拟键盘筛选与双款对比。在仓库根目录运行离线基线检查：

```powershell
node --test tests/search.test.js
node --test tests/price-pilot.test.js
node learn/progress.js
```

## 目录树

```text
keymindsite/
├── .github/workflows/ci.yml               GitHub Actions 离线 CI 门禁与手动真模型冒烟
├── README.md                              项目入口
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
├── docs/                                  核心文档体系
│   ├── PRD.md                             精简版产品需求文档
│   ├── 技术设计与架构.md                   系统架构总纲（对标 Globex 栈）
│   ├── TASKS.md                           产品任务清单
│   ├── 上线与维护.md                       v2 运维、迭代发布与回退 Runbook
│   ├── 建站实操.md                         建站练习手册
│   ├── technical/                         8 篇高内聚架构与运维专题 + SVG 总体架构图
│   │   ├── 01-系统总体架构图.svg
│   │   ├── 01-总体架构与网站嵌入设计.md
│   │   ├── 02-多智能体编排设计.md
│   │   ├── 03-实时语音与Skydive调度设计.md
│   │   ├── 04-Harness与安全护栏设计.md
│   │   ├── 05-商品查询引擎与知识库RAG设计.md
│   │   ├── 06-接口契约与演进路线.md
│   │   ├── 07-前端架构与UI交互设计.md
│   │   └── 08-部署运维与CICD设计.md
│   └── archive/                           旧版文档、历史实验（E01–E17）与评审草稿归档
├── demo/                                  历史过渡试用原型与离线实验测试
├── public/                                v0.1 静态教学站发布目录
├── tools/                                 本地 SQLite 试验工具
├── tests/                                 Node 离线自动化测试
├── learn/                                 个人工程学习主线
└── netlify.toml                           v0.1 静态教学站发布配置
```

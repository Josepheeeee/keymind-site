# KeyMind · 机械键盘与配件实验室

[未完成实验清单](docs/experiments/17-未完成实验清单.md) · 已测失败、待补证据、真人验收与回退办法

**1.4.1「听懂再选」桌面实验候选**　[语音实验总表](docs/experiments/03-语音实验总表与开源调度复核.md) · [逐环节时间](docs/technical/22-长句预览与疑词确认.md) · [复测与回退](demo/NEXT.md)。仅用托管 DeepSeek。换说法、数字与插话仍有失败，未作最终选型或公开发布。

[学习看板](learn/README.md)　·　[产品任务](docs/TASKS.md)　·　[建站实操](docs/建站实操.md)　·　[变更记录](CHANGELOG.md)

**桌面试用版 1.4 · 听懂再选**　[启动 DeepSeek 导购](demo/README.md#deepseek-云端导购) · [版本与回退](demo/NEXT.md) · [实验与限制](demo/deepseek-check.md)。在商品页直接查术语、改条件、选款和对比。已提交录音默认在本浏览器保留 7 天，可回听、关闭或删除。见[主流程验证](docs/technical/20-主界面导购与录音诊断.md)。单独打开静态 HTML 不会启动 DeepSeek。公开站点未更新。

## 你想解决什么问题？

| 想做的事 | 从这里进入 |
|---|---|
| 继续上次的练习 | [九条学习主线](learn/README.md) 显示各自的进度、在做的任务和下一项 |
| 确定网站应该做什么 | [产品需求](docs/PRD.md) 和 [产品任务](docs/TASKS.md) |
| 验证用户能否选到合适的商品 | [试用任务与记录表](docs/PRD.md#12-怎么验证用户真的选对了) · [首发前还要决定什么](docs/PRD.md#42-首发范围与剩余问题) |
| 试用总览和对比 | 本地打开[总览](docs/双款对比草稿.html)，点“让 AI 帮我选”，或[直达已有两款的示例](docs/双款对比草稿.html#D-0)。固定脚本演示，不会联网。 |
| 单独检验多轮对话 | [竞品分析](docs/对话选购竞品分析.md) 与[多轮交互原型](docs/对话选购原型.html)，用于测试引导、改预算、优先级排序和撤销。 |
| 查看自己的商品库 | [本地操作说明](docs/上线与维护.md)，导入后运行 `node tools/catalog.js show P01` 查看罗技 K98M |
| 核对数据来源与价格 | [首批 5 条报价验证](docs/商品报价小批量验证.md)，长期采集方案暂定 |
| 弄清某个功能怎么实现 | [架构与数据流](docs/技术设计与架构.md) 把需求对应到代码和测试 |
| 查找或撰写技术方案 | [技术文档目录](docs/技术设计与架构.md#技术文档目录) 区分已有与规划文档，[选型与复用依据](docs/技术设计与架构.md#选型与复用依据) 记录版本、用途和验证方法 |
| 判断 Globex 的代码能否复用 | [00 · 现有技术资产盘点与复用方案](docs/technical/00-现有技术资产盘点与复用方案.md) 区分框架接口、公共包、可独立使用的函数与 KeyMind 自研规则 |
| 理解价格条、语音和助手怎样共用查询 | [01 · 系统总体架构设计](docs/technical/01-系统总体架构设计.md) · [打开总体架构图](docs/technical/01-系统总体架构图.svg) |
| 体验边说边筛、核对开源项目能否复用 | 下载后打开[离线演示](docs/边说边筛演示.html) · [新版 PRD 语音场景](docs/PRD.md#346-边说边筛与手动接管) · [02 · 技术选型与决策](docs/technical/02-技术选型与决策.md) |
| 自己搭建、修改和发布网站 | [建站实操](docs/建站实操.md) 与 [上线维护](docs/上线与维护.md) |
| 和 AI 一起开发 | [协作约定](AGENTS.md) 与 [版本记录](CHANGELOG.md) |

## 用一个问题开始

在本机双击 [public/index.html](public/index.html)，把预算从 500 元改为 499 元。哪款键盘消失了？为什么？

- 想知道页面怎么变，做 [WEB-01](learn/WEB.md)，在浏览器里追踪表单与结果。
- 想自己写出筛选逻辑，做 [PY-02](learn/PY.md)，用 Python 验证 500 元的边界。
- 想知道以后改代码会不会出错，做 [EVAL-02](learn/EVAL.md)，让测试捕捉一次故意引入的错误。

在仓库根目录执行以下命令。使用 Node.js 22 或 24 即可，无需安装第三方包。

```powershell
node --test tests/search.test.js
node --test tests/price-pilot.test.js
node learn/progress.js
```

## 目录树

```text
keymind-site/
├── README.md              项目入口
├── AGENTS.md              开发协作约定
├── CHANGELOG.md           版本记录
├── docs/                  网站要做什么、如何实现
│   ├── PRD.md
│   ├── TASKS.md
│   ├── 技术设计与架构.md
│   ├── technical/
│   │   ├── 00-现有技术资产盘点与复用方案.md
│   │   ├── 01-系统总体架构设计.md
│   │   ├── 01-系统总体架构图.svg
│   │   └── 02-技术选型与决策.md
│   ├── 边说边筛演示.html       离线模拟语音，不使用麦克风
│   ├── 商品报价小批量验证.md
│   ├── 对话选购竞品分析.md
│   ├── 双款对比草稿.html       总览、右侧详情、对话内对比与手选对比的共用入口
│   ├── drafts/                共用交互逻辑、样式、演示数据及插画
│   ├── 对话选购原型.html       专项测试多轮追问、优先级与撤销
│   ├── 键音播放器.js       按需加载指定视频分集
│   ├── 建站实操.md
│   └── 上线与维护.md
├── learn/                 我能独立完成什么
│   ├── README.md          各主线进度与下一项
│   ├── PRODUCT.md         产品与需求
│   ├── PY.md              Python 与编程基础
│   ├── WEB.md             网站与接口
│   ├── DATA.md            数据库与商品数据
│   ├── AGENT.md           大模型与工具调用
│   ├── RAG.md             检索与推荐
│   ├── HARNESS.md         多轮记忆与运行保护
│   ├── EVAL.md            测试与评测
│   ├── OPS.md             Git、部署与维护
│   └── progress.js        读取任务并刷新看板
├── public/                唯一对外发布的目录
│   ├── index.html         表单与页面
│   ├── style.css          样式
│   ├── catalog.js         商品
│   ├── search.js          检索
│   └── app.js             交互
├── tools/                 本地试验工具，不随网站发布
│   ├── catalog.js         SQLite 导入、查询与导出
│   └── catalog-view.html  离线浏览模板
├── tests/
│   ├── fixtures/
│   │   ├── catalog-details.json  参数与反馈证据
│   │   └── price-pilot.json    5 条报价核对记录
│   ├── catalog.test.js         资料库回归测试
│   ├── price-pilot.test.js     报价离线验证
│   ├── search.test.js     筛选规则测试
│   └── progress.test.js   学习看板测试
├── netlify.toml           静态站发布配置
└── .gitignore
```

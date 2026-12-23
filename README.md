# KeyMind · 机械键盘选购实验室

[学习看板](learn/README.md)　·　[产品任务](docs/TASKS.md)　·　[建站实操](docs/建站实操.md)　·　[变更记录](CHANGELOG.md)

用六款模拟键盘练习产品设计、编程和 AI 选购。当前可运行的是 v0.1 静态网站，后端、知识库和 Agent 属于后续练习。

## 你想解决什么问题？

| 想做的事 | 从这里进入 |
|---|---|
| 继续上次的练习 | [九条学习主线](learn/README.md) 显示各自的进度、在做的任务和下一项 |
| 确定网站应该做什么 | [产品需求](docs/PRD.md) 和 [产品任务](docs/TASKS.md) |
| 弄清某个功能怎么实现 | [架构与数据流](docs/技术设计与架构.md) 把需求对应到代码和测试 |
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
├── tests/
│   ├── search.test.js     筛选规则测试
│   └── progress.test.js   学习看板测试
├── netlify.toml           静态站发布配置
└── .gitignore
```

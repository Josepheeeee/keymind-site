# E19 · 边说边筛的语义补丁与原文高亮

本机实验，未接入站点。围绕 [V04 改口](../../PRD.md) 对照三条路径。先看 [Skydive 固定源码与迁移依据](SKYDIVE_ANALYSIS.md)，再用相同转写检查快慢结果、证据和用量。

| 组别 | 可以立即显示什么 | 何时发起模型请求 |
| --- | --- | --- |
| A · `rule` | [显式词表和预算规则](rules.py)命中的条件 | 从不。鼠标没有启用基线 |
| B · `hybrid` | 同 A。即使有语义请求，也先发规则结果 | 有未消费内容、否定、歧义或整类未启用规则时，语义结果补充或纠正 |
| C · `pure_llm` | 等待语义结果 | 每份符合调度条件的快照，线上路径不调用规则提取器 |

## 本机复现

在仓库根目录使用项目 Python 3.12 和已有的 `httpx`。默认离线，无需模型、音频、密钥或原始日志。

```powershell
$env:PYTHONUTF8='1'
.venv/Scripts/python -m unittest discover -s docs/experiments/E19 -v
.venv/Scripts/python -m docs.experiments.E19.evaluate
.venv/Scripts/python -m docs.experiments.E19.evaluate --groups hybrid,pure_llm --cases REAL-01,KB-19,MS-01
```

每次在已忽略的 `.local/experiments/E19/runs/<时间戳>/` 输出 `report.md` 和 `report.json`。用 `--out-dir` 可指定独立目录，同名报告会覆盖。JSON 中 `groups.<组名>.cases[].events` 按发布顺序保存文本快照、修订、阶段、结果和相对时间，`telemetry` 记录整例调用，`spanAudit` 记录校验前后的差异。

[43 条标注](benchmark.json)含键盘 27 条、轴体 5 条、键帽 4 条和鼠标 7 条。REAL-01 保留 41 帧原文、分段、修订、定稿标记与相对首帧的事件时间，精确到 0.001 ms。末帧在 28701.238 ms。保留“975配列”“写金英”“うん。”等原始识别，不含绝对时间、录音、会话标识或设备信息。

**离线只检验实现与标注能否对上。** B/C 的 `MockClient` 共用 Schema 词例、单位和通用扫描器模拟模型，不读取题号或答案。按原始帧间隔推进虚拟时钟，规则按 0 ms、每次模拟推理按 120 ms，输入输出分别按紧凑 JSON 的 UTF-8 字节数除以 3 向上取整。不能据此估算线上胜率、账单或真实首屏时延。

本轮整例 A/B/C 分别通过 16、43、43 条。REAL-01 三组均得到 75%、线性轴、预算上限 50000 分、静音和必须无线。A/B 在第 10 帧首次识别到配列，距首帧 6005.554 ms。C 在第 5、6 帧用完首段试探额度，第 21 帧定稿后才得到首份有效条件，距首帧 14752.936 ms。该例 B/C 各调用 6/10 次。单独看这条长输入，避免少数长停顿被大量单帧用例掩盖。

## 杭州 ECS 真实对照

在**包含本实验的独立仓库副本**根目录执行，使用 Linux 虚拟环境。常规部署包不含实验目录。先由环境注入 `DEEPSEEK_API_KEY`、`DASHSCOPE_API_KEY`，脚本不读 `.env`。若使用项目已有的 DeepSeek 环境变量，改用 `--api-key-env KEYMIND_API_KEY`。该参数只传变量名。每次 `--live` 会按真实帧间隔把选定的脱敏转写、活动 Schema、基线和锁交给供应商，可能计费。可先在命令末尾追加 `--cases KB-08,KB-20,MS-01` 冒烟。

```bash
.venv/bin/python -m docs.experiments.E19.evaluate --live --provider deepseek --model deepseek-flash --api-key-env DEEPSEEK_API_KEY --groups rule,hybrid,pure_llm
.venv/bin/python -m docs.experiments.E19.evaluate --live --provider dashscope --base-url https://dashscope.aliyuncs.com/compatible-mode/v1 --model qwen-flash --api-key-env DASHSCOPE_API_KEY --groups rule,hybrid,pure_llm
```

[客户端](parsers.py)使用异步 Chat Completions、JSON 对象输出和 `temperature=0`。DeepSeek 按[非思考模式](https://api-docs.deepseek.com/guides/thinking_mode/)发送 `thinking.type=disabled`。百炼按[思考开关](https://help.aliyun.com/en/model-studio/deep-thinking)和[结构化输出说明](https://help.aliyun.com/zh/model-studio/json-mode)发送 `enable_thinking=false`，可换用账号已开通的 `qwen-turbo` 或 `qwen-plus`。其他兼容服务用 `--provider custom --base-url <根地址> --model <模型名> --api-key-env <变量名>`，客户端追加 `/chat/completions`。缺密钥退出 2，当前请求或结构失败会记入报告并退出 1，不以模拟结果补齐。

### 2026-12-26 杭州 ECS 实测结果（DeepSeek Flash vs 百炼 Qwen Flash）

在杭州 ECS 上使用同一套 43 条用例（含真实 41 帧 `REAL-01` 与零代码鼠标 7 题）分别对 `deepseek-flash` 与 `qwen-flash` 跑完三组真实 `--live` 对照（完整报告保存在本机忽略目录 `.local/experiments/E19/ecs-runs/`）：

| 实测指标 | A · `rule` | DeepSeek `hybrid` | DeepSeek `pure_llm` | Qwen-Flash `hybrid` | Qwen-Flash `pure_llm` |
| --- | ---: | ---: | ---: | ---: | ---: |
| 整例通过 | 37.2% (16/43) | 69.8% (30/43) | **83.7% (36/43)** | 39.5% (17/43) | 30.2% (13/43) |
| 显式字段微 F1 | 67.1% | 93.8% | **96.5%** | 76.4% | 61.2% |
| 否定 | 58.3% (7/12) | 66.7% (8/12) | **91.7% (11/12)** | 16.7% (2/12) | 8.3% (1/12) |
| 改口与修订 | 83.3% (5/6) | 66.7% (4/6) | **83.3% (5/6)** | 50.0% (3/6) | 16.7% (1/6) |
| 模糊映射命中 | 0.0% (0/11) | 54.5% (6/11) | **90.9% (10/11)** | 54.5% (6/11) | 63.6% (7/11) |
| 零代码鼠标 | 0.0% (0/7) | **100.0% (7/7)** | 85.7% (6/7) | 0.0% (0/7) | 14.3% (1/7) |
| 已发高亮原文对齐 | 100.0% (107/107) | 100.0% (194/194) | **100.0% (129/129)** | 100.0% (190/190) | 100.0% (99/99) |
| 校验前原文对齐 / 重定位修复 | 100% / 0 | 88.1% / 22 | 62.8% / 48 | 66.0% / 58 | 16.8% / 86 |
| 首次有效 P50 / P95 (ms) | `0.2 / 1.2` | **`0.6`** / 27535* | `1967 / 4553` | **`0.6 / 1541`** | `1212 / 3053` |
| 定稿至结果 P50 / P95 (ms) | `0.2 / 0.6` | `2980 / 30230`* | **`1959 / 2886`** | **`898 / 1542`** | `1183 / 3053` |
| 模型调用 / 取消 / 错误 | 0 / 0 / 0 | 41 / 4 / 8（`ReadTimeout`） | 53 / 8 / **0** | 43 / 4 / 6（JSON 结构错） | 54 / 7 / 6（JSON 结构错） |
| 真实总 Token | 0 | **25,685** | 40,030 | 35,599 | 44,731 |
| `REAL-01` 整例 / 首次有效 / 定稿耗时 | 通过 / 6007 ms / 0.5 ms | **通过 / 6008 ms / 0.5 ms** | 通过 / 16244 ms / 2886 ms | 通过 / 6007 ms / 0.4 ms | 未通过 / 3014 ms / 1325 ms |

> \*注：DeepSeek `hybrid` 本次 13 条未通过中有 **8 条源于上游单次 30s `ReadTimeout`**（拉高了 P95）；DeepSeek `pure_llm` 7 条未通过中有 **4 条实际条件值完全正确**（`KB-08 / KB-12 / SW-04 / MS-01` 仅差 `inferred/explicit` 来源标注），按实际筛选条件值正确率达 **40/43（93.0%）**，含零代码鼠标 **7/7 条件全对**。

**关键实证发现（指导后续接入选型）**：

1. **架构方向：`hybrid`（通用显式快路径 + Skydive 合并槽位语义补全）+ 改进试探/超时控制最优**：
   - 在 `REAL-01` 真实长语音中，`hybrid` 第 6 秒就亮出首条有效条件、最终定稿只要 `0.5 ms`、且总 Token 比 `pure_llm` 省 **36%**；`pure_llm` 首段试探额度过早被早期误识耗尽，拖到第 16.2 秒才出首个有效条件。
   - 同时 `pure_llm` 证明了 DeepSeek Flash 在几十维 Schema 和零代码新品类（鼠标）上的真实语义理解能力极强（实际条件正确率 **93.0%**），且通过后端“唯一原词重定位”机制把模型原始 `62.8%` 的中文字符下标精准修复到了 **100.0%（129/129）**。
2. **模型选型与重要工程教训**：
   - **优先 DeepSeek Flash（配更短单次超时如 6–8s + 规则兜底防阻塞）**；
   - **`qwen-flash` 虽快 2 倍（P50 `898 ms`），但当前直接要求输出「分（×100）」导致全线预算差 100 倍（输出 `500` 而非 `50000`），且否定与复杂 JSON 结构错误多**——这直接印证了另一条关键工程原则：**LLM 协议层金额应统一输出「元」，由后端确定性 `× 100` 转整数分**（改完单位后可再补测 `qwen-plus` / `qwen-turbo` / `qwen-flash`）。

## 扩展与接入

- 只在 [SCHEMA_REGISTRY](schema.py) 增加一个 `CategorySchema` 或一个 `FieldSpec`。字段声明类型、中文含义、枚举、单位倍率、显式词例 `aliases`、推断假设 `hints` 和可选排除字段 `exclude`。提示仅渲染当前品类。默认不开启 A 组，开启后也只消费 `baseline=True` 的字段。测试临时声明 101 字段的第五类桌垫，无需改变解析器、调度器或高亮协议。
- [调度器](scheduler.py)按全轮递增的 `revision` 接收累计帧，同段覆盖、各定稿用中文逗号连接。跳过语气词和未完成数字，草稿尾沿防抖 180 ms，每段最多两次。忙时仅存最新一份。有效定稿抢占并重算全文，手改推进 `criteriaRevision`。自动预览不占用手改版本。
- 三组均返回 `SemanticResult(criteria, highlights, ambiguities, tokens, latencyMs)`。`criteria` 是相对基线的补丁，模型 JSON 和报告用 `criteriaPatch` 表示，报告的 `criteria` 是生效全集。金额以分记，原话“低于 500”与“500 以内”都记录阈值 50000，不模拟严格开区间。不要无线为 `wired_only`，取消无线为 `null`，不要静音轴为 `false`，不要点击轴写入 `excludeSwitchTypes`。
- 每个补丁字段含清除都须有证据。例如“比较响”可同时指向 `quiet=false` 和 `switchType=clicky`，前者证据为 `{"field":"quiet","spanText":"比较响","start":0,"end":3,"source":"inferred"}`。按原文 Unicode 码点左闭右开取值。仅当原词唯一时修复错误偏移，歧义坐标或无证据字段被丢弃。未来前端按快照及来源展示，用 `Array.from(text)` 处理码点。点击 × 对应 `manual({字段名: None})`，删除并锁定，禁止语音补回。人群配色、音色与延迟等映射只作为可撤回假设。

## 如何读分

1. 整例核对生效全集、补丁、来源、证据和错误。标注 `expected` 为全集，扣除锁和未改基线后补入 `clears` 指定的显式清除，重复确认基线时可用 `expectedPatch` 补充。显式 F1 按字段名和值微平均，错误值同时造成误报和漏报。显式完全匹配仅统计有显式目标的用例。否定、修订和鼠标按子集整例通过率计算。
2. 模糊命中要求该例全部预期推断值正确，来源独立核对。推断标记分母为预期与实际推断字段并集，分子要求值和 `inferred` 都正确。另报所有发布事件的精确切片命中率、校验前命中率、重定位和拒绝数。填充例只要发起模型、命中规则或产生高亮就算误触发。
3. 首次有效从首帧到首个非空未锁补丁，可能仍需后续纠正。定稿至结果从最后一次有效定稿到完整处理结束，B 等待必要的语义复核。无结果不填零，分位数用最近秩并列出样本数。模型次数按发起计，取消另列，线上 token 只汇总已收到的 usage，取消仍可能计费。

下一步对两种模型轮换组序，复核 REAL-01 的首段额度、KB-19～22 的迟到写入与手改、MS 系列的误推断和 token 增量。另取未写入词表的真人说法做盲测。接入前需对照[真实商品契约](../../../backend/domain/catalog.py)核验字段支持、未知值和单位，另测改口到正确候选绘制的 P95。回退仅需撤出 E19 目录和两处文档链接，站点无运行时依赖。

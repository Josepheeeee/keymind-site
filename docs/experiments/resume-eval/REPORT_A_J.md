# KeyMind 公开版本与发布验证审计

**实验 A 与 J　·　2026-12-28　·　Windows 隔离副本　·　未发布**

| 决策 | 本轮证据 |
|---|---|
| 投递时给出版本 | 44 条主张中，18 条在主线有完整实现或所述历史报告。其余 26 条包含个人陈述、跨分支功能、待证指标或不采用项。语义、V3 和采集功能须附各自分支。 |
| 主线回归 | Node 36/36、后端发现 51/51。指定组合 11 项通过，另有 1 个模块导入错误。同提交 GitHub CI 成功。本机常规 Chrome 两轮均在手机试听处失败，单独加观测后通过。 |
| 价格与回退 | 模拟目录与造例的 39,720 项断言通过。指定故障 4/4 阻断。回退并回读 10/10，按清单向上整秩 P50 为 547.91 ms，P95 为 1272.80 ms。 |
| 音频可信范围 | 153/1,129 个版本有 WAV 绑定，覆盖 13.55%。436 段文件均通过完整性检查，全部记录的 `version_verified=false`。原片错绑率未测。 |
| 发布决定 | 主线缺部署套件，带套件的语义和部署分支仍有临时回听入口，按清单停止打包。未推送、未发布、未改变现有服务。 |

[逐项证据](claim_map.json) · [本机套件](suites.json) · [CI 作业](ci_jobs.json) · [价格](price_audit.json) · [发布](release_audit.json) · [部署](deploy_audit.json) · [V3](v3_audit.json) · [文件校验单](SHA256SUMS.txt)

## 运行范围与版本指纹

- 首次远端快照为 2026-12-28T15:13:45.639111+08:00，仓库复核为 2026-12-28T15:32:48.671004+08:00。本机用东八区，Actions 和服务器保留 UTC。计时取框架输出或单调时钟。
- 隔离目录为 `C:\Users\33969\AppData\Local\Temp\keymind-swarm\wt-aj`，Python 为 `C:\Users\33969\AppData\Local\Temp\keymind-swarm\wt-aj\.venv\Scripts\python.exe`。主工作区 `C:\Users\33969\Documents\internship\keymindsite` 的跟踪文件只做 Git 只读检查。所有产物位于 `C:\Users\33969\Documents\internship\keymindsite\.local\resume-eval\20261228-swarm\lane1_AJ`。按唯一写入目录的硬约束，`price_audit.py` 也放在这里，从隔离克隆执行。
- 两处均为 `main`，HEAD 与公开 `af094ec6fa1cac1f74405e6f5eb79cb70a776055` 一致。隔离库前后干净。主工作区保留 11 份未提交文档，状态和差异统计在复核前后相同，未用未提交内容证明公开功能。主工作区的远端跟踪引用在首次与后续读取间有所增加。本次 Git 抓取仅写交付目录中的独立裸库，未对主工作区执行 fetch，引用变化来源未核定。
- `Windows-11-10.0.26300-SP0`，PowerShell 5.1.26100.10248，Python 3.12.10，Node v22.24.0，Chrome 159.0.8154.113，git version 2.55.0.windows.3，gh version 2.101.0。虚拟环境使用 AgentScope 2.0.13、FastAPI 0.168.4、httpx 0.29.0。其余包版本、分支、工作树和差异见 [run_metadata.json](run_metadata.json)。
- 测试设置 `PYTHONUTF8=1`、`NO_PROXY=127.0.0.1,localhost` 并禁止生成字节码。临时目录定向到交付目录。主套件使用本地识别配置，禁用云模型和语音留存。测试内的模型、识别 SDK 和临时回环服务按夹具运行。本次未调用付费模型。

| 输入文件或数据 | SHA-256，按实际文件字节 |
| --- | --- |
| 02_KeyMind主张证据账本.md | `d3ac83e6d08e10f6247407381880fa56940dc4ee3f37e0fc3eaf7c6afe25a540` |
| 03_待补指标实验清单.md | `3006d7abb359d5054a38b6e9941910d3b810b63d78242ff89301c6dbbd2f5f60` |
| ci.yml | `75f5219ca605e67fd732d0e9594e6cd2b3b274d3998971b7e7ed6af8bc3fb765` |
| README.md | `d4ee46e8f3e437e6fc68989bdb04b2488e5c713e9839524ec3930c4394549dc3` |
| public/catalog.js | `8e83d013d77a2de28f7e8165a11c4dc436c5946180702820eec88a5d3c3a70f7` |
| .local/sample.db | `a8dd60388115ca36d9273c5eede1aff1531f41b780a72eeedcbde4b8c3542b04` |
| backend/release.py | `f22eea8b3f22cae51cfa1ce6ae17b24015772b316664a710d65b64842a5c36a2` |
| aliyun / catalog_v3.db | `35dd6b9ae228ac086bb0de9d803862fa0697da50723242779de43fb0c778a774` |
| aliyun / media/manifest.json | `19623c8e637b778a9fccacf473d89af30f349c7f7deb02b8fa6c4deda71e89b0` |

本地文件摘要保留 Windows 换行。Git blob 对应的内容摘要和文件存在性见 [evidence_index.json](evidence_index.json)。服务器库与清单在远端计算摘要，未复制数据文件。

## 实验 A　公开版本与简历主张

### 分支和账本偏差

两次 `ls-remote` 输出一致，并与独立裸库的全部分支顶端一致。[原始输出](ls-remote.log) 的 `HEAD` 指向 `main`，另有拉取请求引用，不计入分支。以下代号用于缩短链接。

| 代号 | 公开分支或历史提交 | 完整 SHA |
| --- | --- | --- |
| S | codex/e19-semantic-skydive | [8e18ea01caf3f7639a8044f12d678f6c74833f09](https://github.com/Josepheeeee/keymind-site/tree/8e18ea01caf3f7639a8044f12d678f6c74833f09) |
| D | codex/ecs-deploy-kit | [2122194f280e0d02a9bd8086911f0aa6e7ac5931](https://github.com/Josepheeeee/keymind-site/tree/2122194f280e0d02a9bd8086911f0aa6e7ac5931) |
| — | codex/keymind-context-guide | `c9ecb541407dd4e2792f05a2d976719ac240cd9f` |
| — | codex/keymind-voice-design | `7ecd9e3a9861ddc40b07666df066ed0bab17ec5b` |
| — | codex/voice-hud-recording | `d23a1e7c865364bea57bb930a7fb955d134930b3` |
| M | main | [af094ec6fa1cac1f74405e6f5eb79cb70a776055](https://github.com/Josepheeeee/keymind-site/tree/af094ec6fa1cac1f74405e6f5eb79cb70a776055) |
| P | optimize_data_pipeline | [79f585e7a2feac4ec3a583890f0d04d794d9cba1](https://github.com/Josepheeeee/keymind-site/tree/79f585e7a2feac4ec3a583890f0d04d794d9cba1) |
| H | 账本中的旧语义顶端 | [ccec7ed72c683009ecf6fc2209246a68388427ca](https://github.com/Josepheeeee/keymind-site/tree/ccec7ed72c683009ecf6fc2209246a68388427ca) |
| L | 账本中的主站实现版本 | [646f9ef5fcb18d4350821cce1577c70ea5e3d835](https://github.com/Josepheeeee/keymind-site/tree/646f9ef5fcb18d4350821cce1577c70ea5e3d835) |

- `ccec7ed` 与 `646f9ef` 均可从公开语义分支 S 追溯。E19、E20 各自的报告 blob 在 H、L、S 三个提交相同。S 还含 E21。M 不含 E19、E20、V3 专项目录或部署包。
- 账本的本地采集提交 `4605772` 在抓取对象中无法解析，`gh api` 返回 HTTP 422，提示未找到提交。只以 P 中已核实的文件为采集证据，不能断言两版相同。三个历史短 SHA 的匿名 REST 请求均遇 403，随后用 CLI 复核。[提交 API 结果](commit_api.json) 与下文匿名网页核验分开统计。
- 主线、语义、采集历史中按 Git 作者名去重分别有 2、3、3 个字符串。别名和自动化身份都可能产生差异，无法据此计算开发人数。学历、实习窗口和独立开发归属仍以本人材料为准。

### 匿名链接与 README

匿名 GET 共 110 个去重地址，110 个返回 HTTP 200。含 6 个提交树、84 个文件页、14 个仓内图片地址、6 个共用外部徽章。文件和目录页另查仓库标题及 HTML 中的完整 SHA，图片另查类型。`Invoke-WebRequest -UseBasicParsing` 复核其中 41 个，包括两版 README 的全部图片和关键链接，均为 HTTP 200。另一个网页读取工具曾未能打开主线树，以上依据本机真实 GET。

M、S 各有 7 张仓内图，按提交下载 raw 内容并比对 Git 文件的 SHA-256，14/14 一致。两版之间只有 `voice-duplex-flow.svg` 内容不同。外部徽章只核访问与类型。HTTP 不传送行锚点，行号另按对应提交文件长度检查。

[主检查](http_checks.json) · [补充页](http_more.json) · [PowerShell 复核](iwr.json) · [计数](coverage.json)

| README 仓内图片 | M 原图 | S 原图 | 跨版比较 |
| --- | --- | --- | --- |
| docs/assets/interaction-comparison.svg | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/assets/interaction-comparison.svg) | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/assets/interaction-comparison.svg) | 相同 |
| docs/assets/pine-agent.png | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/assets/pine-agent.png) | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/assets/pine-agent.png) | 相同 |
| docs/assets/pine-compare.png | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/assets/pine-compare.png) | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/assets/pine-compare.png) | 相同 |
| docs/assets/pine-search.gif | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/assets/pine-search.gif) | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/assets/pine-search.gif) | 相同 |
| docs/assets/pine-typing.gif | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/assets/pine-typing.gif) | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/assets/pine-typing.gif) | 相同 |
| docs/assets/voice-duplex-flow.svg | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/assets/voice-duplex-flow.svg) | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/assets/voice-duplex-flow.svg) | 不同，均与本版匹配 |
| docs/technical/01-系统总体架构图.svg | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/technical/01-%E7%B3%BB%E7%BB%9F%E6%80%BB%E4%BD%93%E6%9E%B6%E6%9E%84%E5%9B%BE.svg) | [200](https://raw.githubusercontent.com/Josepheeeee/keymind-site/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/technical/01-%E7%B3%BB%E7%BB%9F%E6%80%BB%E4%BD%93%E6%9E%B6%E6%9E%84%E5%9B%BE.svg) | 相同 |

### 全量主张对照

账本解析到 44 个唯一 ID，已确认 35、待确认 6、不采用 3。未调整原状态。主线有证据的 18 条中，KM-04e、KM-04f 被账本限定用于面试与作品说明。扣除这两条后，有 16 条同时满足“已确认、非面试限定、主线有证据”，仍须保留各自的复现条件。

“是”指 M 含核心实现，或主张明确引用的历史报告。报告存在仅证明可查。混合主张有关键部分缺失、仅有反例或尚缺目标测量时写“否”。风险行按能否支持对外正向主张判断。个人材料不虚构 GitHub 链接。

43 条有公开的全部、部分或反向证据，115 处引用覆盖 60 个不同文件页。每条的 SHA、URL、同路径同 blob 的其他分支和同路径不同版本的分支见 [claim_map.json](claim_map.json)。下表“后端”“Node”“网页”对应 J 的本机测试。CI 只证明作业状态。

#### 个人范围、接口与多 Agent

| ID 与原状态 | 主张和核验边界 | M 完整包含 | 位置与固定提交链接 | 资料、密钥与复核方式 |
| --- | --- | --- | --- | --- |
| KM-00a<br>已确认 | 学历与实习窗口。学籍和实习安排不属仓库证据，无公开链接 | 否 | 个人材料<br>无仓库证据 | 本人材料，无需密钥<br>未核身份 |
| KM-00b<br>已确认 | 个人交付范围。主线可演示筛选、语音和对比，Git 无法独证个人独立完成 | 否 | 本人陈述＋M<br>[M·README](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/README.md) | 样例库，真服务需密钥<br>后端、网页 |
| KM-01a<br>已确认 | 正式轮次去重与断流续读。按会话、模式和轮次复用任务，正文冲突拒绝，SSE 按事件数续读 | 是 | M<br>[M·orchestrator.py L62](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/orchestrator.py#L62-L89)、[M·api.py L221](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/presentation/api.py#L221-L255)、[M·agui.ts L12](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/services/agui.ts#L12-L38) | 样例和替身即可，真导购需密钥<br>后端，未专项断网 |
| KM-01b<br>已确认 | 全双工语音网关。首帧核销票据，ready 后上传 PCM 并接收转写 | 是 | M<br>[M·speech.py L64](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/speech.py#L64-L139)、[M·test_phase3.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_phase3.py) | 替身免费，真识别需本地模型或云密钥<br>后端 socket、Phase3 |
| KM-01c<br>已确认 | 长连接反向代理。Nginx 的 Host、SSE 关闭缓冲与 WS 升级在部署分支 | 否 | D、S，M 有心跳<br>[D·keymind.conf L35](https://github.com/Josepheeeee/keymind-site/blob/2122194f280e0d02a9bd8086911f0aa6e7ac5931/deploy/nginx/keymind.conf#L35-L57)、[M·api.py L244](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/presentation/api.py#L244-L255)、[S·test_deploy.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/test_deploy.py) | 模板离线，验收需反代主机<br>S 部署，未测线上 |
| KM-02a<br>已确认 | 隔离派发与并行查询。查询和知识专家按任务新建，工具只读，混合派发有回环用例 | 是 | M<br>[M·agents.py L182](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/agents.py#L182-L239)、[M·agentscope_adapter.py L66](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/agentscope_adapter.py#L66-L89)、[M·test_agents.py L186](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_agents.py#L186-L202) | 样例和替身，真模型需密钥<br>后端 mixed |
| KM-02b<br>已确认 | 只读页面上下文。页面快照只传品类、条件、锁定、手选、可见编号和关注项 | 是 | M<br>[M·store.tsx L617](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/app/store.tsx#L617-L631)、[M·api.py L50](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/presentation/api.py#L50-L70)、[M·agents.py L228](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/agents.py#L228-L241) | 本地模拟库，真调用需密钥<br>后端、网页 |
| KM-03a<br>已确认 | 调用前校验。工具调用前校验角色、参数、修订、顺序与已核验编号 | 是 | M<br>[M·guard.py L133](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/guard.py#L133-L164)、[M·test_guards.py L35](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_guards.py#L35-L60) | 离线夹具，无密钥<br>后端 privileges |
| KM-03b<br>已确认 | 调用中预算、熔断与取消传播。工具预算、超时、会话熔断和取消传播，不能证明供应商停止计费 | 是 | M<br>[M·harness.py L24](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/harness.py#L24-L53)、[M·orchestrator.py L103](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/orchestrator.py#L103-L130)、[M·store.tsx L146](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/app/store.tsx#L146-L156) | 离线夹具，无密钥<br>后端 timeout_cancel |
| KM-03c<br>已确认 | 调用后校验与防循环。输出结构、无进展重复、可疑摘录和事实引用校验 | 是 | M<br>[M·guard.py L30](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/guard.py#L30-L87)、[M·harness.py L61](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/harness.py#L61-L112)、[M·test_agents.py L203](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_agents.py#L203-L208) | 离线夹具，无密钥<br>后端 forgery、schema_loop_l3 |

#### 语义、交互与检索

| ID 与原状态 | 主张和核验边界 | M 完整包含 | 位置与固定提交链接 | 资料、密钥与复核方式 |
| --- | --- | --- | --- | --- |
| KM-04a<br>已确认 | Skydive 风格实时调度。主线新帧直接中断，语义流忙时只留最新续说与改口抢占在 S | 否 | S，M 有基础防抖<br>[S·voice.ts L298](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/voice.ts#L298-L354)、[S·voice.test.mjs L586](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/voice.test.mjs#L586-L642)、[M·voice.ts L104](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/voice.ts#L104-L140) | 前端回放无密钥，真语义需密钥<br>M 语音回归，S 仅查源码及 CI |
| KM-04b<br>已确认 | 逐字段解析与证据定位。逐行 NDJSON、元转分、原词定位和码点高亮 | 否 | S<br>[S·semantic_preview.py L378](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/semantic_preview.py#L378-L427)、[S·semantic_schema.py L212](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/semantic_schema.py#L212-L228)、[S·voice.test.mjs L737](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/voice.test.mjs#L737-L753) | 离线协议夹具，真模型需密钥<br>S 协议用例，未重跑 |
| KM-04c<br>确认，限面试作品 | 万字段动态召回。E19 动态字段召回含合成干扰，仅指字段检索 | 否 | S、H<br>[S·schema_retriever.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/schema_retriever.py)、[S·E19 L103](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md#L103-L106) | 公开基准可离线，复现云组需密钥<br>历史报告，未重测 |
| KM-04d<br>已确认 | E19 v2 语义预览结果。E19 流式混合组须分开看请求成功、整例和条件匹配 | 否 | S、H<br>[S·E19 L80](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md#L80-L111)、[H·E19 L80](https://github.com/Josepheeeee/keymind-site/blob/ccec7ed72c683009ecf6fc2209246a68388427ca/docs/experiments/E19/REPORT.md#L80-L111) | 公开题集，真模型与相应环境需密钥<br>历史报告，未重测 |
| KM-04e<br>确认，限面试作品 | E18 语音识别选型。E18 同批录音的识别选型报告，不能推出多人泛化 | 是 | M<br>[M·E18 L25](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/experiments/E18/README.md#L25-L47) | 原 WAV、热词配置和云密钥<br>E18 离线，未回放 |
| KM-04f<br>确认，限面试作品 | E18 单段回放上屏。E18 单段改口回放有候选延迟记录，不能推出真人分位数 | 是 | M<br>[M·E18 L7](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/experiments/E18/README.md#L7-L18)、[M·voice.test.mjs L205](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/voice.test.mjs#L205-L226) | 本地 B02、Chrome 和云密钥<br>历史报告，Node 仅测事件 |
| KM-05a<br>已确认 | 双修订号与乱序处理。条件与位置分别推进修订，额外核对请求身份和转写序号 | 是 | M<br>[M·voice.ts L41](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/voice.ts#L41-L109)、[M·agui.ts L50](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/services/agui.ts#L50-L58)、[M·voice.test.mjs L118](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/voice.test.mjs#L118-L186) | 离线回放，无密钥<br>Node V04 |
| KM-05b<br>已确认 | 消费水位防重放。按分段记录已消费指令的末端，重算 commandOffset，旧区间不重放 | 否 | S<br>[S·voice.ts L197](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/voice.ts#L197-L266)、[S·store.tsx L333](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/app/store.tsx#L333-L347)、[S·api.py L468](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/presentation/api.py#L468-L480) | 离线回放，无密钥<br>S 前后端源码与 CI |
| KM-05c<br>已确认 | 分域状态、分字段保存与手动锁。分域 Reducer、按字段合并后保存任务，手改与撤销时锁字段 | 是 | M<br>[M·store.tsx L73](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/app/store.tsx#L73-L86)、[M·store.tsx L120](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/app/store.tsx#L120-L145)、[M·voice.ts L84](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/voice.ts#L84-L100) | 浏览器本地存储，无密钥<br>Node、网页 |
| KM-05d<br>已确认 | 二次确认与预算变化失效。换轴先提议再确认，手改预算中断请求并清提议 | 是 | M<br>[M·store.tsx L351](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/app/store.tsx#L351-L368)、[M·store.tsx L644](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/app/store.tsx#L644-L658)、[M·test_agents.py L288](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_agents.py#L288-L306) | 样例和替身，无密钥<br>后端、价格提案 |
| KM-06a<br>已确认 | 混合知识检索与完整型号门控。来源台账、词卡、完整型号门控与 BM25、别名、向量加权融合 | 是 | M<br>[M·knowledge.py L120](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/knowledge.py#L120-L161)、[M·knowledge](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/knowledge/README.md)、[M·test_retrieval.py L23](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_retrieval.py#L23-L55) | 词法及桩离线，真向量需密钥<br>后端检索、内存构建 |
| KM-06b<br>已确认 | 94 题真实向量检索回归。固定调优题集的真向量历史记录，不外推生成准确率 | 是 | M<br>[M·CHANGELOG.md L9](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/CHANGELOG.md#L9)、[M·knowledge L24](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/knowledge/README.md#L24)、[M·knowledge_eval.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/knowledge_eval.py) | 公开题集，真向量需云密钥<br>核题量及出处，未重测 |
| KM-06c<br>已确认 | 异步连接池与批量编码。异步客户端复用与并发分批编码，历史时延不能分解归因 | 是 | M<br>[M·retrieval.py L25](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/retrieval.py#L25-L48)、[M·retrieval.py L94](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/retrieval.py#L94-L107)、[M·test_retrieval.py L234](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_retrieval.py#L234-L264)、[M·CHANGELOG.md L9](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/CHANGELOG.md#L9) | 离线单测，真向量耗时需密钥与缓存条件<br>后端批次测试，未重测耗时 |
| KM-06d<br>已确认 | 录音中实时知识卡稳定性。录音中知识卡消重、关闭重问和位置稳定性见状态模块及 E21 | 否 | S<br>[S·knowledgeState.ts L18](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/features/voice/knowledgeState.ts#L18-L47)、[S·E21 L11](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E21/REPORT.md#L11)、[S·test_browser.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/test_browser.py) | 模拟卡和 Chrome，云检索另需密钥<br>S 历史报告及源码 |
| KM-06e<br>确认，限面试作品 | E20 分离检验硬过滤与排序。E20 标注硬条件和端到端分开评测，离线泛化未通过 | 否 | S、H＋本地库<br>[S·E20 L5](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E20/REPORT.md#L5-L29)、[S·E20 L168](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E20/REPORT.md#L168-L179)、[H·E20 L5](https://github.com/Josepheeeee/keymind-site/blob/ccec7ed72c683009ecf6fc2209246a68388427ca/docs/experiments/E20/REPORT.md#L5-L7) | 冻结 V3 库，离线替身无密钥，真服务需密钥<br>核对报告和库摘要 |

#### 价格、采集、媒体与交付

| ID 与原状态 | 主张和核验边界 | M 完整包含 | 位置与固定提交链接 | 资料、密钥与复核方式 |
| --- | --- | --- | --- | --- |
| KM-07a<br>已确认 | 整数分计价与整包取整。整数分、官网优先、整包向上取整、预算端点与价差 | 是 | M<br>[M·catalog.py L86](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/domain/catalog.py#L86-L115)、[M·test_catalog.py L97](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_catalog.py#L97-L152)、[M·catalog.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/catalog.py) | 样例库、内存报价，无密钥<br>价格独验、后端 |
| KM-07b<br>已确认 | 不可变快照与原子回退。维护锁内原子切换指针，摘要和只读快照校验后恢复 | 是 | M<br>[M·release.py L305](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/release.py#L305-L341)、[M·store.py L45](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/store.py#L45-L105)、[M·test_release.py L176](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_release.py#L176-L264) | 临时夹具无密钥，正式需冻结证据<br>回退实测、后端 |
| KM-07c<br>已确认 | 读写目录与进程权限隔离。主线有只读目录与反馈分库，systemd 写路径限制另在部署分支 | 否 | M 存储＋D、S 权限<br>[M·store.py L99](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/store.py#L99-L128)、[D·keymind.service L27](https://github.com/Josepheeeee/keymind-site/blob/2122194f280e0d02a9bd8086911f0aa6e7ac5931/deploy/systemd/keymind.service#L27-L35)、[S·test_deploy.py L114](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/test_deploy.py#L114-L147) | 离线模板无密钥，生效需主机<br>S 部署，未测真实权限 |
| KM-08a<br>已确认 | 离线视频处理管线。FFmpeg、VAD、可选 FunASR 与按需 OCR 的实现可查 | 否 | P，M 为旧管线<br>[P·asr.py L139](https://github.com/Josepheeeee/keymind-site/blob/79f585e7a2feac4ec3a583890f0d04d794d9cba1/pipelines/video_intake/asr.py#L139-L195)、[P·asr.py L258](https://github.com/Josepheeeee/keymind-site/blob/79f585e7a2feac4ec3a583890f0d04d794d9cba1/pipelines/video_intake/asr.py#L258-L316)、[P·ocr.py L165](https://github.com/Josepheeeee/keymind-site/blob/79f585e7a2feac4ec3a583890f0d04d794d9cba1/pipelines/video_intake/ocr.py#L165-L180) | 本地媒体、模型与工具，无强制云密钥<br>P 源码，M 旧版另测 |
| KM-08b<br>已确认 | V3 实验台账与录音覆盖。V3 型号、版本和 WAV 绑定可复算，版本归属未终验 | 否 | S 入口＋服务器<br>[S·E20 L11](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E20/REPORT.md#L11-L29)、[S·audio_keystroke_audit.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/experimental_v3/audio_keystroke_audit.py) | 授权库、WAV，错绑需原片，无模型密钥<br>服务器只读、S 合成夹具 |
| KM-08c<br>已确认 | 浏览器 3D 影棚与按需加载。Three.js 灯光、色调映射和按需加载，媒体清单不可证明首帧性能 | 否 | S<br>[S·scene.ts L76](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/features/keyboard3d/scene.ts#L76-L106)、[S·scene.ts L180](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/features/keyboard3d/scene.ts#L180-L185)、[S·ProductArt.tsx L22](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/features/catalog/ProductArt.tsx#L22-L26) | 本地图、模型和 WebGL，无强制密钥<br>S 源码，未测帧时 |
| KM-08d<br>已确认 | 全站互斥试听。主线有播放器互斥，V3 实录选择与单键、整段互停在 S | 否 | M 基础互斥＋S<br>[M·playback.ts L24](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/features/compare/playback.ts#L24-L31)、[S·playback.ts L3](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/features/compare/playback.ts#L3-L20)、[S·keystrokeAudio.ts L123](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/features/compare/keystrokeAudio.ts#L123-L146) | 真实库、音频和浏览器，无模型密钥<br>M 手机有失败，S 未实播 |
| KM-09a<br>已确认 | 无模型密钥回归与手动云端冒烟。离线工作流按分支触发，真服务为手动可选作业 | 是 | M<br>[M·ci.yml L3](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/.github/workflows/ci.yml#L3-L21)、[M·ci.yml L175](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/.github/workflows/ci.yml#L175-L201) | 一般回归无需云密钥，手动冒烟需配置<br>Actions 作业逐项核实 |
| KM-09b<br>已确认 | 双视口浏览器回归。主线有双视口 Chrome，另一个 V3 脚本只在 S 等分支 | 否 | M 常规＋S 专项<br>[M·test_browser.py L481](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_browser.py#L481-L506)、[M·ci.yml L123](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/.github/workflows/ci.yml#L123-L174)、[S·test_browser_v3.py L573](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/test_browser_v3.py#L573-L594) | 常规需样例和构建，专项需 V3 库及素材<br>M CI 与本机分列，S 未跑专项 |
| KM-09c<br>已确认 | Ubuntu 部署包与单进程约束。Ubuntu 部署清单、反代与单 worker 服务模板 | 否 | D、S<br>[D·deploy L3](https://github.com/Josepheeeee/keymind-site/blob/2122194f280e0d02a9bd8086911f0aa6e7ac5931/deploy/README.md#L3-L18)、[D·keymind.service L15](https://github.com/Josepheeeee/keymind-site/blob/2122194f280e0d02a9bd8086911f0aa6e7ac5931/deploy/systemd/keymind.service#L15-L21)、[D·verify_release.py](https://github.com/Josepheeeee/keymind-site/blob/2122194f280e0d02a9bd8086911f0aa6e7ac5931/deploy/scripts/verify_release.py) | 模板无密钥，部署需主机与私有配置<br>S 部署，未打包 |

#### 风险和禁止外推项

| ID 与原状态 | 主张和核验边界 | M 完整包含 | 位置与固定提交链接 | 资料、密钥与复核方式 |
| --- | --- | --- | --- | --- |
| KM-R01<br>待确认 | 并发收益与护栏拦截率。并发和越权测试不能给出加速比或统一拦截率 | 否 | M 有机制，缺收益证据<br>[M·test_agents.py L186](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_agents.py#L186-L208)、[M·test_guards.py L35](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_guards.py#L35-L93) | 需同题基线、资源观测，真模型需密钥<br>后端，未压测 |
| KM-R02<br>待确认 | 真人语音长时稳定性。真人长时改口与端到端分位数缺测 | 否 | M、S 为有限证据<br>[M·E18 L7](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/experiments/E18/README.md#L7-L18)、[S·E19 L31](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md#L31-L35) | 需真人录音、设备与识别服务<br>历史回放及小样本，未补测 |
| KM-R03<br>待确认 | 独立泛化与生成正确性。独立泛化、消融及生成逐句核验仍不足 | 否 | M、S 为调优集<br>[M·knowledge L24](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/knowledge/README.md#L24)、[S·E19 L31](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md#L31-L35) | 需新题、标注与真服务密钥<br>核对题集说明 |
| KM-R04<br>待确认 | 真实向量与重排的商品泛化收益。无法从 E20 离线结果推出真向量及重排收益 | 否 | S 为离线替身<br>[S·E20 L5](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E20/REPORT.md#L5-L7)、[S·eval_recall.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/experimental_v3/eval_recall.py) | 需冻结库、真向量与重排密钥<br>历史报告，未跑 live |
| KM-R05<br>待确认 | 公开主分支可复核性。公开版本已逐项定位，主线仍不能复现全部主张 | 否 | M、S、P、D＋私有材料<br>[M·README](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/README.md)、[S·E19](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md)、[S·E20](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E20/REPORT.md)、[P·asr.py](https://github.com/Josepheeeee/keymind-site/blob/79f585e7a2feac4ec3a583890f0d04d794d9cba1/pipelines/video_intake/asr.py) | 公开读取无需登录，非公开项另需资料<br>本次 A 核验 |
| KM-R06<br>不采用 | 公开运营与正式核价。没有取得官网终验和公开运营凭证，不能宣称正式上线 | 否 | M 门禁＋服务器实验库<br>[M·TASKS.md](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/TASKS.md)、[M·release.py L70](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/release.py#L70-L94)、[S·E20 L11](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E20/REPORT.md#L11) | 需冻结清单、逐版官方证据与发布记录<br>仅夹具及价格元数据 |
| KM-R07<br>不采用 | 多实例与生产容量。进程内会话、事件与票据不能证明多实例续读或高可用 | 否 | M 进程内＋D 反证<br>[M·orchestrator.py L54](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/orchestrator.py#L54-L80)、[M·speech.py L64](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/speech.py#L64-L80)、[D·keymind.service L18](https://github.com/Josepheeeee/keymind-site/blob/2122194f280e0d02a9bd8086911f0aa6e7ac5931/deploy/systemd/keymind.service#L18) | 需多实例环境与容量测试<br>查源码及单进程模板 |
| KM-R08<br>不采用 | 完全消除幻觉或语义误判。护栏不保证零误判，语义和端到端商品解析有反例 | 否 | M 校验＋S 反例<br>[M·guard.py L133](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/guard.py#L133-L164)、[S·E19 L156](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md#L156)、[S·E20 L7](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E20/REPORT.md#L7) | 历史反例公开，复现实验需库或密钥<br>后端、历史报告 |
| KM-R09<br>待确认 | 采集组件实际覆盖范围。代码可选择多种识别后端，实际逐条使用占比未证实 | 否 | P 入口＋缺失的原料记录<br>[P·asr.py L258](https://github.com/Josepheeeee/keymind-site/blob/79f585e7a2feac4ec3a583890f0d04d794d9cba1/pipelines/video_intake/asr.py#L258-L316)、[P·ocr.py L165](https://github.com/Josepheeeee/keymind-site/blob/79f585e7a2feac4ec3a583890f0d04d794d9cba1/pipelines/video_intake/ocr.py#L165-L180) | 需原片、任务日志与逐段后端记录<br>仅源码及元数据 |

### 历史证据能支持什么

- 本次实际读取 M 的来源台账，52 条中 51 条标为已验证、1 条受阻。内存构建得到 78 张词卡。`eval.tsv` 有 94 行题目，其中 81 条有目标段落，13 条应拒答。[变更记录](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/CHANGELOG.md#L9) 的命中和编码耗时属于历史测试，本次未调用真向量、重排或生成模型。
- [E18 回放](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/experiments/E18/README.md#L7-L18) 可查同段回放，[E19 语义组](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md#L80-L111) 可查整例 40/43 与条件匹配 41/43。都是原报告记录。语义预览耗时未覆盖整站商品上屏。两者均未在本轮重跑真服务。
- [E20 原报告](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E20/REPORT.md#L5-L29) 明示泛化验收未通过。给定标注条件的 6,750 张返回卡与端到端 B3 的 220/940 张违规卡属于不同实验组。该报告的冻结库 SHA-256 与本次服务器实测值一致。未复算商品排序或确认逐版素材归属。
- 核对依据见 [索引](evidence_index.json) 的 `report_facts`、`knowledge_eval` 与 `scope`。旧文档的“未推送”反映撰写时点，公开状态以本次实取为准。

### GitHub Actions

[工作流定义](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/.github/workflows/ci.yml) 在 M、S、P、D 上的 Git blob 相同。`push` 匹配 `main` 和 `codex/**`，`pull_request` 目标为 `main`，也允许 `workflow_dispatch`。前端使用 Node 24、pnpm 11，运行格式、类型、构建和 Node 测试。后端以 Python 3.12 和 seed 样例运行 backend、归档实验与 E18 发现套件。浏览器作业依赖前两项，运行 `backend.test_browser`，未显式调用 `backend.test_browser_v3`。云端冒烟需手动且模式非 `none`。

执行 `gh run list --repo Josepheeeee/keymind-site --limit 10` 并读取 JSON 与逐次 jobs。下表时间为 UTC，工作流均为 **KeyMind CI**，触发均为 **push**，状态均为 `completed`。前端含构建和 Node，后端含 Python 及实验。最近窗口 7 次成功，3 次取消。取消均发生于桌面与手机浏览器步骤，未计作断言失败或成功。

| 运行时间与链接 | 分支 | 提交 | 总结果 | 前端 | 后端 | Chrome | 云冒烟 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [2026-12-28 03:12:29](https://github.com/Josepheeeee/keymind-site/actions/runs/52215099768) | codex/e19-semantic-skydive | `8e18ea01caf3f7639a8044f12d678f6c74833f09` | success | success | success | success | skipped |
| [2026-12-27 04:19:37](https://github.com/Josepheeeee/keymind-site/actions/runs/52055923176) | codex/e19-semantic-skydive | `ccec7ed72c683009ecf6fc2209246a68388427ca` | cancelled | success | success | cancelled | skipped |
| [2026-12-26 16:46:16](https://github.com/Josepheeeee/keymind-site/actions/runs/51977548499) | codex/e19-semantic-skydive | `8fe1eb9afe6d27bbbe9993051641dd3dd1ea904d` | cancelled | success | success | cancelled | skipped |
| [2026-12-26 16:16:49](https://github.com/Josepheeeee/keymind-site/actions/runs/51973986694) | codex/e19-semantic-skydive | `f8c854e849d1fdce278170882a021c22ca6061f5` | cancelled | success | success | cancelled | skipped |
| [2026-12-26 14:50:39](https://github.com/Josepheeeee/keymind-site/actions/runs/51963782956) | codex/e19-semantic-skydive | `83e210b8b21ee5b392b11ba151aa0b82b185202f` | success | success | success | success | skipped |
| [2026-12-26 12:19:58](https://github.com/Josepheeeee/keymind-site/actions/runs/51946790694) | codex/e19-semantic-skydive | `b2ac5d60351c8e7716beb69972a49904c251df46` | success | success | success | success | skipped |
| [2026-12-26 11:18:45](https://github.com/Josepheeeee/keymind-site/actions/runs/51940149096) | codex/e19-semantic-skydive | `11aef4af5e834285ca5035e5db1fddfc3cb846e2` | success | success | success | success | skipped |
| [2026-12-26 06:10:58](https://github.com/Josepheeeee/keymind-site/actions/runs/51907434300) | codex/voice-hud-recording | `d23a1e7c865364bea57bb930a7fb955d134930b3` | success | success | success | success | skipped |
| [2026-12-26 06:10:53](https://github.com/Josepheeeee/keymind-site/actions/runs/51907425964) | codex/ecs-deploy-kit | `2122194f280e0d02a9bd8086911f0aa6e7ac5931` | success | success | success | success | skipped |
| [2026-12-26 03:54:08](https://github.com/Josepheeeee/keymind-site/actions/runs/51893163859) | codex/voice-hud-recording | `38b539e8921acc753e912159d41af423e38bff02` | success | success | success | success | skipped |

**另查主线**　最近窗口未含 M。按分支另查顶端提交，以下运行同为 KeyMind CI 的 push，不并入上表。

| 运行时间与链接 | 分支 | 提交 | 总结果 | 前端 | 后端 | Chrome | 云冒烟 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [2026-12-25 17:03:13](https://github.com/Josepheeeee/keymind-site/actions/runs/51818843041) | main | `af094ec6fa1cac1f74405e6f5eb79cb70a776055` | success | success | success | success | skipped |

P 的分支查询未返回运行记录，分支名也不在 push 触发范围内。不能排除其他分支、历史 PR 或手工验证。未下载含环境信息的完整作业日志，未把作业成功换算为云端用例数。详见 [CLI 筛选字段](gh_run_list.log)、[最近运行](runs.json)、[补查](ci_other_branches.json) 和 [逐步结果](ci_jobs.json)。

### A 可替换的简历表述

> 独立开发 KeyMind，在[主线 af094ec 的导购回归](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_agents.py)和[发布测试](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_release.py)中提供混合查询、工具校验与快照回退的复现入口。另在[实验分支 8e18ea0](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md)保留流式语义预览评测，在[采集分支 79f585e](https://github.com/Josepheeeee/keymind-site/blob/79f585e7a2feac4ec3a583890f0d04d794d9cba1/pipelines/video_intake/asr.py)实现离线转写管线。

“独立开发”沿用本人陈述。以上分支用于展示作品，未作上线声明。

## 实验 J　测试、价格、发布和媒体

### 主线与补充回归

下表按每次命令独立计数。失败列含测试加载错误，跳过列来自框架。时长分别列测试框架报告和外部墙钟，后者含解释器启动、导入与退出。专项、发现、复测存在重合，不求和。日志保留测试名、状态、异常类型和汇总，过滤环境与请求详情。

#### M 主线，直接从 wt-aj 执行

| 套件与日志 | 尝试 | 通过 | 失败或错误 | 跳过 | 框架秒 | 墙钟秒 | 退出码 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [指定 catalog + release + deploy](targeted.log) | 12 | 11 | 1 | 0 | 29.64 | 37.394 | 1 |
| [tests 与 frontend Node](node.log) | 36 | 36 | 0 | 0 | 2.1415002 | 2.5773 | 0 |
| [backend 全量 discover](backend.log) | 51 | 51 | 0 | 0 | 69.719 | 108.7675 | 0 |
| [复核已存在的 catalog + release](targeted_present.log) | 11 | 11 | 0 | 0 | 26.941 | 34.3367 | 0 |
| [CI 归档实验 demo/experiments](demo_experiments.log) | 2 | 2 | 0 | 0 | 0.18 | 0.8495 | 0 |
| [CI E18 离线](e18.log) | 6 | 6 | 0 | 0 | 0.256 | 2.8257 | 0 |

原样执行的三条核心命令如下，环境隔离和附加命令见 [suites.py](suites.py) 及 [suites.json](suites.json)。

```powershell
& .venv\Scripts\python.exe -m unittest backend.test_catalog backend.test_release backend.test_deploy -v
node --test tests/*.test.js frontend/*.test.mjs
& .venv\Scripts\python.exe -m unittest discover -s backend -p "test_*.py" -v
```

原组合的 `_FailedTest.test_deploy` 是缺少 `backend.test_deploy` 的导入错误，断言失败为 0。去掉缺失模块另跑只说明其余套件可通过。发现命令不会尝试不存在的文件，也不会触发 `test_browser.py` 中 `__main__` 入口。51 项没有包含真实 Chrome 运行。

#### 同一提交的扩展离线套件

| 套件与日志 | 尝试 | 通过 | 失败或错误 | 跳过 | 框架秒 | 墙钟秒 | 退出码 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [采集 V2 初跑](intake_v2.log) | 95 | 92 | 1 | 2 | 21.749 | 25.3179 | 1 |
| [demo/evaluation](demo_eval.log) | 4 | 4 | 0 | 0 | 0.056 | 2.199 | 0 |
| [demo/tests Python](demo_python.log) | 40 | 39 | 0 | 1 | 3.499 | 6.8249 | 0 |
| [demo/tests Node](demo_node.log) | 76 | 76 | 0 | 0 | 2.0102643 | 2.4817 | 0 |
| [归档示例，首次不完整副本](legacy_examples.log) | 21 | 19 | 2 | 0 | 0.9631241 | 1.2169 | 1 |
| [归档示例，完整主线复测](legacy_complete.log) | 35 | 35 | 0 | 0 | 0.7064005 | 1.4445 | 0 |
| [采集 V2 补依赖复测](intake_v2_retry.log) | 95 | 93 | 0 | 2 | 20.365 | 23.2868 | 0 |

- 采集测试会创建 `.local/intake`，因此与 demo 一起使用交付目录内的 M 临时归档。采集首次缺 `imageio_ffmpeg`，临时目录安装其声明依赖的 0.8.2 版后重测通过可执行部分。两项仍缺本机原料。未改虚拟环境。demo 的 Zipformer 合成样本未指定，跳过一项。
- 首次归档示例只提取 examples，缺少相对引用的 drafts 和设计文档，两个文件加载失败。在完整主线重跑全部通过。首次框架将失败文件各计一项，故两次发现的测试总数不同。[扩展结果](supplemental.json) · [复测](rechecks.json)

#### S 语义分支的单独复测

用独立临时归档执行以下模块，未并入 M。部署覆盖模板、Bash 语法和干跑、回环替身。音频覆盖合成数据及工作簿。

| 套件与日志 | 尝试 | 通过 | 失败或错误 | 跳过 | 框架秒 | 墙钟秒 | 退出码 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| backend.test_deploy，venv | 20 | 20 | 0 | 0 | 12.79 | 13.8258727 | 0 |
| backend.test_audio_audit_v3，venv | 1 | 0 | 1 | 0 | 0.0 | 1.5883699 | 1 |
| backend.test_audio_audit_v3，系统包前置 | 7 | 7 | 0 | 0 | 1.893 | 14.1128864 | 0 |

音频首次缺 `PIL`，只记录一次加载错误。补入 `C:\Users\33969\AppData\Local\Programs\Python\Python312\Lib\site-packages` 后才执行实际用例。见 [branch_tests.json](branch_tests.json) 和 [日志](branch_tests.log)。

### M 桌面和手机 Chrome

单独执行 `backend.test_browser`，按视口计数。使用提交归档和同摘要样例库，构建输出及浏览器临时文件置于交付目录。隔离库的 `frontend/node_modules` 指向主工作区的忽略依赖目录，临时副本仅借用已安装依赖。没有安装到主仓或改主仓跟踪文件。

| 运行方式 | 尝试视口 | 通过 | 失败 | 跳过 | 墙钟秒 | Chrome 测试退出码 | 通过的宽度 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| chrome_prepend | 2 | 1 | 1 | 0 | 129.3961 | 1 | 1440 |
| chrome_append | 2 | 1 | 1 | 0 | 123.5979 | 1 | 1440 |
| chrome_390_diagnostic | 1 | 1 | 0 | 0 | 72.1957 | 0 | 390 |

- 纯 venv 无 Playwright。前置系统包路径后可导入 Playwright 1.65.2。第二轮改为向解释器搜索路径末尾追加，venv 保持优先。两轮都跑未改动的原始用例，1440×860 通过，390×860 均在 [第 431 行](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_browser.py#L425-L438) 失败。
- 复现路径为模拟输入筛选与改口，打开 K01 / K07 导购双列并加购，再要求试听左边。动画元素计数检查完成后，导购内 K01 按钮未在断言窗口内呈现 `data-playing=true`。两轮手机此后的步骤均中断。未把 CI 通过替代本机结果。[两轮结果](browser_audit.json) · [日志](browser_audit.log)
- 附加诊断只跑 390，保留原断言和超时，增加 DOM 与音频事件监听。页面有两个 K01 按钮，导购内只有一个，点击命中导购按钮。相对计时 246.1 ms 播放态变为真，246.2 ms 进入 waiting，246.8 ms 变为假，495.3 ms 再变为真。断言前后都为真，整轮通过。观测会改变时序，不能据此判定前两轮根因，亦不能推出真实 WAV 播放结论。[事件明细](browser_diagnostic.json)
- 诊断外层清理首次因目录前缀保护返回 1，核准路径后已回收临时副本，保留原始事件。上表列出浏览器子测试自身结果。构建准备中有两次路径保护中止，随后 Vite 三次失败，后两次明确缺少 Rollup 的传递依赖。补全临时依赖引用后 `tsc --noEmit` 和 `vite build` 分别以 8.2765 s、21.6237 s 通过。[首次准备](browser_setup_initial.json) · [路径检查](browser_setup_path_check.json) · [首次构建](browser_first_build.json) · [第二次](browser_second_build.log) · [第三次](browser_third_build.log)

### 整数分独立核验

[price_audit.py](price_audit.py) 从 `public/catalog.js` 读取样例，以编号和只读 SQLite `sample-e23c5581e966` 对齐。价格按十进制元乘 100，逐项确认可整除到分并严格比较数据类型。整包数用 `divmod` 的商加余数非零指示值独立计算。再与真实 `quote`、`recommend`、`browse`、`compare_versions`、提议汇总和前端格式化函数核对。

共 39,720 项程序断言，通过 39,720，失败 0，用时 2.6054 s。断言存在重复遍历，不能当作商品或用户数量。样例库内 1,006 条均为模拟记录，含键盘 1,000、键帽 3、轴体 3。静态 JS 仅与键盘逐一对号。库中 `website` 只是样例来源标签。

| 核验对象 | 尝试 | 通过 | 失败 |
| --- | --- | --- | --- |
| 编号集合、版本、库前后摘要 | 6 | 6 | 0 |
| JS 键盘与 DB 元转分、静音属性 | 1000 | 1000 | 0 |
| DB 来源与单价 | 1006 | 1006 | 0 |
| 静态整元预算集合 | 358 | 358 | 0 |
| 整包数量与小计 | 30000 | 30000 | 0 |
| 单品预算上下界 | 5105 | 5105 | 0 |
| 整库枚举及分页 | 5 | 5 | 0 |
| 前端标记集合与格式 | 2 | 2 | 0 |
| 未知值硬条件排除 | 206 | 206 | 0 |
| 同品类双向价差 | 2018 | 2018 | 0 |
| 换轴提议及确认 | 2 | 2 | 0 |
| 内存构造报价 | 12 | 12 | 0 |

**可复算示例**　轴体按每款 1 至 10,000 颗遍历。买 87 颗、上限 23,000 分时的实际输出如下。

| 版本 | 颗 / 包 | 整包数 | 每包分 | 小计分 | 入选 |
| --- | --- | --- | --- | --- | --- |
| S01 | 10 | 9 | 3000 | 27000 | 否 |
| S02 | 35 | 3 | 7000 | 21000 | 是 |
| S03 | 45 | 2 | 9000 | 18000 | 是 |

- K04 在 `maxFen=49999` 时排除，`maxFen=50000` 时纳入。全库命中数从 619 变为 620。单品另核相等上下界、低一分和高一分。
- 按目录顺序同品类相邻循环配对并反转，另加指定配对。API 返回绝对值，提议另核节省方向。K01 换 K546 少 22,000 分，静音改为普通轴。换 K04 多 10,100 分，静音未核实。两例均保留确认，不代表成交节省。
- 103 个静音未知的键盘均经实际 TypeScript 函数显示“未知”，要求静音或非静音都会排除未知。另用内存造例检查官网优先、无官网报价确认后旗舰店回退、失效与缺价标“待核价”。[原始输出](price_audit.json) 区分真实代码、模拟数据与造例。没有检查实时官网或购买资格。

### 发布门禁与回退演练

交付目录的临时夹具含三个品类的合成记录、知识片段和占位媒体。调用 M 的 `backend.release.main` 进行异常注入，要求异常符合预期、旧指针逐字节不变、回读与基线相同、锁已释放，且失败构建无目标目录。各阶段独立判定。

| 异常 | 阶段 | 异常类型和观测原因 | 阻断且旧版可读 | 操作 ms |
| --- | --- | --- | --- | --- |
| 移除 K 官方报价 | build | ValueError · K 官方价缺失或未确认官网无价 | 是 | 35.1269 |
| 将 K 录音的版本改为 C | build | ValueError · K recording 缺失、错版或未核验 | 是 | 33.1675 |
| 改写新快照报告的数据库摘要 | switch | ValueError · 快照校验失败 | 是 | 19.4835 |
| 在 new.json 替换 current.json 时注入故障 | switch | OSError · injected pointer replace failure | 是 | 54.6676 |
| 附加 V09，混入模拟样本 | build | ValueError · K 虚构样本或未确认真实性 | 是 | 33.5337 |

指定异常 4/4 阻断。另加模拟样本 1/1 阻断，未混入原分母。原子切换故障是对 `Path.replace` 的定点注入，不代表断电或真实磁盘故障。

**回退并验证**　每轮先切到 new，确认 previous 指向 old。开始计时后启动独立 Python CLI 执行 rollback，父进程再用 `store.snapshot()` 只读加载，核对指针、修订号、商品编号、名称、报价、知识片段编号及数据库 SHA-256，全部核完才停表。10/10 次通过。包含进程创建和读校验，不含预切换、服务重启、HTTP、Nginx 或 DNS 恢复。

| 轮次 | CLI ms | 回读与核验 ms | 总计 ms | 回读通过 |
| --- | --- | --- | --- | --- |
| 1 | 1248.3595 | 24.4376 | 1272.7971 | 是 |
| 2 | 531.6483 | 16.2569 | 547.9052 | 是 |
| 3 | 550.5070 | 12.7059 | 563.2129 | 是 |
| 4 | 507.0997 | 12.1695 | 519.2692 | 是 |
| 5 | 603.6188 | 11.7002 | 615.3190 | 是 |
| 6 | 495.5186 | 13.6104 | 509.1290 | 是 |
| 7 | 454.4587 | 12.0792 | 466.5379 | 是 |
| 8 | 630.7388 | 11.6543 | 642.3931 | 是 |
| 9 | 543.7947 | 13.0134 | 556.8081 | 是 |
| 10 | 519.3856 | 12.1450 | 531.5306 | 是 |

总时长范围 466.54–1272.80 ms。按实验清单对有效样本排序并向上取整秩，P50 为 547.91 ms，P95 为 1272.80 ms。Python 默认偶数样本中位数取中间两项均值，故 JSON 的 `median_ms` 为 552.36 ms。P95 在本轮等于最大值，首轮也最慢。仅代表本机夹具的耗时，不用作生产恢复承诺。临时目录已清理。[脚本](release_audit.py) · [完整前后状态](release_audit.json)

### 部署卫生与停止条件

按字节、区分大小写递归扫描 `backend/presentation`、`frontend/src`。M 工作树与 Git 树经换行归一化后 35/35 个文件摘要一致。行数按命中行计算，目录、文件与行号见 [deploy_audit.json](deploy_audit.json)。

| 分支 | 扫描文件 | 含 TEMP_TEST_ONLY 文件 | 命中行 | 有部署清单 | 有部署测试 |
| --- | --- | --- | --- | --- | --- |
| main | 35 | 0 | 0 | 缺 | 缺 |
| codex/ecs-deploy-kit | 40 | 8 | 9 | 有 | 有 |
| codex/e19-semantic-skydive | 66 | 12 | 14 | 有 | 有 |
| optimize_data_pipeline | 35 | 0 | 0 | 缺 | 缺 |

M 和 P 没有部署手册，不能据主线零命中判定发布通过。D 与 S 的手册摘要一致。[打包前门禁](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/deploy/README.md#L9-L18) 要求移除临时模块、后端注册和前端入口。两分支均仍保留，S 另有临时音频筛选标记。**停止打包**。单测里的模板校验并未验证候选包已清理。

按[上线清单](https://github.com/Josepheeeee/keymind-site/blob/2122194f280e0d02a9bd8086911f0aa6e7ac5931/deploy/README.md#L179-L182)逐行核对如下。

| 手册行 | 检查内容 | 状态与缺口 |
| --- | --- | --- |
| 179 | 清回听入口、关日志、直连和反代拒绝访问 | D、S 有标记，阻断。M 的进程内 TestClient 关闭语音及日志后，回听路由返回 404。未验证生产配置或代理。 |
| 180 | 回环与 HTTPS 执行 verify_release，核特性与正式修订 | 未在服务上执行。M 进程内 features 为 200、no-store、voiceLog=false、simulatedCatalog=true。原隔离目录无 dist，根路径返回 404。后续 Chrome 另在已构建的临时副本运行。 |
| 181 | 外部 TLS、跳转、同源、SSE、WS、媒体分段 | 未进行外部网络验收。仅核模板、离线替身和本地测试。 |
| 182 | V01–V10、正式目录、回退与授权 | 部分本机场景及夹具通过。冻结清单缺失、手机试听有失败、原片未核。未进行 Ubuntu 候选包部署或生产验收。 |

### V3 服务器只读核验（KM-08b）

2026-12-28 07:15:31–07:15:36 UTC，通过 SSH 在 `aliyun:/opt/keymind/v3data` 运行标准输入传送的 Python 代码。首次用 shell 枚举目录退出 2，标准错误未保留，原因未确认。改用 `ssh -o BatchMode=yes … aliyun "python3 -I -B -"` 成功，退出 0。SQLite 使用 `mode=ro&immutable=1`、`query_only=ON` 与内存临时表。未发现 WAL、SHM 或回滚日志。查询前后数据库与媒体清单的字节数、修改时间和 SHA-256 相同。未调用服务接口，未改配置或重启服务。仅传回聚合数据，未复制媒体、库或来源文本。

| 观察项 | 实测结果 |
|---|---|
| 型号与版本 | 184 个独立型号、1,129 个独立版本，孤立版本 0 个。按 `audio_clips_json` 非空数组计，93 个型号下 153 个版本绑定音频，153/1,129 = 13.55%，976 个版本无绑定。 |
| 音频完整性 | 436 条绑定对应 436 个唯一相对路径和 436 个唯一 SHA-256。逐条读取 WAV，436/436 文件存在、摘要相符、头可读、声道和采样率一致、帧数为正、声明时长误差不超过 1 ms。目录内无未引用 WAV，未见跨版本共用路径或摘要。 |
| 归属限制 | 377 条标记为 `single_switch`，59 条为 `anchored`。436/436 的 `needs_attribution=false`，同时 436/436 的 `version_verified=false`。元数据仅证明版本绑定与文件完整性，无法据此认定轴体或版本归属正确。 |
| 价格依据 | `video_estimate` 541 个版本，其中 541 个有下界、491 个有上界。其余 588 个版本均为 `unknown`，无上下界。此库无官网核价类别，不能据此证明正式上架或任何线上成交。 |
| 媒体清单 | `media/manifest.json` 的 `entries` 有 547 条，覆盖 184 个型号，含 184 条默认项。状态 `missing` 356 条、`needs_review` 191 条。547 条均有 `appearance_3d`，不可作为实拍或可交互验收数。 |
| 图像文件 | 191 次选中照片引用指向 188 个不同文件，547 次影棚渲染引用指向 319 个不同文件。共 507 个 WebP，文件内容摘要与文件名全部匹配，未见选中照片或影棚引用缺文件。 |

本机未发现 `E:\keymind_intake_v3\derived`。隔离库也缺少 `backend/experimental_v3/audio_keystroke_audit.py`、`backend/test_audio_audit_v3.py`、`backend/test_browser_v3.py` 及本地 V3 数据库。逐段声学审计依赖派生 WAV 及匹配的工具版本。判断解说、VAD 边界、画面 OCR、FFmpeg 切点和同款不同轴错绑，还需对应视频原段、时间线和人工复核。未做原片抽验，错绑率无分母。未测 3D 实际首帧、加载失败回退和多处试听互斥。

- `catalog_v3.db` SHA-256 为 `35dd6b9ae228ac086bb0de9d803862fa0697da50723242779de43fb0c778a774`。
- `media/manifest.json` SHA-256 为 `19623c8e637b778a9fccacf473d89af30f349c7f7deb02b8fa6c4deda71e89b0`。
- 复核脚本为 [v3_audit.py](v3_audit.py)，SQL、原始计数、环境和指纹见 [v3_audit.json](v3_audit.json)。在隔离库下用 `.venv\Scripts\python.exe -B` 运行该脚本会刷新同目录 JSON。

**额外核对**　服务器 `catalog_v3.db` 与 [E20 记录的冻结库](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E20/REPORT.md#L25-L29) 摘要逐字符一致。只能证明数据库字节相同，不能证明当前服务加载了此库，也不能证明媒体清单与原视频相符。`version_verified` 与 `needs_attribution` 是两个不同字段，不能互相替代。

### J 可替换的简历表述

> 在本机隔离环境验证整数分、整包计价和预算边界。对缺价、错版录音、摘要不符和原子切换失败 4 类故障全部阻断。10 次回退均读回并核对旧版，含 CLI 启动的 P50 为 547.91 ms。另只读核验视频参考价实验库，1,129 个版本中 153 个绑定 436 段 WAV，版本覆盖 13.55%。

原模板中的“同版实录抽验”本轮未进行，实际原片抽验样本为 0，错绑率无有效分母。上面只写元数据完整性。不要替换成“同版实录已验证”“错绑为零”“生产秒级恢复”或“真实核价后上线”。

## 交付范围、复核与回退

- **复现顺序**　在记录的隔离根目录，使用 `.venv\Scripts\python.exe -B` 和交付目录下的脚本。`suites.py` 跑核心和 CI 离线套件，`price_audit.py` 与 `release_audit.py` 分别复核价格与快照，`branch_tests.py` 仅验证 S，`browser_audit.py` 和 `browser_diagnostic.py` 区分原回归与诊断。`v3_audit.py` 依赖只读 SSH。脚本会刷新同名结果，保留本次数据时应先另存副本。
- **公开证据**　远端命令为 `git -c credential.helper= -c http.sslBackend=openssl -c http.version=HTTP/1.1 ls-remote https://github.com/Josepheeeee/keymind-site.git`。独立抓取采用相同 HTTPS 参数，目标为交付目录的 `evidence.git`。`http_audit.py`、`check_links.ps1`、`extra_evidence.py` 和 `claim_audit.py` 生成访问证据、内容索引和映射。日志以允许字段保存，未导出凭据、环境值或原始媒体。`SHA256SUMS.txt` 覆盖所有顶层交付文件，排除校验单本身与可重新抓取的裸库。
- **仍未验证**　历史云模型效果的独立复现、逐版官网价、真实录音和错绑、真实 3D 帧时、正式 V09 全量门禁、生产权限、外部容量和服务恢复。未将真模型、浏览器或生产验收缺口计成通过。
- **回退范围**　此次只生成审计产物。隔离仓库和主工作区无需代码回退，远端无提交、推送或合并，网站未发布。要撤销本次交付只需移除本次生成的 `lane1_AJ` 产物，保留上级目录及主工作区其他文件。演练旧版只存在于已清理的临时夹具中，无服务器回退操作。

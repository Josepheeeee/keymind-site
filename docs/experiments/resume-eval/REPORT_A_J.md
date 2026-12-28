# KeyMind A / J 复核：E19 公开版本、回归与发布边界

**结论：可展示指定提交的应用能力，不具备正式发布条件。** 核对对象为 [语义分支 E19](https://github.com/Josepheeeee/keymind-site/tree/8e18ea01caf3f7639a8044f12d678f6c74833f09)，不是公开默认分支，也不是主工作区当前的归档分支。按最新版账本标题所指的实现或证据，E19 包含 **25/44**，同口径 main 包含 **15/44**。这是逐条版本判定，不是测试通过率，更不是可以照抄进简历的条数。

- **回归**：补建样例和隔离补依赖后，定向 32/32、Node 185/185；后端最终 366 通过、18 跳过，无失败或错误。样例 Chrome 两个视口均通过。首跑缺库、缺包、超时断言和扩展实验时限失败均保留在下文。
- **交付**：公共计价断言 39,720/39,720；门禁阻断 4/4，回退并读验 10/10，中位 973.197 ms。临时标记仍有 12 文件、14 行，**停止候选打包**。未部署、未发布、未重启服务。
- **媒体**：只读库中 153/1,129 版有录音（13.55%），436 段 WAV 完整；没有一段被标为版本已终验。完整性不表示绑定正确，也不证明正式价格。

## 运行范围与指纹

首条命令 `git rev-parse HEAD` 输出 `8e18ea01caf3f7639a8044f12d678f6c74833f09`，与要求逐字匹配；随后确认根目录和干净的 detached HEAD。首份审计快照 2026-12-28T17:53:15+08:00，末次状态快照 2026-12-28T18:15:26+08:00，均为本机带时区时间；SSH 和 GitHub 记录另按 UTC 标注。检出根目录为 `C:\Users\33969\AppData\Local\Temp\keymind-e19-swarm\wt-e19-aj`。公开 main 是 S 的祖先（`git merge-base --is-ancestor` 退出 0）；`git rev-list --count af094ec..HEAD` 为 38，`git diff --shortstat af094ec HEAD`：238 files changed, 37606 insertions(+), 1649 deletions(-)。

主工作区只读检查：`codex/resume-eval-archive`，HEAD `58bf677d96a253b114939571204b63bd66abc283`，原有 11 份文档修改。通过 `git --no-optional-locks` 读取 HEAD、分支、短状态和差异统计；前后四项均相同，未把这些文档作为 S 的证据。主工作区仅在指定的忽略目录写入工件。检出末态仍干净，两处既有依赖联接保留，测试用 `.local` 临时联接已移除。[起始状态与分支清单](context.json) · [末态](final_status.json) · [联接核对](suites_cleanup.json)

运行平台：Windows-11-10.0.26300-SP0；Python 3.12.10、Node v22.24.0、git version 2.55.0.windows.3、gh version 2.101.0 (2026-09-15)。使用检出的 `.venv` 和既有 `frontend/node_modules`，不覆盖共享依赖。以 `docs/TASKS.md` 的 Phase 4、`docs/PRD.md` 的 V02/V09 与技术设计中的发布边界为准，本次只审计，不修改产品或学习进度。

| 输入（SHA-256 按本机文件字节） | 摘要 |
| --- | --- |
| 02_KeyMind主张证据账本.md | `567817e52639a8b5bf071d1577c90a9d21a264ade2acbb3c070eaa3b9dbe854d` |
| 03_待补指标实验清单.md | `3006d7abb359d5054a38b6e9941910d3b810b63d78242ff89301c6dbbd2f5f60` |
| 上轮 REPORT_A_J.md | `be266511e3522d06ad2de9d9f0dbbf6623e8f3ad324f421f4951d902dd860e15` |
| ci.yml | `75f5219ca605e67fd732d0e9594e6cd2b3b274d3998971b7e7ed6af8bc3fb765` |
| release.py | `f22eea8b3f22cae51cfa1ce6ae17b24015772b316664a710d65b64842a5c36a2` |
| catalog.py | `15f600349f3a3b4dfeb321de71e6ce6cbd4cd10c955b08441801ec68c4170248` |
| catalog.js | `8e83d013d77a2de28f7e8165a11c4dc436c5946180702820eec88a5d3c3a70f7` |
| README.md | `93c9f36ded19e2046f3d07187581f4b85fbc62ca06131b252306917fdc69006b` |

Git blob 的原始字节摘要与行号索引见 [git_evidence.json](git_evidence.json)；Windows 工作树可能使用 CRLF。账本引用的专题报告只核对存在性和 SHA-256，见 [ledger_reports.json](ledger_reports.json)，没有复跑其他实验的付费模型或真人测量。

## 与上一轮 20261228-swarm 的关键差异

上轮列重新读取旧目录的 JSON、脱敏日志与报告并计算摘要；它是历史观测，不是本次又运行了 main。两轮的输入账本不是同一文本，先比口径，再比结果。[两轮原始对照及指纹](comparison.json) · [上轮套件日志复核](suites_baseline.json) · [价格与回退对照](price_release_comparison.json)

| 类别 | 对象 | 上轮 · main@af094ec | 本轮 · E19@8e18ea0 | 解释 |
| --- | --- | --- | --- | --- |
| 相同 | 远端和 Actions | main、S、P、D 等远端记录；最近 10 次 7 成功、3 取消 | ls-remote 各行、最近 10 次结构化记录均一致 | 换检出，不是远端分支移动 |
| 变化 | 账本与判定 | 44 条：35 已确认、6 待确认、3 不采用；旧 main 是 18 条 | 44 条：38 已确认、2 待确认、4 不采用；现 main 是 15 条，S 是 25 条 | 04f、06b、06c 改为复合验证或外部实验，不是 main 删除了实现 |
| 变化 | 匿名验证范围 | 110/110；仓内图 14/14 同摘要 | 136/136；仓内图 14/14 同摘要 | URL 集合改变；不把多次请求当新增链接 |
| 变化 | 去重与音频限制 | 会话＋模式＋轮次；音频上限对应 90 秒 | 会话＋轮次；上限对应 180 秒 | 代码边界改变；不证明真人长录稳定 |
| 新增能力 | 语义、消费水位、V3、3D 和部署 | main 无完整专项，部分已在独立 S 补测 | 本轮 S 为主检出，可直接测试语义流、V3 审计和部署模块 | 新增相对于 main，不等于本日首次公开 |
| 新增能力 | 定向组合 | 11/12；缺 test_deploy | 未 seed 31/32；seed 后 32/32，其中部署 20 项 | 本轮部署模块已存在；初错为样例缺失 |
| 变化 | Node / 后端发现 | 36/36；51/51 | Node 最终 185/185；后端 366 过、18 跳过，共 384 | 范围扩大，不能用总数差估算质量提升 |
| 变化 | Chrome 样例 | 两次整跑均仅 1440 通过；390 单独诊断通过 | 同一进程 1440 和 390 均通过 | 脚本和构建有变化，不能认定旧故障已修复 |
| 相同 | 计价与门禁 | 39,720 项通过；4/4 阻断 | 公共项相同；另加 8 项；4/4 阻断 | 样例库及 release.py 摘要相同 |
| 变化 | 旧版读验 | 10/10，中位 552.357 ms | 10/10，中位 973.197 ms | 独立实测，未控制主机负载 |
| 变化 | 临时标记 | 35 文件扫描，零命中；无部署套件 | 66 文件扫描，12 文件 14 行命中 | 本轮不允许打包 |
| 相同 | V3 同库 | 184 型号、1,129 版本；153 版 / 436 段；547 媒体条目 | 原有各计数、库与清单指纹一致 | 本轮增加键盘分类计数和帧长度核验；非新增素材 |

## A · 公开仓库与简历版本

### 远端事实与代码差异

实跑命令如下。匿名 Git 禁用凭据助手；GitHub CLI 仅用于只读查询 Actions，没有触发工作流或留存认证信息。

```powershell
git -c credential.helper= -c http.sslBackend=openssl -c http.version=HTTP/1.1 ls-remote https://github.com/Josepheeeee/keymind-site.git
gh run list --repo Josepheeeee/keymind-site --limit 10
```

| 代号 | ls-remote 广告的分支 | 完整提交 SHA | 本轮用途 |
| --- | --- | --- | --- |
| S | codex/e19-semantic-skydive | [8e18ea01caf3f7639a8044f12d678f6c74833f09](https://github.com/Josepheeeee/keymind-site/tree/8e18ea01caf3f7639a8044f12d678f6c74833f09) | 指定主检出，语义流、V3、3D、部署包 |
| M | main | [af094ec6fa1cac1f74405e6f5eb79cb70a776055](https://github.com/Josepheeeee/keymind-site/tree/af094ec6fa1cac1f74405e6f5eb79cb70a776055) | HEAD 指向的公开默认分支，对照 |
| P | optimize_data_pipeline | [79f585e7a2feac4ec3a583890f0d04d794d9cba1](https://github.com/Josepheeeee/keymind-site/tree/79f585e7a2feac4ec3a583890f0d04d794d9cba1) | 含可选 FunASR 的独立采集分支 |
| D | codex/ecs-deploy-kit | [2122194f280e0d02a9bd8086911f0aa6e7ac5931](https://github.com/Josepheeeee/keymind-site/tree/2122194f280e0d02a9bd8086911f0aa6e7ac5931) | 独立部署模板；S 的 Nginx 文件另有变化 |
| — | codex/keymind-context-guide | `c9ecb541407dd4e2792f05a2d976719ac240cd9f` | 记录远端分支，不作本轮执行基线 |
| — | codex/keymind-voice-design | `7ecd9e3a9861ddc40b07666df066ed0bab17ec5b` | 记录远端分支，不作本轮执行基线 |
| — | codex/voice-hud-recording | `d23a1e7c865364bea57bb930a7fb955d134930b3` | 记录远端分支，不作本轮执行基线 |

另有 `refs/pull/1/head`，不是分支。固定实验提交 **F** = [418eb589365a54a79b7e4a079e7e42bae4bf8996](https://github.com/Josepheeeee/keymind-site/tree/418eb589365a54a79b7e4a079e7e42bae4bf8996)，是 S 的祖先而非单独的远端分支头。公开 SHA 以 [ls-remote 原始结果](ls-remote.log) 和 [退出记录](ls_remote_attempt1.json) 为准，不用本地 origin 的缓存分支替代。P 的直接分支运行列表为空，不能视为已通过 CI。

**版本迁移时需要改写的说法：**

- KM-01a：[M 的 runkey](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/orchestrator.py#L62-L75) 包含 `mode`；[S 的 runkey](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/application/orchestrator.py#L62-L75) 改为 `(sessionId, turnId)`。两者仍排除传输 ID 和游标再核正文，S 仍从 [cursor](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/presentation/api.py#L581) 续读。不能把 M 的三元键写成 S 的实现。
- KM-R02：[M 上限](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/zipformer.py#L5-L7) 与 [S 上限](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/zipformer.py#L6-L8) 分别对应 90 秒和 180 秒 PCM；[S 的网关校验](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/speech.py#L134) 读取同一常量。账本中的旧冲突不可直接搬用，这也不是连续录音体验实测。
- KM-06c / R04：[M 的并发编码](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/retrieval.py#L98-L110) 使用 gather，[S 的批处理](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/retrieval.py#L105-L129) 先准备连接池再用 TaskGroup；S 与 F 的 `recall.py` 内容也不同。旧压测、故障归因和收益不能移植。S/M 的视频管线未互相变更，不能替代 P 的 FunASR 路径。[对象逐路径对照](versions_diff.json) · [范围 diff](trees_diff.json) · [关键行及两轮记录](comparison.json)

### 匿名访问与 README 图片

[匿名 GET](http_checks.json) 以去重 URL 为分母，共 136 个，最终 **136/136 返回 200**：111 个 blob、5 个 tree、14 个仓内图 URL、6 个共享徽章。116 个 GitHub 页面均检查仓库标题及完整 SHA 出现在 HTML 中；两版 README 各 7 个仓内图片，下载体的 SHA-256 与各自 Git blob **14/14 一致**。徽章仅验类型和 HTTP，不作稳定摘要承诺。M 的 `backend/test_release.py` 首次读取不完整、第二次直连超时，第三次成功，合计 138 次请求，未丢弃失败。

另用 [Invoke-WebRequest 脚本](check_links.ps1) 匿名 GET 交叉检查，**42/42 为 200**（5 个树、17 个关键文件、14 个仓内图和 6 个徽章），与上面的 URL 重叠，不相加。[IWR 原始结果](iwr.json) · [链接生成与校验](link_audit.py) · [重试](link_retry.py) · [附加取证](evidence.py)。HTTP 可读性不代表边界条件已复现。

### 逐项主张映射（以 E19 为主）

**读表规则**：“是”表示该提交含标题所指的核心实现，或可查的历史选型依据。仅有测试驱动而缺少标题要求的独立测量、只有部分功能、口径冲突或需外部原件的，按“否”并列出已具备部分。实现类的“是”不背书账本附带的速度、准确率或个人归属。状态沿用账本，★ 表示仅面试与作品说明；“不采用”项的链接为限制或反例。S/M/P/D/F 对应上表固定提交；“本地”包括专题报告和未公开的逐题数据，分支字母与同名实验按上下文区分。

本次从 Markdown 标题提取 44 个唯一 ID，逐项与旧映射核对。43 项有可定位的公开实现、历史记录或反例；KM-00a 没有对应公开源码，未编造链接。其中 KM-R01、R03、R05 从待确认转为已确认（仅面试），R04 从待确认转为不采用。这是输入账本的变化，不是本轮重新裁定其他实验。新口径 S 独有 11 项，M 独有的是 KM-01a 的**原三元键表述**。完整 JSON 保留原账本的 111 处固定提交引用（含重复）、原行号、专题文件和旧状态：[claim_map.json](claim_map.json) · [coverage.json](coverage.json) · [审计规则](claim_audit.py)。

#### 个人边界、接口与编排

| ID 与主张摘要 | E19@8e18ea0 是否包含 | main@af094ec 是否包含 | 账本 | 公开固定提交证据 | 判定及外部证据 | 复现条件 |
| --- | --- | --- | --- | --- | --- | --- |
| KM-00a 学历与实习窗口 | 否 | 否 | 已确认 | — | 本人陈述，不属项目仓库；没有对应 GitHub 链接 | 仅本人证明；无密钥 |
| KM-00b 个人交付范围 | 否 | 否 | 已确认 | [S·README.md](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/README.md) | S/M 有应用入口；个人独立交付归属不能由提交或测试证明 | 应用样例离线；归属另核 |
| KM-01a 正式轮次去重与断流续读 | 否 | 是 | 已确认 | [S·orchestrator.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/application/orchestrator.py) · [M·orchestrator.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/orchestrator.py) · [S·api.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/presentation/api.py) | M 的三元键含 mode；S 改为会话＋轮次，仍比对正文、保留游标，原口径不移植 | 样例、模型替身；混跑需 H 日志 |
| KM-01b 全双工语音网关 | 是 | 是 | 已确认 | [S·speech.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/speech.py) · [M·speech.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/speech.py) | 票据、ready、增量与结束；不代表真人质量或生产吞吐 | 替身离线；真 ASR 需模型＋音频或云密钥 |
| KM-01c 长连接反向代理 | 是 | 否 | 已确认 | [S·keymind.conf](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/deploy/nginx/keymind.conf) · [D·keymind.conf](https://github.com/Josepheeeee/keymind-site/blob/2122194f280e0d02a9bd8086911f0aa6e7ac5931/deploy/nginx/keymind.conf) · [M·api.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/presentation/api.py) | S/D 有反代，M 仅有 SSE 心跳等应用端支持；未经公网验证 | 模板离线；实测需授权代理 |
| KM-02a 隔离派发与并行查询 | 是 | 是 | 已确认 | [S·agents.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/application/agents.py) · [M·agents.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/agents.py) | 独立专家、只读工具与并行派发；基准耗时留在 C | 样例替身；真模型需密钥和题集 |
| KM-02b 只读页面上下文 | 是 | 是 | 已确认 | [S·store.tsx](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/app/store.tsx) · [M·store.tsx](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/app/store.tsx) | 按字段提交页面快照，并非整份待确认方案 | 样例、替身；无密钥 |
| KM-03a 调用前校验 | 是 | 是 | 已确认 | [S·guard.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/application/guard.py) · [M·guard.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/guard.py) | 角色、参数、修订与顺序校验；不能排除外部修订盲区 | 替身；C 注入集另备 |
| KM-03b 调用中预算、熔断与取消传播 | 是 | 是 | 已确认 | [S·harness.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/harness.py) · [M·harness.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/harness.py) | 期限、调用额度、熔断与应用侧取消；不承诺供应商终止计费 | 异步替身；时延需 C/H 轨迹 |
| KM-03c 调用后校验与防循环 | 是 | 是 | 已确认 | [S·guard.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/application/guard.py) · [M·guard.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/guard.py) | 核对结果与实查 ID、无进展循环、摘录清洗；不是零幻觉 | 样例、替身；压测集另备 |

#### 语义、语音与页面状态

| ID 与主张摘要 | E19@8e18ea0 是否包含 | main@af094ec 是否包含 | 账本 | 公开固定提交证据 | 判定及外部证据 | 复现条件 |
| --- | --- | --- | --- | --- | --- | --- |
| KM-04a Skydive 风格实时调度 | 是 | 否 | 已确认 | [S·voice.ts](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/voice.ts) · [M·voice.ts](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/voice.ts) | S 有单槽合并、改口抢占；M 仅有基础防抖和中断 | 转写回放离线；真流需密钥 |
| KM-04b 逐字段解析与证据定位 | 是 | 否 | 已确认 | [S·semantic_preview.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/semantic_preview.py) · [S·semantic_schema.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/semantic_schema.py) | S 有逐行字段、元转分、原词定位；约数意图须另测 | 模拟分块离线；真模型需密钥 |
| KM-04c 万字段合成池与动态 Schema 召回 | 是 | 否 | 已确认 | [S·schema_retriever.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/schema_retriever.py) · [S·E19](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md) | S 有原生与合成干扰池、BM25 召回；不是万种真实商品参数 | E19 基准与离线测试；无密钥 |
| KM-04d E19 v2 语义预览结果 | 否 | 否 | 已确认 | [S·E19](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md) | S 有杭州历史表和回放驱动，不含账本合并的本机 F 复测全量原件 | 基准、F 日志、云密钥；非真人 |
| KM-04e E18 语音识别选型 | 是 | 是 | 已确认 | [S·README.md](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E18/README.md) · [M·README.md](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/docs/experiments/E18/README.md) | 两树有 E18 术语选型历史和本地切换；不主张稳定优胜 | 读历史免密；复跑需同录音、模型和云密钥 |
| KM-04f E18 离线回归与网关预检 | 否 | 否 | 已确认★ | [S·README.md](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E18/README.md) · [M·speech.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/speech.py) | 离线回归存在；本机预检和外部握手不是仓库产物 | 离线免密；握手需环境授权与云密钥 |
| KM-05a 双修订号与乱序处理 | 是 | 是 | 已确认 | [S·voice.ts](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/voice.ts) · [M·voice.ts](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/voice.ts) | 条件与视图双修订、请求身份和转写校验；D 主线回放不改挂 S | Node、Chrome、样例；D 轨迹另备 |
| KM-05b 消费水位防重放 | 是 | 否 | 已确认 | [S·voice.ts](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/voice.ts) · [S·api.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/presentation/api.py) · [M·voice.ts](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/voice.ts) | S 计算并提交 commandOffset，跳过已消费的语音命令 | 模拟转写离线；无密钥 |
| KM-05c 分域状态、分字段保存与手动锁 | 是 | 是 | 已确认 | [S·store.tsx](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/app/store.tsx) · [M·store.tsx](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/app/store.tsx) | 分域更新、持久化与手动锁；不等于草稿永久保存 | 前端状态与浏览器；无密钥 |
| KM-05d 换轴二次确认与同任务竞态 | 是 | 是 | 已确认 | [S·store.tsx](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/app/store.tsx) · [M·store.tsx](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/app/store.tsx) | 两树有提案确认和预算变化清理；同任务连续派发反例属 D，未在 S 复现 | 模拟提案离线；D 注入脚本另备 |

#### 知识检索、计价与发布

| ID 与主张摘要 | E19@8e18ea0 是否包含 | main@af094ec 是否包含 | 账本 | 公开固定提交证据 | 判定及外部证据 | 复现条件 |
| --- | --- | --- | --- | --- | --- | --- |
| KM-06a 混合知识检索与完整型号门控 | 是 | 是 | 已确认 | [S·knowledge.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/knowledge.py) · [M·knowledge.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/knowledge.py) | 词法、别名与向量融合，完整型号门控与出处回查；不证明重排成功 | 词卡离线；真向量需密钥 |
| KM-06b 60 题独立留出与配对消融 | 否 | 否 | 已确认 | [S·knowledge_eval.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/knowledge_eval.py) · [M·README.md](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/knowledge/README.md) | S/M 有检索与评测器，不等于独立留出题、标签和 B 消融原件 | 独立题集、词卡、云密钥 |
| KM-06c 向量启动与稳态检索的 2×2 归因 | 否 | 否 | 已确认 | [S·retrieval.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/retrieval.py) · [M·retrieval.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/retrieval.py) | S/M 均有池与分批实现，S 已改 TaskGroup；I 的因子矩阵和测量不在两树 | 冷盘、仪器脚本、词卡、向量密钥 |
| KM-06d 词卡状态与挂载期布局稳定性 | 是 | 否 | 已确认 | [S·knowledgeState.ts](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/features/voice/knowledgeState.ts) · [S·E21](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E21/REPORT.md) | S 有独立词卡去重、关闭和挂载稳定性检查；M 模拟出处节点不等价 | 样例、Chrome；模拟免密 |
| KM-06e E20 冻结复测与分项判定 | 否 | 否 | 已确认★ | [F·recall.py](https://github.com/Josepheeeee/keymind-site/blob/418eb589365a54a79b7e4a079e7e42bae4bf8996/backend/experimental_v3/recall.py) · [S·recall.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/experimental_v3/recall.py) · [S·E20](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E20/REPORT.md) | S 有 E20 文档和入口；冻结 F 与 S 的召回实现不同，G 复测不能换 SHA | 冻结 F、V3 库、盲测集、模型密钥 |
| KM-07a 整数分计价与整包取整 | 是 | 是 | 已确认 | [S·catalog.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/domain/catalog.py) · [M·catalog.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/domain/catalog.py) | 整数分、整包、预算、换款差价；仅样例计价 | JS ＋ seed 样例库；无密钥 |
| KM-07b 不可变快照与原子回退 | 是 | 是 | 已确认 | [S·release.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/release.py) · [M·release.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/release.py) | 冻结校验、只读快照和指针回退；未切线上环境 | 临时夹具免密；正式需冻结证据 |
| KM-07c 读写目录与进程权限隔离 | 是 | 否 | 已确认 | [S·keymind.service](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/deploy/systemd/keymind.service) · [M·store.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/store.py) · [D·keymind.service](https://github.com/Josepheeeee/keymind-site/blob/2122194f280e0d02a9bd8086911f0aa6e7ac5931/deploy/systemd/keymind.service) | S/D 有 systemd 限写；M 只有应用读写分离，不能证明主机权限 | 模板免密；生效需授权主机 |

#### 采集、媒体、测试与部署

| ID 与主张摘要 | E19@8e18ea0 是否包含 | main@af094ec 是否包含 | 账本 | 公开固定提交证据 | 判定及外部证据 | 复现条件 |
| --- | --- | --- | --- | --- | --- | --- |
| KM-08a 离线视频处理管线 | 否 | 否 | 已确认 | [P·asr.py](https://github.com/Josepheeeee/keymind-site/blob/79f585e7a2feac4ec3a583890f0d04d794d9cba1/pipelines/video_intake/asr.py) · [P·ocr.py](https://github.com/Josepheeeee/keymind-site/blob/79f585e7a2feac4ec3a583890f0d04d794d9cba1/pipelines/video_intake/ocr.py) · [S·audio.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/pipelines/video_intake/audio.py) | 完整 FunASR 选项见 P；S/M 旧管线有 FFmpeg、VAD、SenseVoice、OCR，非 P | 素材、工具、本地模型；云转写另需密钥 |
| KM-08b V3 实验台账与录音覆盖 | 否 | 否 | 已确认 | [S·catalog_v3_adapter.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/catalog_v3_adapter.py) · [S·audio_keystroke_audit.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/experimental_v3/audio_keystroke_audit.py) | S 有适配与审计工具，真实库和 WAV 在服务器；不随源码发布 | 只读 SSH 授权、库和媒体；无需模型密钥 |
| KM-08c 浏览器 3D 影棚与按需加载 | 是 | 否 | 已确认 | [S·scene.ts](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/features/keyboard3d/scene.ts) · [S·ProductArt.tsx](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/features/catalog/ProductArt.tsx) | S 有模型、灯光、封面和按需场景；未计真实首个交互帧 | Three.js、浏览器、模型；真封面需媒体 |
| KM-08d 全站互斥试听 | 是 | 否 | 已确认 | [S·keystrokeAudio.ts](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/frontend/src/features/compare/keystrokeAudio.ts) · [M·playback.ts](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/frontend/src/features/compare/playback.ts) | M 有基础互斥；S 新增 V3 按版本选段及单键互停 | 离线播放器测试；真播需 V3 媒体 |
| KM-09a 无模型密钥回归与手动云端冒烟 | 是 | 是 | 已确认 | [S·ci.yml](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/.github/workflows/ci.yml) · [M·ci.yml](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/.github/workflows/ci.yml) | 常规离线门禁、手动真模型冒烟；本轮查到的是 push，不是冒烟 | 公开记录可查；live/cloud 需相应密钥 |
| KM-09b 双视口浏览器回归 | 是 | 否 | 已确认 | [S·test_browser.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/test_browser.py) · [S·test_browser_v3.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/test_browser_v3.py) · [M·test_browser.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_browser.py) | S 有样例双视口和 V3 专项入口；M 仅有样例双视口 | 构建、Chrome、样例；V3 另需库和媒体 |
| KM-09c Ubuntu 部署包与单进程约束 | 是 | 否 | 已确认 | [S·README.md](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/deploy/README.md) · [D·verify_release.py](https://github.com/Josepheeeee/keymind-site/blob/2122194f280e0d02a9bd8086911f0aa6e7ac5931/deploy/scripts/verify_release.py) | S/D 有归档脚本、单进程模板与验收工具，未部署；M 缺部署包 | 模板离线；实机需 Ubuntu 与授权 |

#### 风险主张及禁止外推项

| ID 与主张摘要 | E19@8e18ea0 是否包含 | main@af094ec 是否包含 | 账本 | 公开固定提交证据 | 判定及外部证据 | 复现条件 |
| --- | --- | --- | --- | --- | --- | --- |
| KM-R01 多 Agent 编排开销与护栏实测 | 否 | 否 | 已确认★ | [S·test_agents.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/test_agents.py) · [M·test_agents.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/test_agents.py) | 两树有编排/护栏测试，无 C 的完整对照原件；不可跨基线引用收益 | 题集、日志、模型密钥 |
| KM-R02 真人语音长时稳定性 | 否 | 否 | 待确认 | [S·zipformer.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/zipformer.py) · [M·zipformer.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/infrastructure/zipformer.py) | 真人长时未测；M 与 S 的字节上限不同，不能拿预检代替真人分位数 | 真人、设备、同意、识别服务 |
| KM-R03 独立检索、语义与整答分层审计 | 否 | 否 | 已确认★ | [M·README.md](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/knowledge/README.md) · [S·E19](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md) | M/S 有知识入口，S 有语义实验；独立留出及整答审计在 B/F | 留出集、标注、轨迹、模型密钥 |
| KM-R04 真实向量与重排的商品泛化收益 | 否 | 否 | 不采用 | [S·E20](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E20/REPORT.md) · [S·eval_recall.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/experimental_v3/eval_recall.py) | S 有 E20 评测；真实向量/重排增益未成立，回退不算成功 | 冻结库、G 日志、服务密钥 |
| KM-R05 公开版本与分支可复核范围 | 否 | 否 | 已确认★ | [S·tree](https://github.com/Josepheeeee/keymind-site/tree/8e18ea01caf3f7639a8044f12d678f6c74833f09) · [M·tree](https://github.com/Josepheeeee/keymind-site/tree/af094ec6fa1cac1f74405e6f5eb79cb70a776055) · [P·tree](https://github.com/Josepheeeee/keymind-site/tree/79f585e7a2feac4ec3a583890f0d04d794d9cba1) · [D·tree](https://github.com/Josepheeeee/keymind-site/tree/2122194f280e0d02a9bd8086911f0aa6e7ac5931) | 多分支映射是外部 A 审计；不能由任一仓库树单独覆盖 | Git、匿名 HTTP、CI 读取权限 |
| KM-R06 公开运营与正式核价 | 否 | 否 | 不采用 | [S·TASKS.md](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/TASKS.md) · [M·release.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/release.py) | 任务和门禁不是正式核价、上线或运营证据；实库仍有未知价 | 正式同版核价、授权及运营证据 |
| KM-R07 多实例与生产容量 | 否 | 否 | 不采用 | [S·keymind.service](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/deploy/systemd/keymind.service) · [M·orchestrator.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/orchestrator.py) | 进程内状态和单 worker 模板是限制，非生产多实例容量证明 | 独立压测环境与多实例观测 |
| KM-R08 完全消除幻觉或语义误判 | 否 | 否 | 不采用 | [S·E19](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/docs/experiments/E19/REPORT.md) · [M·guard.py](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/backend/application/guard.py) | 护栏和报告是约束或反例，不支持完全消除误判 | 反例集、语义轨迹；真模型需密钥 |
| KM-R09 采集组件实际覆盖范围 | 否 | 否 | 待确认 | [P·asr.py](https://github.com/Josepheeeee/keymind-site/blob/79f585e7a2feac4ec3a583890f0d04d794d9cba1/pipelines/video_intake/asr.py) · [S·audio_keystroke_audit.py](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/experimental_v3/audio_keystroke_audit.py) | P 证明组件可用；没有逐素材执行链或原片终验，S 的绑定不补这一缺口 | 原片、时间线、日志、模型及人工 |

**同提交测试索引**：01–03、06 的接口、护栏、专家与检索参见 [后端确认跑](suites_backend_confirmation.log)；04–05 另见 [E19 回放](extra_recheck_e19.log)、[前端及状态](node_complete.log) 和 [双视口](browser_chrome_prepend.log)；07–09 参见 [定向套件](suites_targeted_seeded.log)、[合成音频](suites_audio_repaired.log)、本报告 J 及以下 CI 表。R 类只核对边界；P/D/F 引用仅作版本取证，未把 S 的测试转记给它们。

### GitHub Actions · 最近 10 次与目标 SHA

按 `gh run list` 返回顺序列出，时间为 UTC。[S 的 ci.yml](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/.github/workflows/ci.yml) 与 [M 的配置](https://github.com/Josepheeeee/keymind-site/blob/af094ec6fa1cac1f74405e6f5eb79cb70a776055/.github/workflows/ci.yml) 对应同一 blob。push 匹配 `main` 和 `codex/**`，PR 面向 main，另有手动触发。同一 workflow/ref 可取消进行中的运行；不能由配置反推某次取消的原因。常规任务检查格式并构建，执行 Node、后端、归档实验及 E18；Chrome 依赖前后端成功，调用 `backend.test_browser`，不直接跑 V3 实库入口或 E19 实验目录。云端冒烟只在手动选择非 none 模式并配置相应密钥时执行。CI 声明 Node 24、pnpm 11、Python 3.12，本地 Node 与之不同。

最近 10 次全部由 push 触发，7 次成功、3 次取消。节点写的是 job 结论，不是单条测试数。最后一行是按分支另查的 main 头，不计入前 10。

| 序 | 工作流 / 记录 | 创建时间 | 分支 | 提交 | 触发 | 结论 | 前端 / Node | Python | Chrome | 手动冒烟 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | [KeyMind CI](https://github.com/Josepheeeee/keymind-site/actions/runs/52215099768) | 2026-12-28T03:12:29Z | codex/e19-semantic-skydive | `8e18ea01caf3f7639a8044f12d678f6c74833f09` | push | success | success | success | success | skipped |
| 2 | [KeyMind CI](https://github.com/Josepheeeee/keymind-site/actions/runs/52055923176) | 2026-12-27T04:19:37Z | codex/e19-semantic-skydive | `ccec7ed72c683009ecf6fc2209246a68388427ca` | push | cancelled | success | success | cancelled | skipped |
| 3 | [KeyMind CI](https://github.com/Josepheeeee/keymind-site/actions/runs/51977548499) | 2026-12-26T16:46:16Z | codex/e19-semantic-skydive | `8fe1eb9afe6d27bbbe9993051641dd3dd1ea904d` | push | cancelled | success | success | cancelled | skipped |
| 4 | [KeyMind CI](https://github.com/Josepheeeee/keymind-site/actions/runs/51973986694) | 2026-12-26T16:16:49Z | codex/e19-semantic-skydive | `f8c854e849d1fdce278170882a021c22ca6061f5` | push | cancelled | success | success | cancelled | skipped |
| 5 | [KeyMind CI](https://github.com/Josepheeeee/keymind-site/actions/runs/51963782956) | 2026-12-26T14:50:39Z | codex/e19-semantic-skydive | `83e210b8b21ee5b392b11ba151aa0b82b185202f` | push | success | success | success | success | skipped |
| 6 | [KeyMind CI](https://github.com/Josepheeeee/keymind-site/actions/runs/51946790694) | 2026-12-26T12:19:58Z | codex/e19-semantic-skydive | `b2ac5d60351c8e7716beb69972a49904c251df46` | push | success | success | success | success | skipped |
| 7 | [KeyMind CI](https://github.com/Josepheeeee/keymind-site/actions/runs/51940149096) | 2026-12-26T11:18:45Z | codex/e19-semantic-skydive | `11aef4af5e834285ca5035e5db1fddfc3cb846e2` | push | success | success | success | success | skipped |
| 8 | [KeyMind CI](https://github.com/Josepheeeee/keymind-site/actions/runs/51907434300) | 2026-12-26T06:10:58Z | codex/voice-hud-recording | `d23a1e7c865364bea57bb930a7fb955d134930b3` | push | success | success | success | success | skipped |
| 9 | [KeyMind CI](https://github.com/Josepheeeee/keymind-site/actions/runs/51907425964) | 2026-12-26T06:10:53Z | codex/ecs-deploy-kit | `2122194f280e0d02a9bd8086911f0aa6e7ac5931` | push | success | success | success | success | skipped |
| 10 | [KeyMind CI](https://github.com/Josepheeeee/keymind-site/actions/runs/51893163859) | 2026-12-26T03:54:08Z | codex/voice-hud-recording | `38b539e8921acc753e912159d41af423e38bff02` | push | success | success | success | success | skipped |
| 另查 | [KeyMind CI](https://github.com/Josepheeeee/keymind-site/actions/runs/51818843041) | 2026-12-25T17:03:13Z | main | `af094ec6fa1cac1f74405e6f5eb79cb70a776055` | push | success | success | success | success | skipped |

S 头 [运行 52215099768](https://github.com/Josepheeeee/keymind-site/actions/runs/52215099768) 的 Node 离线、后端发现、归档实验、E18 及双视口步骤均为 success；手动冒烟 skipped。取消的运行中前后端成功、浏览器取消；未把它们算为全量通过。P 的 push 不匹配现有过滤器，分支查询无运行记录。未启动新 workflow。[原命令输出，省略标题](gh_run_list.log) · [前 10 次](runs.json) · [附加分支查询](ci_branches.json) · [逐 job / step](ci_jobs.json) · [命令与退出码](ci_commands.json)

### A · 简历替换模板（按本人交付声明）

> 独立开发 KeyMind 应用层，在公开提交 [main@af094ec](https://github.com/Josepheeeee/keymind-site/tree/af094ec6fa1cac1f74405e6f5eb79cb70a776055) 提供导购编排、工具护栏、整数分计价和快照回归入口；在未合入 main 的公开语义分支 [8e18ea0](https://github.com/Josepheeeee/keymind-site/tree/8e18ea01caf3f7639a8044f12d678f6c74833f09) 本机验证流式条件解析、语音命令防重放和双视口交互。V3 真实台账不随代码公开，项目未正式上线。

个人独立开发归属依据本人陈述；若只展示仓库可核事实，可将首句改成“实现 KeyMind 应用层”。

## J · 回归、价格、回退、部署与 V3

### J · 原样回归与依赖复测

以下均在 `wt-e19-aj` 的原始 E19 代码上运行。首轮保持借用的依赖、不预生成数据库。设置 `PYTHONUTF8=1`、`NO_PROXY=127.0.0.1,localhost`，关闭云端模型、写入留存及外部向量调用；临时文件与样例库通过本轮新建的隔离目录存放于 `suites_scratch`。测试使用模拟服务和本机回环，未改借用的依赖。各行有重叠，**不能相加**。时长为测试框架报告值，墙钟包含解释器启动、导入、退出等；时间受共享主机负载影响，不用于性能比较。

| 套件 / 条件 | 尝试 | 通过 | 失败 | 错误 | 跳过 | 框架秒 | 墙钟秒 | 退出 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [定向 · 未 seed](suites_targeted.log) | 32 | 31 | 0 | 1 | 0 | 54.1670 | 68.4996 | 1 |
| [定向 · seed 后](suites_targeted_seeded.log) | 32 | 32 | 0 | 0 | 0 | 135.5690 | 163.4963 | 0 |
| [Node · 既有联接](suites_node.log) | 138 | 136 | 2 | 0 | 0 | 4.3993 | 4.7922 | 1 |
| [后端发现 · 未 seed](suites_backend_initial.log) | 210 | 177 | 2 | 13 + 2 类级 | 18 | 253.3420 | 279.5203 | 1 |
| [后端发现 · 仅 seed](suites_backend.log) | 267 | 241 | 2 | 6 | 18 | 202.1150 | 278.0634 | 1 |
| [后端发现 · seed + Pillow](suites_backend_repaired.log) | 384 | 365 | 1 | 0 | 18 | 198.9020 | 246.6637 | 1 |
| [仅重跑超时用例 · 同进程重复](suites_timeout_retry.log) | 10 | 10 | 0 | 0 | 0 | 1.3770 | 9.6802 | 0 |
| [后端发现 · 同依赖确认跑](suites_backend_confirmation.log) | 384 | 366 | 0 | 0 | 18 | 112.4130 | 127.0734 | 0 |
| [音频附测 · 原依赖](suites_audio.log) | 1 | 0 | 0 | 1 | 0 | 0.0010 | 4.0366 | 1 |
| [音频附测 · 补 Pillow](suites_audio_repaired.log) | 7 | 7 | 0 | 0 | 0 | 1.4260 | 10.2144 | 0 |
| [归档 demo/experiments](suites_demo_experiments.log) | 2 | 2 | 0 | 0 | 0 | 0.0960 | 0.7409 | 0 |
| [归档 docs/experiments/E18](suites_e18.log) | 6 | 6 | 0 | 0 | 0 | 0.3300 | 2.1728 | 0 |

**复现与诊断。** `$Py` 指隔离检出的 `.venv\Scripts\python.exe`。原命令如下，补测的完整参数、起始时间和退出码见 [汇总](suites_summary.json)。

```powershell
& $Py -m unittest backend.test_catalog backend.test_release backend.test_deploy -v
node --test tests/*.test.js frontend/*.test.mjs
& $Py -m unittest discover -s backend -p "test_*.py" -v
```

- **样例库。** 首次定向失败点是 `backend/test_release.py:259` 的样例读取，并非部署模块缺失。首次发现有 9 次 SQLite 打开失败、6 次 PIL 导入失败。`Integration` 和 `PreviewAPI` 在 `setUpClass` 报错，不占 `Ran` 测试数；原始运行器的 `pass_estimate` 未排除类级错误，表与汇总以逐行 `ok` 复核结果为准。导入失败在 unittest 中只计一个失败测试位，不代表其内部用例已执行。按 CI 先执行 `& $Py -m backend.seed`（退出 0，墙钟 2.3897 秒），样例 SHA-256 为 `a8dd60388115ca36d9273c5eede1aff1531f41b780a72eeedcbde4b8c3542b04`，再重跑原命令。
- **Pillow。** 原虚拟环境未安装 PIL。按 `backend/requirements.txt` 只向产物目录 `suites_scratch/pinned` 安装 `pillow==13.0.0`，将该目录设为复测进程的 `PYTHONPATH`，不改原环境。两条媒体缓存用例独立复现时分别返回 500 而非 200、404；引入 Pillow 后均通过。音频附测只覆盖合成信号和测试工作簿，不是原视频抽听。[依赖记录](suites_dependencies.json) · [缓存对照](suites_cache_probe.json)
- **跳过。** 后端发现每轮因无本地冻结台账 `.local/experimental_v3/catalog_v3.db` 跳过 `LeakageTests` 15 项和 `RealCatalogTests` 3 项。远端聚合计数不能代替冻结数据回归。
- **Node。** 原联接缺少 `three`，`keyboard3d.test.mjs` 与 `keyboard3d_perf.test.mjs` 均在导入阶段报 `ERR_MODULE_NOT_FOUND`，这两个失败位是文件而非内部断言；独立诊断尝试 2、通过 0、失败 2、跳过 0，墙钟 1.64 秒，退出 1。隔离副本复测与此首跑分开记录。[诊断](suites_node_diagnostic.json)
- **浏览器入口。** 专门以 unittest 加载 `backend.test_browser`、`backend.test_browser_v3` 得到 `Ran 0`、退出 5（墙钟 4.6587 秒），两者均由 `__main__` 启动。默认虚拟环境导入 Playwright 失败；在 `PYTHONPATH` 前置指定系统 Python312 的 `Lib\site-packages` 后，`playwright.sync_api` 导入成功，版本 1.65.2。discover 不包含浏览器 E2E，也不能证明真机 3D 首帧或真人时延。[入口探针](suites_browser_probe.json)

- **语义超时波动。** 补齐 Pillow 后第一次完整发现仅 `test_hard_timeout_keeps_validated_lines_and_closes_stream` 失败，定位 `backend/test_semantic_preview.py:877` 的超时后筛选条件断言；该测试在模拟心跳流中设置 60 ms 超时。原代码、同依赖下单项连跑 10 次均通过。随后仅再做一次全套确认，已执行项均通过，仍保留首次失败和全部跳过。本次不能确定失败根因，不能据此宣称超时逻辑绝对稳定。[单项复测](suites_timeout_retry.json) · [确认跑](suites_confirmation.json)

### J · Node 依赖恢复与浏览器实跑

为避免改动既有联接，从同一 SHA 导出跟踪文件到本目录的临时副本。借用已有依赖；仅将缺失的 `three@0.188.0`、对应类型及依赖解入副本，8 个包均按 `pnpm-lock.yaml` 的 SHA-512 校验。没有改动原依赖或源码。Node 各轮使用相同入口；测试文件导入失败时只占一个失败位，因此发现总数不同。

| 运行 / 脱敏日志 | 尝试 | 通过 | 失败 | 跳过 | 框架秒 | 墙钟秒 | 退出 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [补 Three，首个导出副本](browser_node_retest.log) | 183 | 181 | 2 | 0 | 6.2905 | 7.4775 | 1 |
| [补测试相对文件，依赖不完整](node_missing_transitive.log) | 173 | 172 | 1 | 0 | 4.3161 | 4.7172 | 1 |
| [完整测试输入及依赖复测](node_complete.log) | 185 | 185 | 0 | 0 | 5.5401 | 5.887 | 0 |
| [Chrome · 视口为单位](browser_chrome_prepend.log) | 2 | 2 | 0 | 0 | — | 290.289 | 0 |

- 第一个导出副本缺 `learn/progress.js` 和 `docs/archive/键音播放器.js`，进度文件及目录页面测试失败。第二个副本补齐相对引用，但 `frontend/services.test.mjs` 仍以文件级错误退出；补接间接依赖后 `node --test tests/*.test.js frontend/*.test.mjs` 全部 185 项通过。未把中间失败归因于产品逻辑。[中间轮](node_missing_transitive.json) · [最终轮](node_complete.json) · [复测驱动](node_recheck.py)
- 构建实际执行 `node node_modules/typescript/bin/tsc --noEmit`（32.9125 秒）、Vite CLI `build`（22.9101 秒），均退出 0。首次准备副本按字节核对 `backend/test_browser.py` 时遇到 CRLF/LF 差异；确认归一后相同才继续。Playwright 在原 venv 导入失败，前置 `C:\Users\33969\AppData\Local\Programs\Python\Python312\Lib\site-packages` 后为 1.65.2。单独运行 `& $Py -m backend.test_browser`，回环 mock_site 与独立 headless Chrome 按 1440、390 顺序通过，两宽度的词卡上下位移日志均为 0.00 px。只启动并清理了本次测试自己的进程，未操作常驻服务。
- 样例库与价格测量同摘要。保存 38 个测试截图，[桌面目录](browser_work/.local/ui/1440-catalog.png) · [手机对比](browser_work/.local/ui/390-compare.png)。此处为脚本断言结果，不是 V3 原始媒体实机或真人语音结果。[构建、探针及 Chrome 原始记录](browser_results.json) · [驱动](browser_runner.py) · [构建日志](browser_vite.log)

### J · 扩展回归与 E19 实验目录

这些是指定套件之外的补测，不合并分母。用 `git archive` 从指定 HEAD 导出相关已跟踪文件至本报告目录下的独立临时子目录，排除本机配置；测试进程使用环境变量白名单，Python 和 Node 对外连接设拦截，保留本机回环。E19 命令覆盖 `test_e19.py` 和 `test_stream.py`，含离线回放与模拟 HTTP 流，不是在线模型指标。

|命令或运行阶段|执行|通过|失败 / 错误|跳过|墙钟秒|退出|
|---|---:|---:|---:|---:|---:|---:|
|[E19 初轮](extra_e19.log) · `python -m unittest discover -s docs/experiments/E19 -v`|40|39|1|0|24.183|1|
|[归档示例 · 预加载失败](extra_legacy_examples.log) · `node --test docs/archive/technical-legacy/examples/*.test.js`|—|—|—|—|0.270|1|
|[Demo 评测](extra_demo_eval.log) · `python -m unittest discover -s demo/evaluation -v`|4|4|0|0|0.645|0|
|[Demo Python](extra_demo_python.log) · `python -m unittest discover -s demo/tests -v`|40|39|0|1|4.060|0|
|[Demo Node · 预加载失败](extra_demo_node.log) · `node --test demo/tests/*.test.js`|—|—|—|—|0.300|1|
|[采集 · 初轮](extra_intake_v2.log) · `python -m unittest discover -s pipelines/video_intake -v`|95|88|5|2|27.273|1|
|[采集 · 仅补依赖](extra_intake_v2_retry.log) · `python -m unittest discover -s pipelines/video_intake -v`|95|89|4|2|23.972|1|
|[E19 复测](extra_recheck_e19.log) · `python -m unittest discover -s docs/experiments/E19 -v`|40|40|0|0|20.823|0|
|[归档示例 · 修正路径](extra_recheck_legacy_examples.log) · `node --test docs/archive/technical-legacy/examples/*.test.js`|35|35|0|0|1.021|0|
|[Demo Node · 修正路径](extra_recheck_demo_node.log) · `node --test demo/tests/*.test.js`|76|76|0|0|2.508|0|
|[采集 · 修正路径，未补依赖](extra_recheck_intake_v2.log) · `python -m unittest discover -s pipelines/video_intake -v`|95|90|3|2|17.164|1|
|[采集 · 路径与依赖同时补齐](intake_direct_v2.log) · 同一 discover 命令|95|93|0|2|17.093|0|

- **E19：初跑未全过，原样复跑通过。** 共 `test_e19` 32 项、`test_stream` 8 项。初轮仅 `test_single_category_scale_and_synthetic_recall` 在 `docs/experiments/E19/test_e19.py:495` 的 `sample.retrievalMs < 50` 断言失败；初轮脱敏日志未保存具体毫秒数，不倒推，不据复跑宣称时限稳定。两个测试文件在 main@af094ec 不存在。
- **Node：修复驱动路径，不修改项目。** 开始时 Windows 反斜杠被 `NODE_OPTIONS` 转义，导致离线预加载模块找不到，两个 Node 进程未产出用例计数。用 `node -e "void 0"` 重现，预加载路径改用正斜杠后退出由 1 变 0。旧轮不完整归档曾引发 2 项失败，本轮直接包括 `drafts/voice-preview.js` 和 API 设计文档；对照旧轮完整复测同为 35/35。Demo evaluation、Demo Python 和 Demo Node 通过与跳过数均同上一轮；Python 跳过的是未提供合成语音样本目录。
- **采集管线：保留环境失败。** 首轮 4 项涉及 Node 子进程，另 1 项缺 `imageio_ffmpeg`；首次仅补临时依赖仍有 4 项报错。修正预加载路径后原环境出现 2 项 `source.py:297` 保存时 `Path.replace` 异常（日志未留具体异常码，根因未定），另有 1 项依赖仍缺。修正路径后临时装包遇到一次 `ReadTimeoutError`（pip 退出 2），延长下载超时后重试；首次安装仅写独立临时目录、未修改共享 venv。限时重试仍超时（pip 再次退出 2），未启动新的测试进程。**该阶段末次实跑为 90 通过、3 错误、2 因缺本机视频原料跳过；上轮补依赖为 93 通过、2 跳过。** 该阶段尚未在同一轮同时满足路径和依赖条件，不能判定为代码回归。
- 命令中 `python` 指本轮检出的 `.venv\Scripts\python.exe`；表列秒数为子进程墙钟，框架计时与实际命令、退出码、旧轮 JSON 指纹、归档与套件日志路径见 [首轮](extra_results.json)、[路径修正复测](extra_rechecks.json)、[采集管线 pip 限时重试](extra_intake_final.json)。以上重试均不覆盖初轮记录。

**采集最终复核**：针对上述 pip 读取超时，通过 PyPI 的版本元数据下载 `imageio-ffmpeg 0.8.2` Windows wheel，按发布摘要校验 SHA-256，仅解入隔离临时目录；同时使用已修正的离线预加载路径。最终 **95 项、93 通过、0 失败或错误、2 跳过**，框架 15.636 秒，墙钟 17.093 秒，退出 0，与上轮补齐环境后的通过及跳过数相同。先前 Path.replace 异常未复现，根因未定。[驱动](intake_direct.py) · [摘要和命令](intake_direct.json) · [最终日志](intake_direct_v2.log)

### J · 独立价格复算（PRD V02）

**公共口径 39,720/39,720 项断言通过，E19 补充检查 8/8 通过。** 这是样例核算的断言数，不是 SKU 数、成交笔数或自动化套件用例数。重用并审阅上轮驱动，保留公共断言不变。因纯检出起始没有样例库，运行 `backend.seed.seed()` 时仅将 `seed.LOCAL` 重定向到本目录的 `price_scratch/.local/`，新建 `sample.db`；既未修改检出，也未取主工作区数据库。以只读 SQLite 和 Node 读取原始数据，独立计算后与实际 `Version.quote`、`CatalogQueryUseCase`、换款摘要及前端格式化函数比较。

样例修订 `sample-e23c5581e966`：键盘 1,000、键帽 3、轴体 3；1,006 条均为模拟记录，`website` 是样例标记，**不等于核实过品牌官网**。库 SHA-256：`a8dd60388115ca36d9273c5eede1aff1531f41b780a72eeedcbde4b8c3542b04`，审计前后及与上一轮一致。

|检查|通过 / 检查|核对依据与实测|
|---|---:|---|
|编号、修订及库完整性|6 / 6|键盘 ID 与 JS 对齐，报价和后端读库 ID 无遗漏，复核修订与库摘要。|
|元转分、单价及来源|1,000 / 1,000；1,006 / 1,006|对 JS 价格用十进制乘 100 校验无零头，严格比较分值类型；核对报价来源、小计和核验日期。|
|静态预算、服务端边界、整库查询|358 / 358；5,105 / 5,105；5 / 5|静态按元检查完整结果集；按分核对上限低 1 分、相等、高 1 分及闭区间、下限。键盘上限 49,999 分返回 619 款，不含 K04；50,000 分返回 620 款，含 K04。|
|整包向上取整|30,000 / 30,000|逐款枚举 1–10,000 颗，用 `divmod` 的商加非零余数标记。87 颗时 S01 为 9×3,000=27,000 分、S02 为 3×7,000=21,000 分、S03 为 2×9,000=18,000 分；上限 23,000 分时只入选 S02、S03。|
|对比与换款|2,018 / 2,018；2 / 2|同类循环配对及指定案例双向核对 ID、小计和绝对差。K01→K546 新减旧 −22,000 分，K01→K04 为 +10,100 分，只有降价时摘要说“可省”；不能据此宣称真实节省。|
|未知与缺价|2 / 2 组；206 / 206|前端静音缺失标“未知”、价格缺失标“待核价”；103 条静音未知的键盘，硬要求为真或为假均不放行。|
|可控报价反例及正例|12 / 12|官网 49,901 分优先于旗舰店 47,903 分，仅确认官网无报价才切换；缺价、过期、未核验、重复官网价、布尔值、非整数分及非正数等不进入正式推荐。|

新增检查单列：在 E19 样例查询层实跑 `price_desc`，按三类完整序列对账，并检查同价稳定、缺价靠后、正式推荐和预算排除缺价，共 6 项；另对照手列的键帽价格与轴体包规和价格 2 项。这里不外推到真实 V3 目录的价格准确性。驱动注释编码修正后再次运行，脚本语法树相同，分组结果和数据库散列一致；未重复累计断言。

### J · 隔离发布门禁与回退（PRD V09）

**规定异常应拦 4，实拦 4；另测混入虚构商品，1/1 被拦。** 使用 `backend.test_release.Release` 构造键盘、键帽、轴体各一个和占位媒体，调用实际 `backend.release`；不连接线上服务。先成功构建并切至 old，逐项注入故障。判定拦截须同时满足预期报错、指针字节未变、旧库可读且与初值一致、维护锁释放；构建失败还要求目标目录不存在。

|注入|阶段|观察|
|---|---|---|
|清空 K 报价|build|K 官方价缺失或未确认官网无价；拒绝建库。|
|K 录音绑定改成 C|build|K recording 缺失、错版或未核验；拒绝建库。|
|改写 new 报告中的数据库摘要|switch|快照校验失败；未切换。|
|仅在 `new.json → current.json` 原子替换时抛出 OSError|switch|确认命中已写好的 new 指针，未覆盖 old；是模拟 I/O 故障，不是断电实验。|
|附加：将 K 标为虚构|build|K 虚构样本或未确认真实性；拒绝建库。|

每轮先成功切到 new 并读回新名称，再从启动 `python -m backend.release rollback` 前计到父进程 `store.snapshot()` 读回 old 且完成核对：当前/前任指针、修订、商品 ID、名称、报价、知识片段 ID 和数据库 SHA-256。**10/10 次通过，中位 973.197 ms，范围 499.330–1,383.735 ms**。CLI 子进程段中位 960.615 ms，读验段中位 13.752 ms（独立中位数不可相加）。不含前置切换、服务重启或 HTTP 恢复，不是生产 RTO。测试临时目录已清理，未更改真实发布指针。上轮中位 552.357 ms，两个版本的 `backend/release.py` 摘要一致，两次主机负载未控制，不能归因于代码性能变化。

复现：在本次检出根目录、`$out` 设为本报告目录时执行 `& .venv\Scripts\python.exe -B "$out\price_audit.py"` 和 `& .venv\Scripts\python.exe -B "$out\release_audit.py"`，本轮均退出 0。原始结果见 [价格](price_audit.json)、[回退逐次记录](release_audit.json)、[命令与退出码](price_release_runs.json)、[两轮对照](price_release_comparison.json)、[原驱动及上轮结果指纹](price_release_sources.json)。未使用外部报价、真实录音或正式首发清单。

### J · 部署清单：停止候选打包

按 `deploy/README.md` 第 1 节逐字面、区分大小写递归扫描 `backend/presentation` 与 `frontend/src`，并用 Git 对象独立复核。E19 工作目录与提交命中一致：扫描 66 个文件，**12 个文件、14 行**包含 `TEMP_TEST_ONLY`（后端 2 文件 / 3 行，前端 10 文件 / 11 行）；main 对照为 35 文件、零命中，但该版也没有 `deploy/README.md`、`test_deploy.py`，不能据此推断可发布。除回听路由、徽章和抽屉外，`hasAudio` 临时筛选也有标记。逐文件行号与摘要见 [部署扫描](deploy_scan.json)。

| 手册第 6 节清单 | 本轮记录 |
|---|---|
| 移除临时回听、关留存、直连和反代均 404 | **不通过**。`api.py:310` 仍按 traces 注册，`voice_review_temp.py` 和前端 `voice-review` 均在。模板 `KEYMIND_VOICE_LOG=0` 与 Nginx 拒绝 dev 路由不能代替源码清理及双端实测。 |
| 回环 + HTTPS 核验版本、缓存、正式目录及首页 | **只测离线实现**。定向复测含 20 项部署用例，覆盖 Bash 语法与 dry-run、单 worker、模板和假回环的 `verify_release.py`，未在真实服务执行放行核验。 |
| 外部验收机 TLS、POST、SSE、WS、媒体 206 | **未验收**。本地模拟与静态配置不能证明外网路径。 |
| V01–V10 人工复核、记录回退目标并获发布授权 | **未完成**。未在隔离 Ubuntu 主机安装，未打候选包、上传、切换线上指针或重启。 |

[上轮日志复核](suites_baseline.json) · [运行脚本](suites_run.py) · [原始套件记录](suites_results.json) · [定向复测](suites_retry.json) · [隔离依赖复测](suites_repaired.json) · [部署复核脚本](deploy_scan.py)

标记位置如下；只记录指定两个目录，不把测试脚本自身的注释并入。

| 相对路径 | 命中行号 |
| --- | --- |
| `backend/presentation/api.py` | 50、310 |
| `backend/presentation/voice_review_temp.py` | 1 |
| `frontend/src/app/AppShell.tsx` | 12、90 |
| `frontend/src/features/catalog/ActiveFilterChips.tsx` | 6 |
| `frontend/src/features/catalog/FilterRail.tsx` | 58 |
| `frontend/src/features/catalog/formatters.ts` | 54 |
| `frontend/src/features/catalog/types.ts` | 20 |
| `frontend/src/features/compare/composer.css` | 306 |
| `frontend/src/features/voice/VoiceHud.tsx` | 116 |
| `frontend/src/features/voice-review/voice-review.css` | 1 |
| `frontend/src/features/voice-review/voiceReviewApi.ts` | 1 |
| `frontend/src/features/voice-review/VoiceReviewDrawer.tsx` | 1 |

### J · V3 实验台账与音频覆盖（KM-08b）

**按版本计，153 / 1,129 = 13.55% 有音频绑定。** 这是预览数据覆盖率，不是原片归属正确率，也不是线上使用量。2026-12-28 09:53:37–09:53:41 UTC 只读检查了 `aliyun:/opt/keymind/v3data`。

| 口径 | 本轮实测 |
|---|---|
| 目录和覆盖 | 184 个独立键盘型号，1,129 个独立版本，孤立版本 0。以 `audio_clips_json` 非空数组计，覆盖 93 型号下的 153 个版本，另 976 个版本无绑定。 |
| 音频完整性 | 436 条绑定、436 个唯一路径、436 个独立摘要、磁盘中 436 个 WAV。未引用、缺失、跨版共用路径或摘要均为 0。436/436 文件存在、SHA-256 匹配、WAV 头可读、声道和采样率匹配、帧数为正、帧数据字节数完整、时长与声明相差不超过 1 ms。 |
| 版本归属 | 377 条 `single_switch`、59 条 `anchored`。436 条均有归属轴名，均无单独的片段版号，依赖台账行绑定。独立复算 E19 的归属冲突和轴名归一规则，436/436 内部一致，覆盖 153 版。**全部 `needs_attribution=false`，但也全部 `version_verified=false`**。内部一致不代表人工复核通过。 |
| 价格 | 541 版 `video_estimate`（541 个下界、491 个上界）；588 版 `unknown`，上下界均无值。未见官网核价类别，不构成正式发布证据。 |
| 媒体 | `media/manifest.json` 下 547 个条目覆盖 184 型号，默认项 184 个，状态 `missing` 356 个、`needs_review` 191 个。547 个条目均有 `appearance_3d`；这不等于 547 个已验收实拍。191 次选中照片引用指向 188 个文件，547 次影棚引用指向 319 个文件，无引用缺失；共 507 个 WebP，内容摘要均与文件名匹配。 |

**与上一轮的差异。** 重新读取 `20261228-swarm/lane1_AJ/v3_audit.json` 并逐项比较，原有目录计数、价格、媒体统计、数据库和清单指纹、WAV 路径与摘要索引均相同。相对 main，E19 新增 [V3 适配器](https://github.com/Josepheeeee/keymind-site/blob/8e18ea01caf3f7639a8044f12d678f6c74833f09/backend/infrastructure/catalog_v3_adapter.py#L51-L90)、`audio_keystroke_audit.py`、`test_audio_audit_v3.py` 和 `test_browser_v3.py`。本轮加验了完整帧数据长度与版本行归属规则，未运行线上适配器。

**缺项。** 本机未发现 `E:\keymind_intake_v3\derived` 或隔离检出的 `.local/experimental_v3/catalog_v3.db`。逐段键音声学分析需要派生 WAV 和配套库；判断解说混入、ASR/VAD/OCR、FFmpeg 切点和同款异轴错绑还需原视频片段、时间线与人工复核，不能仅凭派生切片定论。原片抽验未做，错绑率不可计算。真实媒体的 3D 首帧、失败回退、多处试听互斥不在本次文件核验内。

**复核。** 在隔离检出根目录执行 `& .venv\Scripts\python.exe -B "$out\v3_audit.py"`（`$out` 指本报告目录），退出 0。脚本复用并扩展上轮审计逻辑，经 `ssh -o BatchMode=yes -o ConnectTimeout=15 -o UpdateHostKeys=no -o StrictHostKeyChecking=yes aliyun "python3 -I -B -"` 传入只读程序，远端退出 0。SQLite 设为 `mode=ro&immutable=1`、`query_only=ON`、内存临时表；前后无 WAL/SHM/回滚日志，库与清单的大小、修改时间和摘要未变。不写远程文件、不访问服务、不复制原片或数据库。SQL 和原始聚合见 [v3_audit.py](v3_audit.py)、[v3_audit.json](v3_audit.json)。

- `catalog_v3.db` SHA-256：`35dd6b9ae228ac086bb0de9d803862fa0697da50723242779de43fb0c778a774`
- `media/manifest.json` SHA-256：`19623c8e637b778a9fccacf473d89af30f349c7f7deb02b8fa6c4deda71e89b0`

[两轮对照](comparison.json) 中 `counts` 全对象比较为 false，仅因为新增 `keyboard_models` 和 `keyboard_versions` 两个统计键；逐个核对上轮已有计数均相等（`prior_count_fields=true`）。数据库和清单校验的是同一份服务器数据；本轮未读取主工作区业务数据库。

### J · 简历替换模板（保留未测项）

> 在本机样例库独立复核整数分计价、整包取整及预算边界；隔离演练缺价、错版、摘要不符、原子替换失败，4/4 均被阻断，10 次回退并读验旧版均成功，中位耗时 973.197 ms。只读核对 V3 实验库，1,129 个版本中 153 个绑定 436 段 WAV，文件完整性校验全部通过；价格仅为视频参考价或未知，未正式上线。

原模板的“抽验同版实录、错绑数”不能用文件校验代填。此次没有原片人工抽检分母，**错绑数和错绑率均未知**。不使用预览目录数量作为正式核价 SKU 或运营指标。

## 复核入口、仍未验证与回退

- 分支与链接证据：[环境与 Git 采集](audit_base.py)、[远端与 CLI 审计](ci_audit.py)、[对照计算](comparison.py)；独立实验：[价格脚本](price_audit.py)、[门禁脚本](release_audit.py)、[V3 只读脚本](v3_audit.py)。[报告生成器](build_report.py) 只从已保存的结果汇编，不能代替执行测试。
- 未取得本地冻结 V3 库、原视频及派生目录、正式 `.local/intake/frozen.json`；不运行依赖这些输入的真库浏览器、声学工作簿、逐段原片审核、真实 3D 首帧计时与回退验收。未做真人长录、生产压测、真模型冒烟、Ubuntu 实机安装或公网验收。
- 证据仅限列出的版本和观测时点。服务器只读，未改指针；未 commit、merge、push 或触发发布，主工作区原有文档不需要还原。**撤销本轮产物只需移除或归档本报告所在的 lane1_AJ 目录**，勿删除共享的 `.venv`、`frontend/node_modules` 或上轮证据。保留的 `browser_work` 是独立构建副本，不是部署包。
- 复查时先固定相同 SHA 和依赖，`$out` 指向本报告目录，`$Py` 指向隔离 Python。测试重做宜另建输出目录，避免覆盖原始记录；命令和环境差异在各节的 JSON 中。可先核对 [校验结果](validation.json) 和 [SHA-256 清单](SHA256SUMS.txt)。

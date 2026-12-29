# KeyMind E19 定向重跑｜语音竞态、实时词卡与真人测试准备

**2026-12-28 基线（`8e18ea0`） · 2026-12-29 修复后复测（`24487e8` + `9df5d9a`） · 仅本机审计，未发布**

## 修复后复测对照（`8e18ea0 → 24487e8`）

针对基线发现的两项 P0 前端竞态缺陷（D3 否定改口误播 `3/10`、D4 换轴确认同任务重复写入 `4/4` 与过期接受 `6/8`），提交 `24487e8` 在 `frontend/src/voice.ts` 增加否定指令前置/后置守卫与在途区间重写校验，并在 `frontend/src/app/store.tsx` 串行化换轴提议确认回调与任务/版本身份核验，新增 `frontend/store_races.test.mjs`（14 项专项回归）：

| 竞态指标 | 修复前（`8e18ea0`） | 修复后（`24487e8` + `9df5d9a`） | 验证证据 |
| --- | --- | --- | --- |
| D3 否定改口误播（“别听/不要对比”等） | **3/10**（Node 与双视口 Chrome 均复现） | **0 误播**（前置“别”、后接叫停、否定句肯定子串与在途目标重写均拦截，下一段仍可合法播放） | `frontend/store_races.test.mjs`（D3 5 项）+ `frontend/voice.test.mjs` |
| D4 同任务换轴重复确认写入 | **4/4**（压力路径复现） | **0/4**（同任务连续确认仅应用一次，旧提议按钮失效） | `frontend/store_races.test.mjs`（D4 9 项） |
| D4 变更条件/移除原款/换位/拒绝后过期确认 | **6/8**（压力路径复现） | **0/8**（提交前复核原款编号、价差、位置与轮次状态） | `frontend/store_races.test.mjs` |
| 双视口 Chrome 回归与实时词卡漂移 | 1440 / 390 通过，漂移 `0.00 px` | `test_browser`（1440/390 词卡最大位移 `0.00 px`）与 `test_browser_v3`（1440/390 零控制台错误）均通过 | 独立离线终验 |
| 真人麦克风改口延迟与外部试用（E-live / K） | 未测 | **仍未测**（需后续真人采样与受控外部试用） | 严格保留边界 |

> 以下为 `8e18ea0` 基线完整 D/E 原始审计记录（截图链接已指向本目录 `screenshots/`）。

## 基线结论与优先级（`8e18ea0`）

1. **应先修复否定改口后的误播。** 临时转写已经从“听一下第二个键盘的声音”变成“别听一下第二个键盘的声音”，肯定响应却在否定定稿前触发 K02。Node 和桌面、手机 Chrome 都复现；全部否定排列中误播 **3/10**，集中于同一种时序。不能把字幕替换成功等同于旧动作失效。
2. **换轴确认仍有重复写入与过期接受窗口。** 常规调度未观察到重复写入或过期接受；保留旧回调、同一 JavaScript 任务内连续操作时，重复 **4/4**、过期接受 **6/8**。这是程序化压力路径，不是普通用户双击的发生率。
3. **筛选与位置的晚到结果均未覆盖新状态，0/30。** 两种尺寸的实时词卡顶底最大漂移均为 **0.00 px**，关闭后的旧问题共 **0/4** 次误重弹。结论仅限指定轨迹，不表示所有屏幕或全站无抖动。
4. **E18 离线 6/6；本机功能接口 HTTP 200，百炼只读握手 HTTP 101。** 识别任务未启动，连接成功不代表模型可用；没有真人末声到首帧 P50/P95、真人长录音成功率或外部选定率。

按序列计分（`matrix_totals.json`） · 浏览器最短复现（`browser_repro_steps.json`） · Node 最短复现（`node_matrix_minimal.json`） · DOM 实测（`dom_metrics.json`） · 冷启动原表（`e_coldstart.log`） · 复现脚本包（`replay_scripts.zip`）

## 版本、环境与既有回归

- 开工首条 `git rev-parse HEAD` 为 `8e18ea01caf3f7639a8044f12d678f6c74833f09`，与指定 `origin/codex/e19-semantic-skydive` SHA 一致，detached HEAD。`git rev-parse --show-toplevel` 为 `<isolated-worktree>`。相对 `af094ec6fa1cac1f74405e6f5eb79cb70a776055` 实测 38 个提交、238 个差异文件。开工及复核 `git status --short` 均空。
- Windows 11 AMD64，Node v22.24.0、npm 10.9.9、TypeScript 5.9.3、Vite 7.3.8、React 19.3.1；虚拟环境 Python 3.12.10，系统 site-packages 的 Playwright 1.65.2，Chrome 159.0.8154.113 无头运行。`.venv` 和 `frontend/node_modules` 沿用联接，未向联接安装依赖。样例目录 `sample-e23c5581e966`，非真实发布库。依据实验清单 D/E/K、PRD V04/V06、任务清单与技术设计中的语音调度、前端状态、验收口径。
- 元数据、摘要与端口（`run_metadata.json`） · 命令退出码，按实际完成顺序（`baseline_exit.txt`）。数值以本轮日志或文件核对为准；PowerShell 捕获原生 stderr 产生的 `RemoteException` 空行不参与用例计数。

| 原命令（仓库根目录，`$Py` 为隔离树 Python） | 实测结果、失败与恢复 |
|---|---|
| `npm.cmd --prefix frontend run build` | 首次（`build.log`） 退出 2，联接缺 `three` 及类型。按锁文件仅向隔离树根级安装 `three` 与 `@types/three` 各 0.188.0，未改依赖清单；补依赖（`deps.log`） 退出 0。重建（`build_retry.log`） 退出 0，393 模块，Vite 13.73 s。 |
| `node --test frontend/voice.test.mjs frontend/commands.test.mjs frontend/persistence.test.mjs frontend/knowledge_state.test.mjs frontend/playback.test.mjs` | 84/84（`baseline_node.log`），失败 0，跳过 0，退出 0。 |
| `& $Py -m unittest backend.test_semantic_preview backend.test_catalog -v` | 首次（`baseline_python.log`） 已跑 49 项，另有 PreviewAPI 类初始化失败：缺 `.local/sample.db`。`backend.seed` 直接建库遇 SQLite 打开失败；改向报告目录生成后复制为隔离树测试依赖。完整重跑先后有 一次报错（`baseline_python_retry.log`）、一次失败（`baseline_python_final.log`），未改断言、超时或业务源码；最终合跑（`baseline_python_recheck.log`） **77/77**（语义 71、目录 6），16.313 s，退出 0。 |
| `& $Py -m backend.test_browser` | 固定视口回归（`baseline_browser.log`） **2/2**，退出 0；原脚本为 1440×860 和 390×860，覆盖输入、空结果、默认恢复、对比、改口、试听、回听和倒计时。日志有一次 Windows 10054 连接重置回调异常，两宽度断言均完成。下述扩展矩阵另用指定高度。 |

**时序失败必须保留。** `test_live_command_clarifies_unknown_ambiguous_or_invalid_references` 在“左边”与 K01/ZXQ987 子例见 TimeoutError 降级，预期三帧只得两帧。`test_hard_timeout_keeps_validated_lines_and_closes_stream` 的 60 ms 限时用例另一次丢失 quiet 条件。两项一起独立再跑三次均为 2/2（一（`baseline_timing_1.log`）、二（`baseline_timing_2.log`）、三（`baseline_timing_3.log`））。完整套件最后通过不抹除先前失败；存在时序敏感性，未证实唯一根因。

## 实验 D｜四类乱序回放

**80 组、1,002 个事件或检查点。** Node 40 组 560 点，Chrome 桌面和手机各 20 组 221 点。每个序列对每项指标最多记一次，分母仅计有该触发条件的序列；各列有交集，不能相加。重复执行整批只验证可复现性，不扩大样本。

| 类别 | 序列 | 旧筛选/位置覆盖 | 合法动作重复副作用 | 有效动作漏执行 | 过期确认生效 | 跨轮锁泄漏 | 专项核对 |
|---|---:|---:|---:|---:|---:|---:|---|
| D1 口述 → 手改 → 晚到 | 16 | 0/16 | — | 0/16 | — | 0/16 | 当轮锁失效 0/16 |
| D2 第二款 → 换位 → 旧位置 | 14 | 0/14 | 0/8 | 0/12 | — | — | 视图与筛选修订隔离，换位未清空预算 |
| D3 否定改写、同流消费、SSE | 26 | — | 0/20 | 0/20 | — | — | 全文替换错误 0/10，**误播 3/10**，区间与游标各错 0/8 |
| D4 换轴与确认（含压力） | 24 | — | **4/8** | 0/8 | **6/16** | — | 初始过期修订提议误展示 0/12；提议未提前写表 |
| **合计** | **80** | **0/30** | **4/36** | **0/56** | **6/16** | **0/16** | 另看全部类型旧事件生效 **3/58**，均为否定误播 |

| 调度层次 | 组数 | 旧筛选/位置覆盖 | 合法动作重复 | 漏执行 | 过期接受 | 否定误播 |
|---|---:|---:|---:|---:|---:|---:|
| 当前回调或跨任务操作 | 68 | 0/30 | 0/32 | 0/52 | 0/8 | 3/10 |
| Node 保留旧回调 | 6 | — | 2/2 | 0/2 | 4/4 | — |
| Chrome 同任务操作，两宽合计 | 6 | — | 2/2 | 0/2 | 2/4 | — |
| **压力小计** | **12** | — | **4/4** | **0/4** | **6/8** | — |

**分母复核。** 旧覆盖只计 D1、D2；广义旧事件另含 D3 的旧肯定动作和旧 SSE 事件，以及 D4 的错误修订提议，区别于用户确认时方案已过期。重复主列要求存在合法动作且有重复机会；若按驱动原始 `duplicate` 计入 Chrome 仅重复否定帧、没有合法播放的 6 组，则为 **4/42**，该 6 组的误播计入 D3。Node 否定组另有新流合法播放。D2 仅已先成功试听的 8 组参与重复分母；浏览器两组从未放行合法动作的旧请求只检验隔离。未将无匹配、无有效动作当成执行成功。每个 Chrome 视口的结果均为旧覆盖 0/7、合法重复 1/8、漏执行 0/12、过期接受 1/4、跨轮 0/4、否定误播 1/3。详见 逐条分子与分母（`matrix_totals.json`） 的 `overwrite / obsolete / duplicateValid / duplicateInjected`。

### 如何回放、读数与复核

- 两套驱动种子均为 `2026122819`。Node 用 LCG32 调整虚拟时延，在内存加载当前 `Skydive`、`SpeechAdapter`、`useWorkspace`、播放注册表和 AG-UI，使用轻量 hooks 宿主，不执行 React 被动 effect。Chrome 用 Python Random 固定排列与放行前 rAF 间隔，加载未经修改的 `frontend/dist`，通过 React 提交钩子只读时钟、DOM 和独立上下文存储；以事件顺序而非墙钟毫秒定义排列。
- Chrome 的页面和目录由独占回环服务提供，查询调用本版 `CatalogQueryUseCase`。语义快照经真实 FastAPI `/catalog/preview/stream` 处理和 `MockTransport` 语义输出生成；`ReadableStream` 控制拆帧、重复和晚到。D1 先交付标为 pending 的 500 元快照再扣住完成帧。AG-UI 事件按脚本给定，另有真实后端游标核验。麦克风、票据、WS 输入、播放设备均为替身；统计媒体调用、目标 ID 和持久化结果，不代表听到的声音。流号是脚本连接标签或实际 turnId，不声称存在独立的生产 streamId 字段。
- 逐帧记录 `requestId`、请求与页面 `criteriaRevision/viewActionRevision`、流、段、ASR 修订、原文码点区间、锁、可见有序版本、播放、提议差价和结果；不适用的字段留空或沿同一序列关联。Chrome 两次运行的 40/40 组在事件、锁、位置、播放、游标、判分等归一字段一致，主跑另有 180 项辅助检查无失败。Node 两次 JSONL 摘要相同，见 重跑日志（`node_replay_check.log`）。时间、随机 UUID 和页面修订的绝对初值不要求跨运行相同。
- Node 分析与分层表（`node_section.md`） · Node 逐帧（`node_matrix.jsonl`） · 浏览器逐帧（`browser_matrix.jsonl`） · 浏览器汇总（`browser_matrix.json`） · 浏览器复跑（`browser_recheck.jsonl`） · 浏览器复跑汇总（`browser_recheck.json`）。试跑不计分：首次读时钟探针漏过未初始化 Hook；二次试跑未先暂停 K02，已播放时 `playKeyboard` 不重启（`playback.ts:129–141`），故旧探针将保持播放误认作漏执行。正式组先暂停并验证重复快照不重启，再验证新流重新播放。

### 轨迹、最短复现与处理建议

**D1｜手改。** 浏览器在临时帧或定稿发起 500 元请求，首次显示 620 款，手改 800 元。同一旧帧分别在锁定响应之前或之后到达；逐项校验晚到前后的页面版本、草稿、锁、有序 ID 及总数均未变化。新响应前仍可看到原 620 款，不是旧结果重新写回。新响应后及继续说“还是500以内”均为 792 款；取消后重开，锁为空，500 元重新得到 620 款。Node 另测定稿提交、无线追加及下一轮 450 元。`voice.ts:97–152,357–428` 同时使用取消、在途对象和筛选修订校验，本试验不把效果归给单一条件。

**D2｜换位。** K01 / K02 换为 K02 / K01。Node 区分总览“第二个”和对比“右边”；Chrome 先播 K02 再暂停，或先扣住该位置动作。换位只推进视图修订，旧响应没有再播或改表；本轮新右侧请求不再携带旧双列 ID。Node 新一轮右侧可指向 K01。参见 `store.tsx:365–381,583–589`、`voice.ts:135–138`。

**D3｜否定误播，优先复测。** 最短路径为 `N3-A02`、`B1440-3-neg-别-before`、`B390-3-neg-别-before`。Node 虚拟 0 ms 输入肯定句，180 ms 已发预览，196 ms 同段全文前加“别”，208 ms 放行旧肯定动作，K02 播放一次。Chrome 两端在 ASR 修订 2 的调度器全文已是否定句时旧请求仍未取消，消费位置从 0 跳至 12 并触发 K02；修订 3 才定稿。把前缀换成“不要”或仅在否定定稿后送达旧动作时没有复现。`voice.ts:26–27,272–303,371–411` 的抢占词含“不要”但无前置“别”，普通临时续说只清等待项，旧动作未按最新全文再次核对；`store.tsx:301–346` 随后消费并播放。建议对已改写的指令区间在执行前重验原文与否定方向，保留对纯追加的处理，不只扩大正则。

**D3｜区间与续读分测。** Chrome 普通指令消耗到码点 11，加“🎙，”前缀后为 13；相同快照、同修订重复定稿及重复 finished 不重播，新流从 0 重置并可再播 K02。Node 另测同段缩短、跨段同句。SSE 按事件计数：Node 在 1、2、3、4 处中断，Chrome 在 2、4 处中断，保留同轮同请求，包含不可呈现的过期事件。**补充服务端核验，不并入 80 组**：用本地模型替身和真实 `/api/v1/ag-ui/run`，V05 与 V06 各取得 10 个事件，各从 cursor 0 至 10 重读，后缀内容和 ID 完全一致 **22/22**，重读增加模型调用 0。V06 提议 K01 换 K03、差 7,000 分、候选 K03/K08。见 后端逐游标结果（`backend_cursor.json`）。未模拟公网物理掉线或服务端违约重发。

**D4｜二次确认。** 矩阵主夹具经 `summarize` 和样例目录生成：K01 静音 39,900 分 → K546 普通轴 17,900 分，差 22,000 分，方案 K546/K864。核对提议来源、原手选、方案顺序、显示差价、筛选和视图修订、确认前未写入、确认后导购历史与手选隔离。此处的写入是更改条件并新增导购结果，不是下单。

| 注入 | 最短路径及观察 |
|---|---|
| Chrome 重复 | 提议出现 → 同一脚本任务内 `btn.click(); btn.click()`。第一次后按钮仍连接；两宽均写入两条 K546/K864。等待更新后再派发到旧按钮则只写一次。 |
| Chrome 过期 | 提议出现 → 同一任务内取消对比 K01 → 点击旧确认。中间态只剩 K02、视图修订已变而按钮仍连接，两端各写入一条过期结果。改预算到 450 的同任务对照中按钮已断开，均未写入。 |
| Node 压力 | 保留提议渲染时的 `resolve`，改预算或移除原款后调用，4/4 接受；有效方案连续调用旧回调 2/2 重复。使用最新回调未复现。 |

浏览器最短步骤与中间态（`browser_repro_steps.json`） · 浏览器异常全轨迹（`browser_matrix_minimal.json`） · Node 失败前缀（`node_matrix_minimal.json`）。`store.tsx:537–554,583–589` 请求清卡，但 `:1151–1153` 使用闭包中提议，`:616–634` 直接应用。建议在提交点同步校验方案标识、原款、目标、价差和双修订，并在首次应用前标记已消费；预算或手选变化同步失效。**本轮仅审计，没有修复后的对照数据。**

### D · 录音中实时词卡：双视口 DOM 与性能

被测对象是 E19 的 `VoiceHud.tsx` 中 `.voice-knowledge-card`。Chrome 无头运行，DPR 1；环回 FastAPI 服务读取 `sample-e23c5581e966` 模拟目录，实际查询 `catalog/browse`。仅用合成的录音设备、语音能力与票据、ASR 转写及拆成 pending / final 的语义快照，不验证真实模型或随声音触发的准确率。每个视口用全新页面分别跑原构建、内存 profiling 构建、原构建截图；三次的转写、知识水位、锁和各次候选有序 ID 均已核对相同。

固定轨迹：开麦问「98配列呢」→ 长卡滚到底 → 口述 500 以内并重发倒序相同出处 → 手改上限 800 并重发旧区间 → 长句白色/静音/无线部分帧发空卡、定稿重发旧区间 → 关闭 → 取消无线、取消静音时分别重发旧问题近义词及原区间 → 新原文位置主动重问 → 取消本轮。每次提交核对可见商品 ID。语音首问后知识水位由 0 变为 5；手改起请求锁含 `maxFen`。每个视口测 8 次预览请求。

| 视口 | 原节点仍在且未越界 / 观察帧 | 初始顶 / 底 px | 最大顶 / 底漂移 px | 卡 scrollTop 初值 / 变化 / 页面滚动变化 px | 误重弹 / 关闭后更新 | 新位置合法重问 |
|---|---:|---:|---:|---:|---:|---:|
| 1440×900 | 323/323 | 338 / 638 | 0.00 / 0.00 | 83 / 0 / 0 | 0/2（50 帧） | 1/1 |
| 390×844 | 124/124 | 280 / 580 | 0.00 / 0.00 | 365 / 0 / 0 | 0/2（47 帧） | 1/1 |

原构建在卡内滚到底后至触发关闭前，每个 rAF 比较节点引用、连通状态、矩形和滚动量；漂移为极差。关闭操作可能为点击按钮自动滚动，不计入稳态。MutationObserver 仅见首次挂载、主动关闭、新位置重问挂载、取消卸载。新位置重问不是误重弹。**只对上述轨迹与这两种尺寸成立。** 上轮 main 仅能测导购回复内的 `details.guide-reference`，开麦它就卸载，不能把两个不同组件当成同对象的前后对照。

| 视口 | 原构建窗口 ms | Chromium Commit 次数，P50 / P95 ms | >50 ms 长动画帧数，最长 ms | rAF 间隔 >50 ms / 全部 | 图片解码 X 事件 | JS 使用堆 MiB 首 → 尾 | 另跑 React 正时长 Commit / 根提交，P50 / P95 / 最大 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1440×900 | 21399.9 | 560，0.284 / 1.190 | 52，1518.4 | 50/559 | 0 | 8.03 → 14.35 | 85/85，0.6 / 37.0 / 136.0 |
| 390×844 | 5738.6 | 271，0.173 / 0.359 | 12，271.3 | 6/270 | 0 | 9.12 → 23.19 | 75/77，0.5 / 66.1 / 158.8 |

- 原构建从麦克风替身 ready 且首屏已渲染后到取消本轮后；CDP 以 NavigationStart 对齐 performance.now()，取 FireAnimationFrame 所在线程入窗的完整 Commit 事件。LoAF 用 PerformanceObserver 以开始时间入窗，rAF 间隔另列。CDP Performance.getMetrics 采首尾堆，未强制 GC；各检查点无 img 元素，Trace 未见图片解码耗时样本，不能记成照片解码耗时为零。
- React 19.3.1 另用 Vite 内存构建，唯一业务入口替换为 `react-dom/client → react-dom/profiling`，不改源文件及 dist。直接读取 React Scheduler 的 `console.timeStamp("Commit",start,end,...)`，非 DOM 代理或 React render 时长。该版本 `logCommitPhase` 仅在 end > start 才输出常规 Commit；根提交用 DevTools hook 独立计数，不给缺失时长补零。分位数用最近秩。平行工作、追踪和探针会影响单次结果，不能作设备优劣、内存泄漏或优化收益的依据；未做单变量修复前后对照。
- 截图：[桌面开卡](screenshots/dom_1440_open.png) · [手机开卡](screenshots/dom_390_open.png) · [桌面手改](screenshots/dom_1440_manual_800.png) · [手机手改](screenshots/dom_390_manual_800.png) · [桌面续说](screenshots/dom_1440_final_old_span.png) · [手机续说](screenshots/dom_390_final_old_span.png) · [桌面关闭后](screenshots/dom_1440_followup.png) · [手机关闭后](screenshots/dom_390_followup.png) · [桌面重问](screenshots/dom_1440_reask.png) · [手机重问](screenshots/dom_390_reask.png)。
- 证据：汇总（`dom_metrics.json`）；`dom_{1440,390}_{production,profile,shots}.json` 含帧、请求、节点变更、时间与指标；`dom_{1440,390}_trace.json` 仅保留相关时间线数值与事件名。复跑（已完成构建和模拟目录，按报告设置 PYTHONPATH、$Py、$out）：`& $Py .local/resume-eval/dom_audit.py $out production`，再运行 `& $Py .local/resume-eval/dom_audit.py $out profile shots` 和 `& $Py .local/resume-eval/dom_metrics.py $out`；同目录需要 `dom_profile.mjs`。自建随机环回端口已于退出时关闭。

## 实验 E｜离线回归与真人测试准备

**E18 离线用例与原版冷启动基准均通过。** 本机样例目录已启用云语音和语义预览；百炼只读 WebSocket 升级验证成功，未启动识别或验证模型调用。没有真人改口时间分布或外部试用数据。

### 离线命令、结果与边界

在隔离树运行 `& .venv\Scripts\python.exe -m unittest discover -s docs/experiments/E18 -v` 和 `& .venv\Scripts\python.exe -m backend.bench_voice_coldstart`。默认临时目录不可用，前者仅 `test_storage` 出错（其余 5 项通过），后者未开始计时；两个命令均退出 1。仅将测试子进程的 `TEMP`、`TMP`、`TMPDIR` 指向本报告目录后原命令均退出 0。E18 **6/6，0.169 s**：参考文本、误识别、模拟流、未定稿处理、存储和报告。存储用例在临时目录生成再清除测试用字节样本，非真人音频。证据：离线日志（`e_offline.log`） · 基准原表（`e_coldstart.log`） · 命令与退出码（`e_status.json`） · 默认环境复现：E18（`e_offline_default_temp.log`） / 基准（`e_coldstart_default_temp.log`） / 退出码（`e_status_default_temp.json`）。

| 阶段（5 轮中位数，ms） | 串行/冷态 | 并行/已预热 | 原脚本节省比例 |
|---|---:|---:|---:|
| 开麦与 ASR 就绪（模拟） | 355.30 | 121.93 | 65.7% |
| LLM 首次回复（模拟） | 142.42 | 23.18 | 83.7% |
| Qdrant，64 × 256（本地合成向量） | 39.88 | 3.48 | 91.3% |
| Zipformer 首个 100 ms 音频块（本地计算） | 2.24 | 1.96 | 12.5% |
| Zipformer 首个完整编码窗口（本地计算） | 46.82 | 29.31 | 37.4% |

`backend/bench_voice_coldstart.py:25–112,125–207`：固定模拟等待（ms）为麦克风 120、票据 35、热词表 100、WS 65、TLS+前缀 100、token 20；每轮交替冷暖顺序，预热在计时外，向量检索从同一份合成磁盘缓存开始，Zipformer 用零值 PCM，不含模型构造。模拟 LLM 计时覆盖消费合成预览流，并非线上首 token。此表在同一提交内比较两条执行路径，既非 main 与 E19 同工况差值，也非真实开麦、网络、ASR 或端到端加速比。

### 只读盘点与连通性

- 预检明细（`e_preflight.json`）：隔离树 `.local/experiments/E18/recordings` 不存在；主区 `.local/voice-traces` 只枚举目录项，90 个文件中 WAV 5 个、JSONL 85 个。未读取内容、复制或上传，不据此认定题号、同源性、授权或可用性。`docs/experiments/E18/evaluate.py:158–163,229` 按题取文件名排序末项；后续须按说话人分批归档并以 WAV 摘要做配对。
- 初次本机预检（`e_preflight_initial.json`） 在请求前出现 `OSError`，未取得本机响应。重试在导入 `backend.composition:app` 前独占绑定 `127.0.0.1:18789`，禁用正式快照、V3、向量服务、录音日志、启动预热及 LLM 预热。模型、URL 和两种凭据配置均仅核对是否非空。Uvicorn 的 `GET /api/v1/features` 实测 **HTTP 200**，正常关停并等待线程退出，停止后复连被拒（10061）。接口结果如下（`backend/presentation/api.py:358–373`）：

~~~json
{"catalogMode":"legacy","mediaReview":false,"simulatedCatalog":true,"catalogRevision":"sample-e23c5581e966","agent":true,"voice":true,"voiceMode":"cloud","voiceModel":"qwen-audio-3.1-asr-flash-streaming","voiceLog":false,"semanticPreview":true}
~~~

- 按实现地址 `wss://dashscope.aliyuncs.com/api-ws/v1/inference` 单独做**不带凭据**的 WebSocket 升级探测。复测 DNS+TCP 52.388 ms，校验证书完成至 TLS 1.3 累计 92.971 ms，收到 **HTTP 401** 累计 163.729 ms。只证明网络与鉴权入口可达，未升级 WS，不能判断密钥有效性、模型权限、额度、识别质量或真实启动时延。这是不带认证的负对照，不能据此推断服务退化。没有发送应用帧或音频，未创建热词表，未启动识别或推理。`backend/infrastructure/dashscope_asr.py:31–67,82–104` 指示默认预热或启动可能创建热词表，因此本轮不走该路径。
- 同口径只读升级（`e_ws_upgrade.json`）：另一次只向适配器指定的百炼主机发送带认证的 Upgrade 请求，直接校验服务器证书及升级响应，不跟随重定向。DNS+TCP 62.499 ms，TLS 1.3 累计 112.911 ms，**HTTP 101 累计 200.012 ms**；校验通过立即发关闭控制帧，应用帧 0、音频 0 字节。只证明当次连接和协议升级成功，不证明指定模型有权限、能正常识别或达到任何时延目标。复现命令：`& $Py .local/resume-eval/e_ws_upgrade.py $out`，仅在获准对该端点做同样预检时使用。
- 网关时长边界回放（`e_gateway_limit.json`）：真实 `SpeechGateway.stream`，内存客户端、替身引擎、零值 16 kHz 单声道 PCM16，每帧 3,200 字节，不等待真实录音时长。输入 1,800 帧（5,760,000 字节，等量 180 s）后 finish，收到 ready、finished，正常关闭码 1000；第 1,801 帧触发“录音过长”，没有 finished。两次引擎均释放。这仅验证**字节上限**。代码另有 200 s 整轮超时、64 帧接收队列（`backend/infrastructure/speech.py:83,110,134–135`）。`VoiceHud.tsx:70–82,128–130` 从 listening 才开始计时，剩余不超过 20 s 提醒；后端还计入连接期补发帧，提示与实际剩余量可能错位，需实机复核，不能把提醒或拒绝超限记作自动正常停录。

复测脚本位于隔离树 `.local/resume-eval/`，以报告目录完整路径为 `$out`，依次运行 `& .venv\Scripts\python.exe .local/resume-eval/e_run.py $out`（附加 `--default-temp` 复核未重定向环境）、`& .venv\Scripts\python.exe .local/resume-eval/e_preflight.py $out`、`& .venv\Scripts\python.exe .local/resume-eval/e_gateway_limit.py $out`。重复执行需另存旧结果，以免覆盖同名证据；预检只连接本机和上述无鉴权 WSS 入口。

### 真人 T0–T4：已有事件位置与待补计时

以下是**打点位置，不是已测时延**。`frontend/src/voice.ts` 尚无完整的 `performance.now()` 时间链。应以浏览器单调时钟记录，串联轮次、utteranceId、segmentId、ASR revision、requestId、criteriaRevision、viewActionRevision、快照序号与目录修订；记录开麦、WS ready、采音图就绪、冷暖状态。不可在两台主机间直接减时间戳。

| 节点 | 本次核对的 E19 代码位置 | 真人测量要求 |
|---|---|---|
| T0 末声 | `voice.ts:497,600–647,681–702` 并行采音和建连，连接期最多保留 40 帧；`frontend/public/pcm.js:2–24` 每 1,600 样本回传 PCM、RMS 电平和起音 | 补采样序号、实际采样率与单调时钟对应，记录缓冲丢帧；经同意复听标记改口最后有效样本，不用点击停止、RMS 起音、消息到达或定稿代替。 |
| T1 转写 | `voice.ts:649–675` 收 WS ready/消息，`:520–549` 去重、结束口令，`:272–283` 按段替换全文并更新字幕 | 在收到帧时记时，回看后续修订认定首次正确且未被推翻的转写；另记段落定稿与模型请求。 |
| T2 语义 | `voice.ts:357–427` 的 refresh、current、paint 与 confirmed；`frontend/src/app/store.tsx:234–268` 发起预览；`backend/infrastructure/semantic_preview.py:556,579–645` 规则、模型流、降级与终帧 | 分记首个可用条件、最终正确条件与 semanticPending；请求发起和服务器模型调用不要混作同一时刻。 |
| T3 查询 | `backend/presentation/api.py:459–522` 按变化的条件执行 browse，未变时复用；`frontend/src/services/api.ts:98–138` 发请求、收 SSE 快照并校验；`store.tsx:422–444` 是普通浏览路径 | 语音快照同时携带条件和候选，并非先在浏览器得到语义再独立查一次。要拆分服务端语义与查询须另记服务端自身耗时；浏览器按预标条件和冻结快照核对总数、有序版本 ID。 |
| T4 首帧 | `voice.ts:409` 仅调用 hooks.paint；`store.tsx:268–317,1126–1130` 更新预览；`CatalogGrid.tsx:169–186` 渲染；`ProductCard.tsx:79,161` 提供 data-id | React 提交后逐个 requestAnimationFrame 读取正确列表、总数及空结果态，留截图与后续帧排除回跳；非 setState 时刻，也非物理出光。 |

### 仍需人参与的验收

**E-live**：先以同一段授权录音校准时间链，再以真实麦克风、Chrome 分场次采样。分开首轮/预热、说话人、口音、噪声、网络、长短句、否定与数字，在 1440/390 下核对 V04 连续改口、打断、手改、长停顿、02:40 提醒、3 分钟上限、断流与重开。按每次 T4−T0 统计 P50/P95，不相加各段分位数；另报超时、曾错显、始终未正确、漏帧、误停/漏停、重复提交，以及字符编辑距离/参考总字数、关键词命中、否定方向、预算与最终筛选成功率。**简历 E 可写：完成 E18 离线回归 6/6、冷启动模拟与本机检索/编码基准、网关时长边界验证；真人改口到正确候选首帧 P50/P95、长录音正常结束率待测。**

**K**：未组织外部试用，不填人数或完成率。需经同意的独立参与者自行筛选、改口、对比、确认、恢复；只记匿名 visitorId、taskId、started、matched、compared、selected、misled、reason，不记身份或原音。未启动者也登记，恢复沿用同一任务号；按访客去重统计启动，已启动任务统计对比，有匹配任务统计选定，对比后选定再限看过对比者。无匹配、主动超预算、严重误导单列；受控试用不能作为线上活跃数据。

## 可替换的简历表述

**D｜** 在 80 组延迟、重复与换位回放中，旧筛选或位置写回 0/30，合法动作重复执行 4/36，失效确认误通过 6/16；重复和失效接受均来自程序化压力组。另复现否定改口误播 3/10。1440×900、390×844 指定轨迹的实时词卡顶底最大漂移均为 0.00 px。

**E｜仅离线状态。** E18 回归 6/6，完成冷启动模拟、本地检索与编码基准、等量 180 s 网关边界和只读连接预检；未采集本轮真人改口数据，不填真人首帧 P50/P95、正常结束率或外部任务完成率。

## 复现与回退

在指定 SHA 的隔离树运行。将 脚本包（`replay_scripts.zip`） 解到该树的 `.local/resume-eval/`，不要在主工作区执行。Node 及浏览器驱动写入本轮固定目录；重复运行前请先归档旧证据或在**脚本副本**中改输出路径。以下为本机复现要点；构建后再跑基线表中的测试及各节命令。构建生成的 `frontend/dist`、根级缺失依赖和隔离样例库均不提交。

~~~powershell
$Py = '.\.venv\Scripts\python.exe'
$out = '<local-eval-workspace>'
$env:PYTHONPATH = "$PWD;<python-site-packages>"
$env:PYTHONUTF8 = '1'; $env:PYTHONDONTWRITEBYTECODE = '1'
$env:NO_PROXY = '127.0.0.1,localhost'; $env:KEYMIND_VOICE_LOG = '0'
$env:TEMP = $env:TMP = $env:TMPDIR = $out
$env:KEYMIND_STARTUP_WARMUP = '0'; $env:KEYMIND_EMBEDDING_MODEL = ''
$env:KEYMIND_SNAPSHOT_DIR = ''; $env:KEYMIND_UI_SCREENSHOTS = ''
# 仅在本次同样的依赖缺口下，向隔离树根级补依赖，不向 frontend 联接安装
npm.cmd install --prefix . --no-save --package-lock=false --ignore-scripts --no-fund --no-audit --fetch-retries=1 --fetch-timeout=30000 three@0.188.0 @types/three@0.188.0
npm.cmd --prefix frontend run build
# 仅在隔离副本尚无 sample.db 时执行，避免覆盖已有库
$env:LANE_OUT = $out
& $Py -c "from backend import seed; from pathlib import Path; import os; seed.LOCAL=Path(os.environ['LANE_OUT']); seed.seed()"
Copy-Item "$out/sample.db" '.local/sample.db'
node .local/resume-eval/race_matrix.mjs
& $Py .local/resume-eval/browser_race_audit.py
& $Py -u -c "import runpy; fn=runpy.run_path('.local/resume-eval/browser_race_audit.py')['run']; fn.__globals__['prefix']='browser_recheck'; raise SystemExit(fn())"
& $Py .local/resume-eval/backend_cursor.py $out
& $Py .local/resume-eval/audit_totals.py $out
~~~

**复核与回退。** 验证记录（`validation.json`） 核对文件、复算结果、脚本归档和工作区。测试专用回环端口均已关闭，未操作既有服务，未提交、推送或上线，未改主工作区受跟踪文件。没有产品变更需要回滚；保留证据后可弃用此隔离副本，清理时不要跟随 `.venv` 与 `frontend/node_modules` 联接。上轮目录、主区语音文件及线上配置均无恢复操作。

# KeyMind 实验 D / E　语音竞态、词卡稳定性与真人测试准备

**审计日期 2026-12-28 · 隔离版本 `main@af094ec` · 仅本机验证**

## 结论

- **确认逻辑存在可复现的重复提交和过期接受。** 常规回放 84 组均满足断言。另加 12 组压力回放，10 组暴露问题。真实 Chrome 页面在同一个 JavaScript 任务内连续调用确认两次，两个视口都写入了重复结果。先移除原款再立即确认，两端也都接受了过期方案。普通双击及等待页面更新后再确认没有复现。建议先修复确认，再扩大试用。
- **筛选与播放在本批回放中符合预期。** 按具备触发条件的序列计，旧结果误写 0/38，跨轮锁泄漏 0/20，有效动作漏执行 0/72。没有把缺失的 `commandOffset` 机制列为通过。
- **词卡只在挂载期间保持稳定。** 手改和文字预览时两端顶底最大漂移均为 0.00 px。启动语音会卸载出处节点，手动重开后桌面下移 23 px、手机下移 19 px。
- **E18 离线 6/6 通过。** 功能接口 HTTP 200、百炼 WebSocket 握手 HTTP 101。指定冷启动模块缺失，另测的替身建连只能用于排查。当前网关的连续音频上限为 90 s。真人改口延迟、长录音达标率和外部用户完成率均无本次实测值。

## 版本和基线

| 项目 | 本次实测或核查 |
|---|---|
| 工作目录 | `C:\Users\33969\AppData\Local\Temp\keymind-swarm\wt-de`，`main`，`af094ec6fa1cac1f74405e6f5eb79cb70a776055` |
| 运行环境 | Windows 11 AMD64，Node v22.24.0，Python 3.12.10，Playwright 1.65.2，Chrome 159.0.8154.113，Vite 7.3.8，React 19.3.1 |
| 样本和构建 | 只读 `.local/sample.db`，`sample-e23c5581e966`。`index-Cq_e3bjw.js` SHA-256 为 `0f530bd015f82825b1f09eaeef0b98f1d9850c889e49bca8cd034cac30e8625b` |
| 顺序与种子 | Node 手动时钟用 LCG32，种子 `20261228`。Chrome 在各视口独立建页，Python `random.Random(2026122804)` 打乱变体顺序。冷启动替身分块顺序种子 `20261228`。运行时请求 ID、页面初始修订与墙钟时间保留实值。 |
| 依据 | `03_待补指标实验清单.md` D、E、K，`docs/PRD.md` V04、V06 和第 6 节指标口径，`docs/TASKS.md` 真人多轮待办，`docs/技术设计与架构.md` 当前实现。详见 [环境、文件树和源码核查](run_metadata.json)。 |

### 实验 D 既有命令

| 命令 | 结果与边界 |
|---|---|
| `npm.cmd --prefix frontend run build` | 通过。TypeScript 检查与 Vite 构建完成，350 个模块，Vite 报告 5.11 s。[构建日志](build.log) |
| `node --test frontend/voice.test.mjs frontend/commands.test.mjs frontend/persistence.test.mjs frontend/knowledge_state.test.mjs frontend/playback.test.mjs` | 退出码 0，13/13 通过。只有前两个文件存在，后三个不在该提交。单独重跑现有文件也是 13/13，不能写成五套测试均通过。[原命令](baseline_node.log) · [现有文件复跑](baseline_node_present.log) |
| `python -m unittest backend.test_semantic_preview backend.test_catalog -v` | 退出码 1。目录测试通过 5 项，另有 1 个模块导入错误。`backend.test_semantic_preview` 缺失。单跑目录 5/5，另跑现有 `backend.test_guards.Voice.test_streaming_preview` 和 `test_preview` 为 2/2。[原命令](baseline_python.log) · [目录](baseline_catalog.log) · [规则预览](baseline_actual_preview.log) |
| `python -m backend.test_browser` | 首次因系统临时目录不可用，Playwright 未能启动。将子进程临时目录指向本报告目录后原命令通过 2/2。原脚本固定为 1440×860、390×860，覆盖正常输入、空结果、恢复默认、对比换位、语音改口、试听和购物车等。下文扩展测试才使用 1440×900、390×844。[首跑](baseline_browser.log) · [重试](baseline_browser_retry.log) · [命令及退出码](baseline_status.json) |

## 实验 D　四类回放

**分母只计有机会触发该错误的序列。** 每组每项至多记一次，可能同时涉及多项。破折号表示无此机会。Node 54 组与浏览器 42 组合计 96 组，共 1,652 个事件或检查点。它们包括相同场景的跨视口复测、白盒测试与程序化压力注入，不能推算线上概率。另做的浏览器试跑和偏移量探针不计入。汇总由 [逐条计分表](matrix_totals.json) 从 JSONL 重算。

| 类别 | 序列数 | 旧结果误写 | 重复副作用 | 有效动作漏执行 | 过期确认生效 | 跨轮锁泄漏 | 其他核对 |
|---|---:|---:|---:|---:|---:|---:|---|
| D1 预算手改与晚到响应 | 20 | 0/20 | — | 0/20 | — | 0/20 | 同轮锁错误 0/20，修订错误 0/20 |
| D2 试听与换位 | 20 | 0/18 | — | 0/20 | — | — | 筛选丢失 0/20，另有 2 组序号负对照 |
| D3 否定改写、重复帧与续读 | 20 | — | 0/20 | 0/20 | — | — | 全文替换错误、误播放、游标错误各 0/20 |
| D4 换轴提议与确认，含压力 | 36 | — | **4/12** | 0/12 | **6/24** | — | 提议校验错误 0/36。失败只在压力组出现 |
| **合计** | **96** | **0/38** | **4/32** | **0/72** | **6/24** | **0/20** | 计数含下表所有层次 |

| 执行层 | 序列 | 旧结果误写 | 重复副作用 | 有效动作漏执行 | 过期确认生效 | 跨轮锁泄漏 |
|---|---:|---:|---:|---:|---:|---:|
| Node 常规，按当前渲染状态调度 | 48 | 0/24 | 0/16 | 0/40 | 0/8 | 0/12 |
| Chrome 常规，两宽度合计 | 36 | 0/14 | 0/12 | 0/28 | 0/8 | 0/8 |
| **常规小计** | **84** | **0/38** | **0/28** | **0/68** | **0/16** | **0/20** |
| Node 压力，保留旧回调 | 6 | — | 2/2 | 0/2 | 4/4 | — |
| Chrome 压力，同一任务连续派发 | 6 | — | 2/2 | 0/2 | 2/4 | — |
| **压力小计** | **12** | — | **4/4** | **0/4** | **6/8** | — |

### 轨迹与判断依据

**执行环境。** Node 在内存编译本版 `store.tsx`、`voice.ts`、命令、播放与 SSE 消费代码，使用手动时钟、轻量 hooks 宿主、样本商品和传输替身，未执行 React 的 `useEffect`。浏览器加载隔离构建和真实 React，访问回环 FastAPI 与只读目录。模型使用 `backend.test_agents.ModelStub`，通过脚本模拟麦克风、票据、ASR 消息和媒体播放，计数以播放调用、目标按钮和持久化结果为准。真实语音未采集。浏览器在提交时读取时钟引用、DOM 有序 ID 和本机任务，逐帧关联 `requestId`、`cRev`、`vRev`、`segmentId`、流标签、原文范围、锁、方案和价差。`cRev`、`vRev` 分别对应筛选与视图修订。

1. **D1**　拦住真实 500 元预览的返回值，故意忽略传输层取消，让已中止的成功结果仍能交给应用。浏览器分别在手改、继续补无线、提交本轮、下一轮提交后放行。实测 800 元有 792 款，加无线后 447 款。新一轮改为 450 并取消无线后 513 款，锁已清空。按总数及有序 ID 对照同快照查询。`voice.ts:147–175` 同时检查 generation 和筛选修订，本实验验证组合保护。
2. **D2**　先在总览试听第二个 K02，进入 K01 / K02 对比，在旧流中改变到达次序并换位为 K02 / K01。换位单独推进视图修订，旧指向未新增播放，新一轮“试听右边”播放 K01。原始浏览器计分中 16 组检查了旧结果，含两组用“第二个”指向对比页的负对照。该页 `store.tsx:444–457` 的 `rows` 为空，序号本就不可执行，两组均提示澄清。故主表按 14 组浏览器可触发样本计，D2 合并后分母为 18。
3. **D3**　同段临时肯定句被否定全文覆盖，补送旧修订、重复定稿和 `finished`。20 组否定均未误播，后续两个新流各播放 K02 一次。另在真实后端 SSE 的事件边界截断交给客户端的首段，客户端按同一轮次重连，检查后缀与原事件、结果记录及顺序。浏览器续读游标实测为 `1、1、5、5、6、8、9、9`，Node 则覆盖按事件计数的游标及旧修订事件。这里测的是受控截流，未模拟物理断网。
4. **D4**　Node 夹具为 K01 → K546，39,900 → 17,900 分，差额 22,000 分，候选 K546 / K864。真实服务配合模型替身的方案为 K01 → K03，39,900 → 32,900 分，差额 7,000 分，候选 K03 / K08，条件为 450 元以内、无线、65% 配列。确认前对照商品、轴类型、价格、候选顺序、目录及页面修订，原手选和结果历史保持不变。常规路径覆盖手改预算、移除 K01、有效确认、双击和对已卸载按钮再次派发事件。写入指应用新条件并新增导购结果，未替换用户手选。

**`commandOffset` 单独核查。** `frontend/src` 和 `backend` 没有 `commandOffset` 或 `streamId` 消费实现。前端以单次 `SpeechAdapter`、修订号、分段全文、`commanded` 和 `closed` 控制提交。`commands.ts` 的 `offset` 用于目录分页。另做 [8 组偏移量探针](node_matrix_offset.json)，将字段分别省略、置零、指向后一指令或全文末尾。两种复合原文均保持整段澄清，8/8 新流能单独播放 K01。日志中的流号及 UTF-16 半开区间是测试标记。该版本无法证明“按同流消费区间防重”，SSE 游标也不能替代它。

### 最短复现与修复建议

| 注入方式 | 可复现的最短步骤 | 观察与证据 |
|---|---|---|
| 浏览器重复确认 | 在 K01 / K02 对比页触发换轴提议。取“同意换款”按钮，在同一次脚本任务中执行 `button.click()` 两次。 | 两端均出现两条 K03 / K08，筛选修订增加 2。普通 Playwright 双击未复现。[两端逐步记录](browser_matrix_minimal.json) |
| 浏览器过期方案 | 提议出现后，同一任务内依次点击“取消对比 K01”和原确认按钮。 | 先只剩 K02，视图修订已增加，按钮仍连接。接着预算被改成 450，历史新增 K03 / K08。两端均复现。相同时序改预算到 800 时旧按钮已断开，两端均未接受。[失效瞬间和结果](browser_same_task_minimal.json) |
| Node 旧回调 | 从有提议的渲染保存 `resolve`，改预算或移除原款后调用它，或连续调用已保存的有效确认。 | 旧回调过期接受 4/4，重复写入 2/2。该方式绕过当前 UI 的可达性限制。[最短轨迹](node_matrix_minimal.json) |

`frontend/src/app/store.tsx:351–367,383–388` 在手改和换位时请求清空提议，`874–877` 的确认函数只读取闭包中的提议，`416–434` 随即推进修订并写历史。压力轨迹说明，在界面完成更新前存在再次应用旧提议的窗口。建议按提议 ID 保存当前有效方案和创建时的修订、目标 ID、价差，在实际提交前同步复核并标记已消费，失效时立即清空有效引用。**此次仅审计，未修复产品，尚无修复后对照数据。**

**原始证据**　[Node 汇总](node_matrix.json) · [Node 逐帧](node_matrix.jsonl) · [浏览器汇总](browser_matrix.json) · [浏览器逐帧](browser_matrix.jsonl) · [同任务失效补测](browser_same_task.json) · [补测逐帧](browser_same_task.jsonl) · [按序列重算](matrix_totals.json)。回放脚本在隔离库 `.local/resume-eval/race_matrix.mjs` 和 `.local/resume-eval/browser_race_audit.py`。Node 常规与压力 JSONL 重跑摘要一致，SHA-256 为 `eb3cb5e45d5022e7ea1ce61c1fc530be6e6e68b2b7f69a1394acd42f75297524`。

### 双视口词卡与性能

**可测对象有边界。** 该提交没有独立知识卡状态测试或独立悬浮词卡。实测导购回复内的模拟词卡来源 `sample-playback`，节点为 `MessageBubble.tsx:58` 的 `details.guide-reference`，滚动容器为 `.float-messages`。在模拟目录和本机模型替身上，真实浏览器经导购 SSE 和出处接口取得内容。只替换媒体设备、语音票据、语音能力显示和 WebSocket 转写，筛选和预览走本机 API。

原构建中，展开出处并将正文滚到可见位置，依次将上限改到 800、500，文字预览“500以内，必须无线”后清空，再启动语音并注入同段临时帧“500以内，必须无线”和定稿“不对，最高改到450，取消一下无线的要求”。两端这一段的匹配数依次为 513 → 792 → 620 → 310 → 620 → 310 → 513。取消本轮后手动重开导购与出处，再收拢出处，改上限为 600，预览 450，再次启动语音预览并取消。两次运行逐步比对了有序商品 ID 和计数。

| 视口 | 手改与文字预览期间同一节点及容器 / 采样帧 | 初始顶 / 底（CSS px） | 期间最大绝对漂移，顶 / 底 | 消息滚动，初始 → 手动重开 | 重开后顶 / 底变化 | 主动关闭后重弹次数 / 观察帧 |
|---|---:|---:|---:|---:|---:|---:|
| 1440×900 | 105/105 | 730.66 / 791.16 | 0.00 / 0.00 | 55 → 32 | +23 / +23 | 0 次，132 帧 |
| 390×844 | 83/83 | 698.36 / 758.86 | 0.00 / 0.00 | 186 → 167 | +19 / +19 | 0 次，131 帧 |

**语音过程中没有可测矩形。** 开启语音使原节点被移除，取消不会自动恢复。手动重开后出处默认收拢，重新展开时浏览器已创建新节点。两端的页面纵向滚动均保持在 0。原节点在语音预览开始前已卸载，故不可宣称跨语音全程零漂移。最短观察路径为展开出处 → 启动语音 → 取消本轮 → 手动重开。代码 `frontend/src/app/store.tsx:730` 明确设置 `agent: false`，`frontend/src/features/agent/AgentDrawer.tsx:133` 在监听时不渲染回复。这是现有界面行为，未擅自判作违背 PRD。观测用 WeakMap 比较对象身份，每帧读取滚动和边框矩形，MutationObserver 另记卸载和展开事件。重开后的坐标差来自不同挂载周期，包含滚动变化。

| 视口 | 计时窗 ms | React 提交次数、P50 / P95 / 最大 ms | Chromium 主线程 Commit 次数、P50 / P95 ms | 长动画帧 >50 ms、最大 ms | rAF 间隔 >50 ms / 间隔总数 | 图片解码事件 | JS 已用堆 MiB，展开 / 采样峰值 / 末尾 |
|---|---:|---|---|---|---:|---|---|
| 1440×900 | 8021.9 | 61，0.8 / 11.3 / 49.2 | 334，0.163 / 0.477 | 38，143.2 | 33/333 | 0，无可计时样本 | 16.70 / 30.55 / 24.14 |
| 390×844 | 7926.6 | 57，0.9 / 16.2 / 53.3 | 367，0.161 / 0.422 | 25，327.6 | 16/366 | 0，无可计时样本 | 12.41 / 24.69 / 24.69 |

- 另开全新上下文无截图测性能。页面已加载并完成问答，从点击展开前至最后取消后采样。React 19.3.1 生产包仅在 Playwright 响应内给 `commitRoot` 入口和 `flushLayoutEffects` 结束打点，`onCommitFiberRoot` 的计数分别与 61 和 57 次完全一致。计时包括变更前准备、DOM 更新和布局副作用，排除被动副作用和后续绘制。没有使用开发版 React Profiler 或修改磁盘构建。P50 用中位数，P95 用最近秩。
- CDP Tracing 以两个 User Timing 标记限窗，主线程 `Commit` 仅取完整 X 事件。长动画帧按 PerformanceObserver 的 `long-animation-frame` 开始时间入窗并筛选时长，rAF 时间差另列。两种视口的采样帧中均无 img 节点，本次商品使用页面内绘制的示意图，不能推断真实照片解码耗时。JS 堆来自 CDP Performance.getMetrics 的阶段采样，含测试监听开销，未强制 GC。单机单次带探针观测，受调度和追踪开销影响，不能推断泄漏、线上性能、全站布局稳定性或优化收益。
- [展开桌面](dom_1440_open.png) · [手改桌面](dom_1440_manual_500.png) · [语音桌面](dom_1440_voice_500.png) · [结束桌面](dom_1440_after_cancel.png) · [展开手机](dom_390_open.png) · [手改手机](dom_390_manual_500.png) · [语音手机](dom_390_voice_500.png) · [结束手机](dom_390_after_cancel.png)
- [汇总](dom_summary.json) · [卸载复现](dom_unmount_repro.json) · [桌面 DOM](dom_1440_ui.json) · [手机 DOM](dom_390_ui.json) · [桌面计时](dom_1440_perf.json) · [手机计时](dom_390_perf.json) · [桌面追踪](dom_1440_trace.json) · [手机追踪](dom_390_trace.json)。追踪文件仅保留相关事件及时间、进程、线程等字段。复跑时设置 TEMP、TMP、TMPDIR 为产物目录，依次执行 `& $Py .local/resume-eval/dom_perf.py --both` 和 `& $Py .local/resume-eval/dom_summarize.py`。程序在回环地址随机绑定站点和模型替身，退出时均已关闭。

## 实验 E　离线回归与真人测试准备

**E18 复测通过，指定冷启动基准缺失，真人端到端尚未验收。** 用隔离仓库的虚拟环境运行 `python -m unittest discover -s docs/experiments/E18 -v`。首次 5/6 通过，`test_storage` 创建系统临时目录失败。仅将子进程的 `TEMP`、`TMP`、`TMPDIR` 指向本报告目录后原命令 6/6 通过，耗时 0.125 s。覆盖参考文本、误识别、模拟流、未定稿、存储、报告。见 [首跑](e_offline.log) 和 [重试](e_offline_retry.log)。

### 冷启动基准与补充排查

`python -m backend.bench_voice_coldstart` 实际退出码 1，报 `No module named backend.bench_voice_coldstart`。当前提交文件树与本克隆全部本地历史按该路径查询均无结果。**原基准无可报告的指标**，见 [原始日志](e_coldstart.log) 和 [版本检查](e_preflight.json)。

为定位等待发生在哪一段，在隔离仓库另跑 `.local/resume-eval/e_gateway_simulation.py`。使用实际 FastAPI 票据和 `SpeechGateway`、进程内 TestClient、替身引擎，仅在 `engine.start()` 注入等待。无音频、无外网、无推理。用种子 `20261228` 分块打乱等待顺序，各档排除首个预热会话后各计 10 次。共 33/33 会话均收到 ready、finished、关闭码 1000，且引擎释放。下表单位 ms，按最近秩取 P50 / P95，每档 P95 即最大观测值。线程调度和同机负载也计入，不能推算生产冷启动或真人延迟。

| 观测阶段 | 注入 0 ms | 注入 300 ms | 注入 900 ms |
|---|---:|---:|---:|
| 发票据请求至取回票据 | 13.32 / 38.88 | 13.67 / 53.18 | 15.78 / 41.91 |
| 取回票据至进入 WS 会话 | 7.05 / 14.76 | 6.23 / 15.00 | 6.27 / 14.69 |
| 发送认证至 ready | 11.42 / 69.06 | 317.00 / 331.40 | 913.60 / 954.15 |
| 其中引擎启动实耗 | 8.65 / 35.60 | 314.11 / 328.20 | 910.61 / 950.01 |
| 发票据请求至 ready | 33.32 / 117.69 | 334.36 / 378.60 | 953.03 / 989.47 |
| ready 至立即结束并收到 finished | 3.00 / 20.39 | 2.04 / 15.06 | 2.73 / 4.82 |
| finished 至 WS 关闭 | 0.91 / 11.76 | 0.67 / 21.14 | 0.77 / 3.54 |
| 发票据请求至 WS 关闭 | 47.94 / 121.55 | 343.30 / 381.40 | 956.41 / 992.68 |

[逐会话及分组统计](e_gateway_simulation.json) 保留全部样本、均值、极值和分位数。各段分位数不可相加。当前实现先等引擎启动再发 ready，前端随后才连接录音处理器。在 ready 前开口可能丢失开头，需用真人首轮单独验证。

### 本机服务与云端握手

- [预检原始记录](e_preflight.json) 仅汇总扩展名和目录状态。隔离库 `.local/experiments/E18/recordings` 不存在。原工作区 `.local/voice-traces` 有 90 个文件，其中 5 个 WAV。未打开、复制或上传这些文件，无法认定题号、说话人、同源性或可用性。
- 隔离进程未配置正式快照，按清单启用 DashScope、语音和语义预览环境开关，禁用语音日志。本机 `backend.composition:app` 绑定 `127.0.0.1:18789`，`GET /api/v1/features` 返回 HTTP 200，服务正常退出并确认不再监听。实测返回值见下方。

~~~json
{"simulatedCatalog":true,"catalogRevision":"sample-e23c5581e966","agent":true,"voice":true,"voiceMode":"cloud","voiceModel":"qwen-audio-3.1-asr-flash-streaming","voiceLog":false}
~~~

- 用项目指定的百炼推理端点 `wss://dashscope.aliyuncs.com/api-ws/v1/inference` 单独做带认证头、校验证书的握手。TLS 1.3 建连 146.963 ms，从发起连接到 HTTP 101 累计 252.725 ms，成功校验升级响应后发关闭帧。发送 0 个应用帧、0 字节音频。未启动识别任务、创建热词表或调用导购模型。握手成功仅证明当次网络和协议可达，无法据此确认模型权限、额度、定稿或精度。实际适配器在缺少热词表时可能创建资源，见 `backend/infrastructure/dashscope_asr.py:28–48,66–87`。
- 该版本 `backend/composition.py:93` 注入 `preview_transcript`，`backend/presentation/api.py:169–181` 先解析再查询，未发现读取 `KEYMIND_SEMANTIC_PREVIEW` 的代码。仅设置环境变量不能证明语义模型路径已接通。
- **长录音验收受实现限制。** [内存边界回放](e_gateway_limit.json) 通过真实 `SpeechGateway.stream` 和替身引擎逐帧提交零值字节，不生成录音，不按墙钟等待。每帧 3,200 字节。900 帧共 2,880,000 字节，按 16 kHz 单声道 PCM16 对应 90 s，收到 finished。第 901 帧触发 `ValueError:录音过长`，未收到 finished，两个引擎均已释放。见 `backend/infrastructure/zipformer.py:5–7` 及 `backend/infrastructure/speech.py:76,123–136`。另有整条连接 100 s 超时，清单的 02:40 提醒与 3 分钟上限当前无法在同一连续流中验证。需先协调时限和提醒行为，不能将内存回放计作真人正常结束。

### T0–T4 采集位置与缺口

下列是当前提交可插入计时的位置，未采得真人时间线。浏览器用 `performance.now()`，建议新增轮次关联标识，再关联`segmentId`、ASR 修订、请求 ID、筛选与视图修订及目录快照。另记 `store.tsx:726–744` 申请票据、`voice.ts:281,293–313` 开麦、WS 连接与 ready，区分冷启动与预热。服务端仅记录自身耗时。

| 阶段 | 源码位置及可复核定义 |
|---|---|
| T0 末声 | `frontend/public/pcm.js:2–23` 按 1,600 个样本分块，`frontend/src/voice.ts:288,322–340` 在 ready 后接入处理器、收块及发送。从样本序号映射到浏览器时钟，经同意的短样本需复听，标记本次改口最后一个有效语音样本。当前 onset 仅提示发声起点，WS 发送、点击停止和定稿均不能代替末声。 |
| T1 转写 | `voice.ts:308–311,342,219–239,104–111` 收到事件即打点，按段替换、修订去重并保留后续改写。回看定位首次正确且后续未推翻的文本，分段定稿另记。 |
| T2 条件 | `voice.ts:112–140,147–161` 记录防抖、发起预览和返回，`frontend/src/app/store.tsx:173–185` 传入转写、条件与锁。`backend/presentation/api.py:171` 在解析后记录首个可用条件及最终正确条件，并区分规则、模型补充和回退。此版解析、查询合并响应，浏览器无法单独观察解析完成时刻。 |
| T3 查询 | `frontend/src/services/api.ts:11–27` 记录请求发出、JSON 返回、版本核验。`backend/presentation/api.py:174–181` 区分目录查询开销。核对手标条件、总数和有序版本，`voice.ts:161–175` 标记被丢弃的过期响应。 |
| T4 首个稳定正确帧 | `voice.ts:175` 调用 paint，`store.tsx:186–199,860–864` 更新预览，尚未证明已绘制。以 `frontend/src/features/catalog/CatalogGrid.tsx:24–30,131–139` 和 `ProductCard.tsx:70` 为准，在动画帧读取总数与有序 `.product-card[data-id]`，保留截图及后续帧排除回跳。仅近似浏览器可见时间。 |

**E 简历可用状态**　E18 离线回归 6/6 通过，模拟目录下本机功能接口与百炼 WebSocket 握手通过。真人改口正确率、末声至稳定正确候选首帧 P50/P95 和长录音正常结束率待测。

**E-live 待办**　先经同意用同源 WAV 校准时间线，按文件摘要和说话人分组保存。`docs/experiments/E18/evaluate.py:158–162` 默认各题取排序最后一个文件。新样本按说话人及改口句式与历史回归隔离，分别在两种宽度下覆盖多人口音、噪声、弱网、冷暖建连、短长句、数字否定、插话、手改、停顿与断流重开。按同轮 T4−T0 计算分位数，分列超时、从未正确、曾错显、漏帧、误停、漏停、重复提交、字符编辑率、关键词命中、否定方向、预算和最终筛选成功率。

**K 外部试用**　本次没有外部参与者或试用数据。需经同意由独立使用者自行筛选、改口、对比、确认和恢复。每任务一行，恢复沿用任务号，保留未启动者，仅记随机访客号、任务号、启动、匹配、对比、选定、误导与原因，不记身份和原音。启动率按访客去重，对比率分母为已启动任务，选定率限有匹配任务，对比后选定率再限已对比任务。无匹配、主动超预算、严重误导单列，自动回放不计入。

## 可用于简历的表述

**D**　在 96 组延迟、重复与换位回放中，旧结果写回 0/38，重复执行 4/32，失效确认误通过 6/24。错误集中于保留旧回调和同任务连续派发的压力测试。1440×900、390×844 下，筛选与文字预览期间词卡出处顶底最大漂移均为 0.00 px，启动语音时卸载，手动重开后分别下移 23、19 px。

**E**　E18 离线回归 6/6 通过，完成模拟目录的功能检查和百炼 WebSocket 握手。真人改口首帧 P50/P95、长录音达标率及外部用户试用数据待采。不要将替身启动耗时或历史录音回放填入真人模板。

## 复现与交付

所有相对产物链接均以本报告所在的 `C:\Users\33969\Documents\internship\keymindsite\.local\resume-eval\20261228-swarm\lane4_DE\` 为根。脚本原件位于隔离库，另存 [复现脚本压缩包](replay_scripts.zip)。源码环境、样本库、依赖和凭据不随包分发。先在本次隔离目录设置下列环境，按基线表构建和测试，再运行扩展脚本。脚本会覆盖同名实验产物，复跑前请保留本轮证据。

~~~powershell
Set-Location 'C:\Users\33969\AppData\Local\Temp\keymind-swarm\wt-de'
$Py = '.\.venv\Scripts\python.exe'
$env:LANE_OUT = 'C:\Users\33969\Documents\internship\keymindsite\.local\resume-eval\20261228-swarm\lane4_DE'
$env:PYTHONPATH = "$PWD;C:\Users\33969\AppData\Local\Programs\Python\Python312\Lib\site-packages"
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:NO_PROXY = '127.0.0.1,localhost'
$env:KEYMIND_VOICE_LOG = '0'
$env:KEYMIND_VOICE = '0'
$env:KEYMIND_ASR_PROVIDER = 'local'
$env:TMP = $env:TEMP = $env:TMPDIR = $env:LANE_OUT
npm.cmd --prefix frontend run build
node --disable-warning=ExperimentalWarning .local/resume-eval/race_matrix.mjs
& $Py .local/resume-eval/browser_race_audit.py
& $Py .local/resume-eval/browser_race_audit.py --same-task
& $Py .local/resume-eval/summarize_de.py
& $Py .local/resume-eval/dom_perf.py --both
& $Py .local/resume-eval/dom_summarize.py
& $Py -m unittest discover -s docs/experiments/E18 -v
& $Py -m backend.bench_voice_coldstart
& $Py .local/resume-eval/e_gateway_simulation.py
& $Py .local/resume-eval/e_gateway_limit.py
~~~

单独执行 `& $Py .local/resume-eval/e_preflight.py` 会在该子进程启用云端配置、临时监听 18789 并连接百炼进行握手。未配置云端授权时不要将离线结果解释成云端结果。

**交付边界与回退。** 未改动跟踪文件、商品事实、PRD、学习进度或任务勾选。未执行提交、推送或网站发布。本次变更限于隔离副本构建输出、忽略目录下的实验脚本及指定证据目录。无需回退线上或仓库版本，移除本轮脚本与审计产物即可撤销交付，隔离副本的 `frontend/dist` 可由同一提交重新构建。各自建服务均已退出。

# 03 · 实时语音与 Skydive 调度设计

[返回架构总纲](../技术设计与架构.md) · [01 总体架构](01-总体架构与网站嵌入设计.md) · [04 Harness 护栏](04-Harness与安全护栏设计.md) · [07 前端架构与UI交互设计](07-前端架构与UI交互设计.md)

## 本机实现与边界

[装配入口](../../backend/composition.py) 选择唯一的 [SpeechAdapter](../../backend/infrastructure/speech.py)。本机 Zipformer 与[百炼适配器](../../backend/infrastructure/dashscope_asr.py) 都按会话创建独立流。GET /api/v1/features 的 voiceMode 为 local、cloud 或 null，voiceModel 为实际模型名或 null，voiceLog 表示服务端是否启用本机录音留存。

浏览器按 `connecting → listening → finishing` 切换。取得麦克风权限并加载 `pcm.js` 后立即采音。连接阶段仅缓冲最近 20 帧（16 kHz、16 位单声道，每帧 100 ms，共 64,000 字节），满时淘汰最旧帧。收到 `ready` 后开始计时，按序补发后实时发送。连接超时、取消或断连均立即丢弃缓冲并停止采音，迟到的事件无效。进入定稿即释放音轨，保留连接等待尾句。

网关核销一次性票据后并行监听断连、发送 PCM、读取识别事件。收到 cancel 或断连即关闭上游。正常 finish 等尾句与上游完成信号后才发 finished。前端仅在 final 识别尾部口令，剥离后仍检查换位与手选保护。出现故障保留转写，禁止跨通道重试。

测试阶段默认留存。网关成功核销票据后创建随机 32 位十六进制编号，`ready.voiceTraceId` 供预览和正式请求关联。只关联 15 分钟内本进程创建的记录，重播不重复记录 Agent 结果。收到 PCM 即写 WAV，按分段编号合并最终或最新转写，最近一次有效预览或核验更新条件摘要。元信息初始为 `recording`，结束为 `completed`，主动取消为 `cancelled`，异常断连、超时或上游失败为 `error`。取消及异常保留服务端已收到的音频和事件。只在浏览器缓冲、尚未送达的声音不会落盘。设置 `KEYMIND_VOICE_LOG=0` 后不创建记录，回听接口也不注册。清理见[维护手册](../上线与维护.md)。

显式选择百炼时默认使用 `qwen-audio-3.1-asr-flash-streaming`。仅对该模型设置 [max_sentence_silence](https://help.aliyun.com/zh/model-studio/qwen-audio-asr-streaming-client-events) 为 300 ms。静音断句只产生分段定稿，整轮提交仍由停录或尾句口令控制。

[Skydive](../../frontend/src/voice.ts) 先更新字幕。纯停顿词和只追加停顿词的增量不发请求，起音仅更新电平。未完成的改价、异常前导零及犹豫尾句暂不预览。离线规则预览保留完整条件的微任务快查和其他增量的 160 ms 防抖。实际时延和测量边界见 [E18](../experiments/E18/README.md)。

### E19 主站预览

开麦时读取 `features.semanticPreview`。关闭时走原 JSON 预览。开启时先发规则快照，遇到否定、模糊说法或未解析的内容再请求模型。停录时[意图判断](../../frontend/src/app/commands.ts)允许“适合办公用”等用途陈述进入语义筛选，咨询、推荐及尚未处理的操作仍走各自入口。

- [semantic_schema.py](../../backend/infrastructure/semantic_schema.py) 只依赖 Python 标准库，集中声明品类字段、枚举、别名、推断示例和金额映射。类型和枚举固定在提示前缀，BM25 默认最多召回 5 个相关字段的词例。
- [speech_preview.py](../../backend/infrastructure/speech_preview.py) 负责确定性规则及原文位置。规则匹配、剩余文本判断和并列偏好高亮共用 `PREFERENCE`。
- 主站与 E19 共用[原词证据判定](../../backend/domain/semantic_evidence.py)。数值按字段类型和原词附近的上下限判断，区间两端共用同一维度的追问。每版转写独立记录显式原词区间，拒绝位于其前的旧值。清除后只接受起点不早于清除词末尾的新显式证据。命中同一词的多项推断从字段声明汇总到 `sharedHints`。
- [semantic_preview.py](../../backend/infrastructure/semantic_preview.py) 负责按需请求模型、读取流、校验补丁并融合规则。HTTP 客户端只在所属事件循环中复用，切换循环或客户端已关闭时重新建立。

模型用 SSE 发送 NDJSON，每行包含筛选字段 `f/v/w/s`、澄清提示 `a`、术语查询 `q` 或实时指令 `cmd`。金额仅用 `minYuan/maxYuan`，后端校验后按 `round(v * 100)` 转分。每个字段须在当前品类中合法、未锁定且原词能精确定位。取消无线清除限制，不要无线限定有线。每次筛选仍由目录查询执行，整包计价和商品事实由业务层决定。

启用语义预览时，`filter_text` 遮住的问句也会触发同一次模型请求，“预算无线”歧义仍优先返回提示。模型读取整轮原文，筛选证据只在遮罩后的文本中定位。如果规则已经解析完所有条件，仅因追问而启动的流不再接受筛选字段。独立的 `{"q":"98配列"}` 行仅提供去除首尾空白后 1 到 120 字的查询词。[预览接口](../../backend/presentation/api.py)直接调用共享的 `Knowledge.retrieve` 跨品类检索，复核有效性并清洗展示字段，不调用 `RAGAgent`。同一条流中查询词未变时复用词卡，筛选未变时复用候选。

试听和对比复用同一条语义流。模型先输出独立的筛选变更，只为最新一条有效指令输出 `{"cmd":"play","target":"左","w":"听一下左边那个"}` 或 `{"cmd":"compare","targets":["第1款","第2款"],"w":"第一个键盘和第二个键盘对比一下"}`。指令本身不生成筛选字段。即使问句被遮罩，后端也在完整转写中核对 `w` 的最后一次连续匹配。

`POST /api/v1/catalog/preview/stream` 可传 `compareIds`，按左右顺序提供两个版本编号。优先取可见的实时对比卡，其次取本轮未换位的手选对比页，其他情况传 `[]`。服务端在当前预览页和有效双列中优先核对编号或唯一完整商品名，再按序号查本页、按左右查双列。SSE 的 `snapshot.voiceAction` 可触发试听（`play`）、显示双列（`compare`）或提示澄清（`clarify`），字段见[接口契约](06-接口契约与演进路线.md)。

浏览器跳过 `spanStart` 早于消费水位的试听和对比。执行成功后，Skydive 用转写段编号和段内偏移记录 `spanEnd`，同一条流的后续帧仍按该请求的原文位置去重。每次请求前按各段最新长度重算可选的 `commandOffset`，段间的中文逗号各计一个码点。转写变短时，段内偏移最多取当前段长，下一段重复同一句话即使恰好复用旧 `actionKey` 仍可执行。澄清不推进水位，开始新一轮或回滚本轮时清零。

试听优先使用卡内播放器，麦克风持续传帧。实时对比卡与知识卡共用语音条上方的一个位置，后到的新卡优先。只有点击「写入手选」并确认后才替换手选。停录不重放已处理的指令，混合口述中变更的条件仍须确认。

语义模式下每段最多发两次临时预览。空闲时对普通增量做 180 ms 尾沿防抖，完整规则可提前发出。已有请求时只留最新一条续说，等当前请求结束再发。明确改口、有效定稿、手改、撤销、取消和换位可抢占旧请求并清空待发项。定稿不受临时额度限制。停录时可等待或复用全文与修订号一致的定稿。仅当需要确认筛选且没有可复用的定稿时，才重新请求预览。

浏览器每帧核对请求标识与修订号。规则和模型都以开麦时的条件及手动锁为基准重算全文。`confirmedCriteria` 在等待、错误降级及带指令的完成帧中补齐本轮尚未涉及的条件，目录按补齐后的条件查询。规则、锁定项和本轮已验证的模型字段优先，包括明确清除。浏览器保留值未变的高亮，遇到缺少已确认字段的非改口临时帧时保留上一组条件与候选。条件不变不推进修订号，一次预览至多增加一个撤销步骤，不写入任务历史。

临时和定稿模型请求总时限分别为 2.5 秒和 5 秒，心跳不续期。超时或传输失败时保留最后一份补齐的快照。正常结束时，无指令的流使用整轮解析结果。带指令的流在 `semanticPending=false` 的完成帧保留 `voiceAction` 和补齐后的筛选，避免模型漏提旧条件导致同一序号改指另一款。

解析器逐行跳过无效数据，后续合法字段仍可生效。上游传输、超时或 I/O 故障触发降级告警，只记录异常类型和适用的 HTTP 状态码。内部程序错误继续抛出。

## 1. 为什么实时语音是一级能力，但必须与 Agent 业务解耦

KeyMind 的核心体验是**“边说边筛、随时改口”**：用户不必填表或说完一整段才看到候选，说“五百以内、必须无线”时候选立即收窄，紧接着插话“不对，改到四百五，取消无线”时，页面立即作废旧结果并切到新条件。

**历史实验教训（详见 [归档 E16 实验](../archive/experiments/16-四组调度业务闭环.md)）**：
- 在旧架构中，把 MiniSkydive / Open Skydive 调度模块硬塞进单体前端页后，连续改口依然失败（`5/7`），根本原因不是调度器本身，而是**前端页面把“前一句语音刚触发的自动刷新”误当成外部页面变动，触发了版本锁拦死第二句**。
- 新架构彻底解耦：**语音采音、流式转写、Skydive 双工打断与草稿合并全部收口在“实时语音输入调度层”**，对外只向 `Orchestrator` 输出带明确语义状态与单调 `revision` 的标准事件。

## 2. 实时语音与 Skydive 调度架构

```mermaid
flowchart LR
    Mic["浏览器麦克风\n16kHz PCM / AudioWorklet"] --> VAD["语音活动检测\n起音 / 电平"]
    Mic --> ASR["流式识别适配器\n增量 partial + 句末 final"]
    VAD --> HUD["语音浮窗"]
    ASR --> Sched["Skydive 风格双工调度器\n去重 / 合并 / 改口抢占"]
    Manual["文字与手动控件接管"] --> Draft["统一输入草稿\nutteranceId + criteriaRevision"]
    Sched -->|"稳定增量预览（只读）"| FastPreview["快速只读预览通路\n直达确定性查询引擎"]
    Sched -->|"定稿 / 复杂改口 / 混合提问"| AGUI["AG-UI 正式轮次\nOrchestrator → MainAgent"]
    Sched -.->|"检测到打断/改口"| Cancel["Abort / Cancel 信号\n立即中止旧预查与旧 Agent 轮次"]
```

## 3. Skydive 调度借鉴与适配边界

结合对 **Open Skydive 0.6.4**（轮次管理与临时判定限流）和 **MiniSkydive 0.2.0**（增量草稿与提前预查）的源码调研与对照验证，KeyMind 采用“取其调度机制、去其桌面控制”的清晰边界：

| 能力 | 借鉴 Skydive 的机制 | KeyMind 的定制约束 |
| :--- | :--- | :--- |
| **流式增量与防抖** | 对连续到达的 `partial` 转写做去重、防抖和稳定性过滤，避免每个字都触发模型请求 | 半个数字（如“五百……”）或犹豫词（“先等等”）只更新转写字幕，不改条件 |
| **双工打断（Barge-in）** | 检测到明确改口（“不对”“取消”）时立即作废旧请求，普通起音不打断 | 区分同轮语音刷新与手动换位、手选，避免用前一句的更新拦截后一句 |
| **提前只读预查** | 在说话停顿或稳定增量处可提前发起只读查询，把“改口到候选上屏”的 P95 压到最低 | **预览严格只读**：不得写入历史、不得提交选定、不得覆盖手选；且预览只走确定性查询，不触发 `RAGAgent` |
| **不引入的部分** | 桌面屏幕截图、OCR、全局鼠标键盘接管、跨应用控制 | KeyMind 拥有站内结构化 DOM 与权威目录，绝不靠截屏猜商品价格或位置 |

## 4. 关键状态机与防乱序机制

### 4.1 双修订号设计（彻底解决“插话改口冲突”）

为了同时做到“连续语音改口不被自己拦死”与“用户手动点选绝不被旧语音覆盖”，将修订号拆为两个独立字段：

- **`criteriaRevision`（筛选条件修订号）**：每次有效条件变更递增。同一语音会话内连续说“500 以内 → 改到 450”，后者允许在 `criteriaRevision` 上顺延演进，并携带 `abort(prev_request_id)` 令 500 元的慢响应自动失效。
- **`viewActionRevision`（手选/位置视图修订号）**：仅在用户手动增删手选对比、交换左右列或切换页面品类时递增。涉及位置指代（如“选左边这把”“把右边加入对比”）的语音命令，必须严格核对 `viewActionRevision` 一致；若说话期间用户手动换位，立即暂停执行并展示两个具体型号请用户澄清。

### 4.2 取消与接管语义

| 用户操作 | 系统行为 |
| :--- | :--- |
| **连续改口**（“500 以内”→“不对，450”） | 调度器发射 `cancel` 中止在途旧请求，丢弃旧成功与旧错误响应，按 450 重查 |
| **手动接管**（手改预算或点掉某个标签 ×） | 立即生效并记录该字段的手动位置，后续重复转写不得把旧语音值盖回手动字段 |
| **切换打字** | 立即停止麦克风采集并释放音轨，将当前有效草稿保留到文字输入框，等待用户编辑或发送 |
| **取消整轮** | 停止录音、取消所有在途请求，将筛选条件完整恢复到开麦前的已确认快照，不写历史 |
| **ASR / 语音服务故障** | 明确提示语音暂不可用，自动展开文字输入框，**绝不静默把音频转发给未告知的第三方服务** |

前端界面表现层（`VoiceHud` 浮动工作台）负责将上述状态可视化为声学电平律动、已定稿/增量双层字幕、手动锁定标记与单手撤销/转文字/取消操作簇，详见 [07 前端架构与UI交互设计](07-前端架构与UI交互设计.md)。

## 5. 语音识别引擎的可插拔设计

识别层抽象为统一的 `SpeechAdapter` 端口（输出标准事件 `{utteranceId, segmentId, revision, text, isFinal, audioSpan}`），使引擎可按实测数据独立替换而不影响 `MainAgent` 或查询引擎：

- **端云双轨适配**：支持服务端流式 ASR（如百炼 `qwen3-asr-flash-realtime` / `qwen-audio-3.1-asr-flash-streaming` / `fun-asr-realtime` / `paraformer-realtime-v2`）或本机/端侧流式模型（如 Zipformer），通过独立语音网关隔离连接并发与音频缓冲。
- **核心验收指标**：在准确率和硬条件零违规的前提下，以**“末声/改口说完 → 正确候选首帧绘制”的 P95 时延**与**每成功任务总成本**作为引擎选型依据。
- **实验择优边界（不留冗余实验模块）**：四款云端模型与本地路径的横向评测仅作离线/真人对比选型，选出最优方案后直接通过环境变量 `KEYMIND_ASR_PROVIDER` 与 `KEYMIND_ASR_MODEL` 固定生产配置；**不在业务代码里额外保留多路并行试验模块或自动对比框架**。

## 6. 已知性能瓶颈与优化方向：语音大模型冷启动慢

> **当前状态**：已完成本机 P0/P1 冷启动优化与离线回归（见 [TASKS.md](../TASKS.md)），落地独立启动预热调度模块 [warmup.py](../../backend/infrastructure/warmup.py)（并发预热 Zipformer 静音尾帧、百炼热词表 ID、Qdrant 向量索引与连接池、语义预览连接池与 1-token 前缀）、前端 [SpeechAdapter](../../frontend/src/voice.ts) 麦克风采音与票据/WS 并行建连（40 帧 / 4 秒缓冲，后端队列 64 帧）及可复现离线基准 [bench_voice_coldstart.py](../../backend/bench_voice_coldstart.py)（5 轮中位数：模拟开麦就绪 `-62.5%`、模拟 LLM 首包 `-81.5%`、本机 Qdrant `-90.0%`、本机 Zipformer 首窗 `-38.7%`）；真实云端 P95 与机房就近部署待线上复测，未推送、未发布。

### 6.1 瓶颈拆解（按语音全链路定位）

语音交互的首轮冷启动慢往往不是单一环节导致，而是 **ASR 建连/模型初始化 + 语义预览 LLM 首包 + 知识向量冷缓存** 三段串行叠加：

1. **云端流式 ASR 首次开麦建连慢**（[dashscope_asr.py](../../backend/infrastructure/dashscope_asr.py)、[speech.py](../../backend/infrastructure/speech.py)）：
   - 每次开麦 `DashScope.open()` 均新建 `Client` 实例；未配置 `KEYMIND_ASR_VOCABULARY_ID` 时，首次 `CloudStream.start()` 会**同步阻塞**调用 `provider.vocabulary()`（发起 HTTPS REST `tables.list`，缺失时甚至 `tables.create`），完成后再串行建立百炼 WebSocket（TLS + WS 握手 + `session.start()` / `session.update`），全部结束才下发 `ready`；
   - 浏览器端（[voice.ts](../../frontend/src/voice.ts)）在 `connecting` 阶段仅缓冲最近 20 帧（2 秒），若冷启动建连叠加网络抖动超过 2 秒，首句开头音频可能被淘汰。
2. **本机 Zipformer（ONNX）首轮推理冷启动**（[zipformer.py](../../backend/infrastructure/zipformer.py)）：
   - `Zipformer` 单线程（`inter_op = intra_op = 1`）加载 `encoder / decoder / joiner` 三个 int8 ONNX 模型；进程刚启动后的首次 `OnlineDecoder._predict()` 与首个音频编码窗口会触发 ONNX Runtime 图优化、算子缓存填充与内存页冷缺页，导致首轮识别明显慢于后续热轮次。
3. **语义预览 LLM 与知识向量首请求冷启动**（[semantic_preview.py](../../backend/infrastructure/semantic_preview.py)、[retrieval.py](../../backend/infrastructure/retrieval.py)）：
   - `SemanticPreviewer._get_client()` 仅在收到第一条语音语义预览请求时才懒创建 `httpx.AsyncClient` 并建立 TLS 连接；
   - 系统提示词 + 品类 Schema 前缀较长，首轮请求若未命中上游 Prompt Prefix KV Cache 或命中上游冷实例，TTFT（首 Token 时间）显著拉长，甚至逼近临时帧超时上限 `provisional_timeout = 2.5s` 触发降级；
   - 语音中追问术语触发 `Knowledge.retrieve()` 时，若 `.local/vectors/` 本地缓存尚未预热，首次对 78 条词卡分批编码需约 `3.33s`（见 2026-12-25 实测记录）。

### 6.2 可行优化方案

| 优先级 | 优化方向 | 具体实施思路 | 预期收益 |
| :--- | :--- | :--- | :--- |
| **P0（最高优先）** | **热词表 ID 前置固化与服务启动期预热** | ① 生产环境直接配置 `KEYMIND_ASR_VOCABULARY_ID`，并在 FastAPI `lifespan` 启动钩子中完成热词表校验/缓存，彻底消除首次开麦时的同步 REST 请求；② 启动时即初始化 `SemanticPreviewer` 与 `Embeddings` 的 `httpx.AsyncClient`（开启连接复用/keep-alive）并异步预热 `.local/vectors/` 向量索引；③ 本机 Zipformer 在 `Local.__init__` 加载后同步执行一帧静音假推理，把 ORT 首次算子初始化提前到启动期 | 砍掉首次开麦与首轮语义/知识请求的进程内冷初始化与热词 REST 阻塞 |
| **P0** | **前端开麦并行建连 + 适度扩大缓冲** | ① 用户点击开麦时，将“浏览器申请麦克风权限 + 加载 AudioWorklet（`pcm.js`）”与“请求 `/api/v1/voice/ticket` + 建立 `/api/v1/voice/stream` WebSocket 并启动上游 ASR 会话”改为**并行执行**，用前端采集准备时间遮盖后端 WS 握手时间；② 评估将 `connecting` 阶段环形缓冲从 20 帧（2 秒）适度提升至 40–50 帧（4–5 秒） | 显著缩短从点击开麦到 `ready` 的体感等待，避免冷启动慢时吞掉开头半句 |
| **P1** | **LLM 长连接保活、Prompt Prefix 缓存与流式切分** | ① 保持语义预览系统提示词与品类枚举前缀严格稳定（把动态变量全部放到 `user` 消息尾部），最大化命中 DeepSeek / 百炼上游 Prompt Prefix Cache；② 服务启动后或低峰保活期可选发送轻量预热请求，维持到模型网关的温连接；③ 结合确定性规则层继续保证“0 ms 首帧即时反馈”，降低用户对 LLM 首包的等待感 | 压低首次语义预览 TTFT，减少首轮触发 2.5s 超时降级的概率 |
| **P1** | **网络就近部署与模型冷/热启动 P95 复测** | ① 预览/生产主机优先选择与百炼 ASR（北京/杭州）及模型接口同地域或低 RTT 机房，降低 TLS/WS 建连往返时延；② 补充记录“点击开麦 → `ready`”“首句末声 → 首条候选上屏”的冷启动与热启动分离 P50/P95 埋点，按实测数据在 `qwen-audio-3.1-asr-flash-streaming`、`fun-asr-realtime`、`qwen3-asr-flash-realtime` 间择优并按需调整超时阈值 | 用客观冷/热启动数据驱动选型与机房部署，避免盲目调参 |

## 7. 已知体验问题与优化方向：录音过程中实时 RAG（知识卡）跳动

> **当前状态**：已完成本机修复与双视口回归（见 [TASKS.md](../TASKS.md)），落地后端 `knowledgeOffset` / `w` 原文区间定位与术语归一化、前端独立状态机 [knowledgeState.ts](../../frontend/src/features/voice/knowledgeState.ts) 及固定语音条高度（1440 / 390 px 实测词卡位移 `0.00 px`），未推送、未发布。

### 7.1 根因定位（内容/状态层 + 视觉布局层）

1. **流式 `partial` 帧未稳态即触发 RAG，查询词微漂移引发内容乱跳与闪空**（[semantic_preview.py](../../backend/infrastructure/semantic_preview.py)、[api.py](../../backend/presentation/api.py)）：
   - 录音进行中每次 `partial` 增量都会带整轮转写重算语义预览，半句口语或 ASR 改字会导致模型产出的 `{"q": "..."}` 频繁微变（如 `"98"` → `"98配列"` → `"98配列是什么意思"`，或同音错字修正前后的切换）；
   - 服务端仅按 `query != last_query` 精确比较，每次字符串微变都重新执行 `Knowledge.retrieve()`，容易先返回 `status: "empty"` 再切回 `status: "ok"`，或召回不同词条来回切换。
2. **缺少原文位置水位锚定 + DOM 暴力重挂载，导致关了又弹、抢浮层与闪烁**（[store.tsx](../../frontend/src/app/store.tsx)、[VoiceHud.tsx](../../frontend/src/features/voice/VoiceHud.tsx)）：
   - 与 `play` / `compare` 指令不同，`knowledgeQuery` 尚未记录原文区间（`spanStart / spanEnd`）和消费水位；用户继续口述后续筛选条件时，只要模型把前面问过的术语换个写法再吐一次，[store.tsx](../../frontend/src/app/store.tsx) 就会判定 `knowledgeCard.query !== lastKnowledgeCard.current?.query`，从而重置 `dismissedKnowledgeQuery` 并强制切回 `overlayKind = "knowledge"`（即使刚关闭词卡或正停留在对比/试听卡）；
   - [VoiceHud.tsx](../../frontend/src/features/voice/VoiceHud.tsx) 中 `VoiceKnowledgeCard` 使用 `<section key={card.query}>`，查询词每次微变都会卸载并重建整块 DOM，造成视觉闪烁与滚动条重置。
3. **底部 Flex 锚定布局导致知识卡被语音条高度变化顶着上下跳**（[composer.css](../../frontend/src/features/compare/composer.css)）：
   - `.command-dock` 为 `position: fixed; bottom: ...; flex-direction: column`，`.voice-knowledge-card` 紧贴在 `.voice-popover` 正上方；
   - 录音期间，下方 `.voice-popover` 的实时转写不断折行、条件标签（`VoiceChips`）动态增减折行、`voice-inline-hint` 与 `· 语义识别中` 频繁显隐，造成底部语音条自身高度持续抖动，进而直接把上方的知识卡整块往上顶、往下掉。

### 7.2 可行优化方案

| 优先级 | 优化方向 | 具体实施思路 | 预期收益 |
| :--- | :--- | :--- | :--- |
| **P0（最高优先）** | **RAG 触发稳态化（去抖 + 仅稳定帧/防闪空）** | ① 将实时知识卡触发时机收敛到**句段 `final` 帧**，或在 `partial` 阶段要求归一化后的 `q` 连续稳定（如去抖 300–400 ms / 连续两帧一致）再调 `Knowledge.retrieve()`；② 处于 `partial` 临时帧且当前已有有效词卡时，若新查询命中 `status === "empty"` 则静默忽略，仅在 `final` 稳定后确认无据才展示缺依据提示 | 彻底消除半句口语与 ASR 改字引起的词卡乱跳和闪空 |
| **P0** | **查询归一化 + 原文区间水位 + 稳定 DOM 渲染** | ① 让模型同步输出追问原话 `w` 并由后端定位 `spanStart / spanEnd`（对齐 `voiceAction` 消费水位机制），前端维护 `knowledgeOffset` 与已关闭区间，历史追问在后续续说中绝不重弹、不抢占当前对比/试听浮层；② 检索前对 `q` 做归一化（去首尾空白与“呢/吗/是什么意思”等虚词），前端按命中的 `passageId` 集合去重——词条未变时只更新文案不切卡；③ 移除 `VoiceKnowledgeCard` 上的 `key={card.query}`，改用原地更新平滑过渡 | 消除词卡反复弹出、抢浮层与 DOM 重建闪烁 |
| **P0** | **固定语音条高度或解耦知识卡定位（消除上下跳动）** | ① 在 [composer.css](../../frontend/src/features/compare/composer.css) 中给 `.voice-popover` 的字幕区与状态提示行设定固定最小高度与最大行数（如固定 2–3 行并在内部自动滚动至末尾），避免语音条高度随每个字实时抖动；② 桌面端可进一步将 `.voice-knowledge-card` 锚定到固定基线或独立侧边浮层，使知识卡位置完全不受底部语音条高度变化影响 | 录音期间知识卡位置纹丝不动，阅读体验稳定 |

# KeyMind 产品任务

这里只追踪产品交付。个人学习进度见 [学习看板](../learn/README.md)。需求以 [PRD](PRD.md) 为准，架构以 [技术设计与架构](技术设计与架构.md) 为准。

---

## 商品资料采集（2026-12-25 待做）

- [x] 记录 [商品视频批量采集方案](technical/11-商品视频批量采集方案.md)、12 月 24 日的本机断点、已试渠道和回归样本。采集已暂停。
- [ ] 先以 10 条已有视频验证队列、缓存校验、AV/BV 去重、分 P 识别、断点续跑和按缺项批量下载。
- [ ] 批量导入并校验已有 6 份 SRT，补查未检出的 4 条，实测插件批量导出能力，登记无字幕原因。
- [ ] 按型号、版本和装机配置批量分段，复核键声、外观和文字，输出可检索标签、缺项表及第二轮补采队列。
- [ ] 记录每小时通过复核的配置数、人工耗时和各细类完整率，依据小批结果再扩大规模。发布仍单独验收 V09。

## 今晚待办（2026-12-24）

> **一句话目标**：用真机麦克风择优固定语音模型并优化 KeyDive（V04）边说边筛，再拿 3–5 款真实三品类小样跑通 `backend.release` 上线门禁（V09）。

| 今晚 Todo | 具体怎么做 & 怎么算完成 |
| :--- | :--- |
| **1. 语音模型择优** | 在 `.env` 配好 `DASHSCOPE_API_KEY`，依次切本地 Zipformer 与百炼云端（`qwen3-asr-flash-realtime` / `qwen-audio-3.1-asr-flash-streaming` / `fun-asr-realtime` / `paraformer-realtime-v2`），用同一组话术测热词命中与延迟，选定后写死 `KEYMIND_ASR_PROVIDER` 和 `KEYMIND_ASR_MODEL`。 |
| **2. 验收 V04 & 优化 KeyDive** | 开麦连续说“五百以内” → “必须无线” → “不对，最高改到四百五，取消无线要求” → 说话途中手改预算锁住 → “说完了”；确认字幕/标签/候选三联动、不误触发、旧结果不覆盖。有需要顺手优化 [voice.ts](../frontend/src/voice.ts) 后跑 `node --test frontend/voice.test.mjs`。 |
| **3. 做首批真实小样数据** | 在 `.local/intake/` 放键盘 / 键帽 / 轴体各 1–2 款真实样本，填 `frozen.json`、`evidence.json`（`simulated: false`、官网/旗舰店有效价、同版图/录音/dBA/曲线）和 `knowledge.json`（`published`、`sourceId + passageId` 唯一，契约见 [上线与维护](上线与维护.md)）。 |
| **4. 跑通 V09 门禁验证** | 执行 `.venv/Scripts/python -m backend.release check .local/intake/frozen.json .local/intake/evidence.json .local/intake/knowledge.json` 先全过；再故意制造一项缺项/错版，确认报错并阻断构建（见 [release.py](../backend/release.py)）。 |

---

## v2.0 架构重构与分阶段落地（对标 Globex 技术栈 · 进行中）

### 文档与架构定型（已完成）
- [x] 将旧版冗余技术文档（原 00–22）、旧 PRD 与 E01–E17 历史实验完整归档至 [docs/archive/](archive/README.md)。
- [x] 重绘清晰直观的 [系统总体架构图](technical/01-系统总体架构图.svg)，确立“网站宿主 + 实时语音/Skydive + AG-UI/Orchestrator + MainAgent + 统一 Harness + QueryAgent / RAGAgent + 权威只读数据层”五层架构。
- [x] 重构精简版 [PRD](PRD.md) 与 [技术设计与架构](技术设计与架构.md)，收敛为 7 篇高内聚专题（`docs/technical/01–07`），新增 [07-前端架构与UI交互设计](technical/07-前端架构与UI交互设计.md)。

### Phase 1 · 确定性查询引擎与数据契约（本机样例已验证）
- [x] 建立 Python + FastAPI 后端骨架与 DDD 分层目录（`presentation / application / domain / infrastructure`）。
- [x] 实现商品目录数据模型与 `CatalogQueryUseCase`（整数分 `Money`、官网优先官方参考价、轴体整包计价、硬条件未知不放行、同级偏好并排取舍）。
- [x] 使用 1000 款测试版本跑通手动总览与 D 版双列对比，通过 PRD **V01、V02、V03** 及原 **T01–T05** 回归。

### Phase 2 · MainAgent + 双子智能体 + 统一 Harness（DeepSeek 冒烟通过，待正式资料与向量验收）
- [x] 接入 AgentScope 2.x 与 AG-UI 流式协议（`POST /api/v1/ag-ui/run` + SSE + 取消接口）。
- [x] 实现 `MainAgent`、`task_dispatch`（`SubAgent as Tool`，上下文隔离与同轮并发）以及 `QueryAgent`、`RAGAgent`。
- [x] 实现共享会话级 `HarnessToolMiddleware` + `ToolResilienceMiddleware`（Pre-Call 权限/顺序硬拦截、In-Call 超时熔断取消、Post-Call Schema/`LoopDetector`/L3 注入过滤/服务端 ID 与出处强核验）。
- [x] 支持带代码块的结构化回复、脱敏核验诊断和基于本轮事实的中文导购结论，经 AG-UI `text.delta` 展示。
- [x] 移除哈希向量，接入可选兼容 Embeddings、Qdrant 与 BM25/别名回退。新增[显式冒烟入口](../backend/smoke_live.py)及离线协议回归。
- [x] 通过 DeepSeek 官方接口运行 V03、V05、V06、V07 真模型冒烟。修复后连续两轮全部通过，凭据只用于联调进程。
- [x] Phase 3 用百炼 text-embedding-v4 实测返回 1024 维向量。未配置或接口不可用时回退到 BM25 与词卡别名。
- [x] 实现审核知识快照读取、独立撤销清单及引用回查。临时夹具已验证本地模型替身的 RAG 检索和撤销后重放。
- [ ] **【正式知识库替换与真人验收】** 保持 `Knowledge` 与 `RAGAgent` 契约不变，在 `store.snapshot()` 接入已审核知识库快照（替换 16 张样例词卡），验收 PRD **V03、V05、V06、V07**。

### Phase 3 · 实时语音与 Skydive 双工调度（代码与自动测试已完成，待真人检查择优）
- [x] 服务与冒烟入口读取根目录可选 `.env`，进程变量优先。新增[百炼小规模自测](../backend/smoke_cloud.py)，Qwen 真接口接收 400 毫秒静音并正常结束。
- [x] 接入百炼三种模型、术语上下文与热词表，展示实际通道。桩测覆盖增量、定稿、取消、断连和资源释放。Fun-ASR 与 Paraformer 未调用付费接口。
- [x] 「说完了」「结束语音」「就这些」在尾句定稿时停录，收到 finished 后提交一次。仅有口令不提交。浏览器在 1440 和 390 像素宽度通过模拟语音复测。
- [x] 普通模式按开关保存 WAV、转写、预览及 Agent/Harness 核验结果。验证取消、关闭开关、跨模式关联、临时模式零写入与 SSE 重读去重。清理见[维护手册](上线与维护.md)。
- [x] 复现旧实验测试找不到 matrix-main.jsonl 的问题，修正归档路径和 UTF-8 解码。运行 `.venv/Scripts/python -m unittest discover -s demo/experiments` 通过。
- [ ] **【实验择优 · 不留代码模块】** 用真人麦克风短句对比三款百炼云端模型与本地 Zipformer 的热词命中、误触发率及改口绘制 P95，选出最优项后直接通过 `KEYMIND_ASR_PROVIDER / KEYMIND_ASR_MODEL` 固定配置。
- [x] 落地独立 `SpeechAdapter` 与 Skydive 风格双工调度层（流式转写防抖、打断取消、只读快速预览）。
- [x] 实现 `criteriaRevision` 与 `viewActionRevision` 双修订号分离，彻底解决历史 E16 的同轮自动刷新误拦截，同时守住手选与换位保护。
- [ ] 验收 PRD **V04、V08**（边说边改口不被旧响应覆盖、改口绘制 P95、本机 90 天恢复与临时模式零统计；纯实验对比选定最优后直接配置锁定，不留冗余实验模块）。
- [x] **【前端架构与 UI 重构 · 按 07 专篇落地】** 引入 Tailwind CSS v4 + Design Tokens，将 `frontend/src/main.tsx`（1205 行单体）拆分为 `styles / services / app / features / components` 分层，落地滑出式导购/详情抽屉、Skydive 语音 HUD 与非阻塞弹窗，并通过 `frontend/voice.test.mjs` 与 `backend/test_browser.py`（1440px / 390px）回归。

### Phase 4 · 真实首发数据核验与上线（工程回归通过，未上线）
- [x] 完成 [V09 检查与构建](../backend/release.py)。核对冻结清单、适用规格、官方报价、同版媒体、声级与审核摘录，失败不写目标修订。
- [x] 完成只读快照加载、标识、媒体访问、原子指针切换与回退。独立撤销清单跨修订生效。操作见[维护手册](上线与维护.md)。
- [x] 详情、手选双列和导购共用实物图、压力曲线及录音控件。复测互斥播放、音量与实测值独立、失败重试和反馈入口。
- [ ] **【真实首发采集与正式商品快照替换】** 冻结真实键盘、键帽、轴体首发清单，补齐同版官网标价、实物图、站内实播录音、实测声级与轴体曲线，通过 `store.snapshot()` 替换 `.local/sample.db`。
- [ ] 运行 `backend/release.py` 完成首发全量核验门禁并通过 **V09**（任一缺项或混入虚构样本阻断发布），经真人核心任务验收与发布授权后上线。

---

### v2 本机验证记录

#### Phase 4 本地离线回归

- `node --test tests/search.test.js` 10/10，`node --test frontend/voice.test.mjs` 4/4。`pnpm --dir frontend run build` 类型检查通过，Vite 转换 343 个模块。
- `.venv/Scripts/python -m unittest discover -s backend -p "test_*.py"` 31/31，无跳过。仅在测试进程设本地 ASR、关闭语音日志及云端向量。原有 26 项和新增 5 项通过。[发布测试](../backend/test_release.py) 覆盖单项阻断、构建不覆盖、回环模型替身与 FastAPI 引用复核、媒体 Range、错误指针隔离和跨回退撤销。
- `python -m backend.test_browser` 在 1440 × 860 和 390 × 860 通过。修正旧导购按钮、消息区与选定标识的定位，复测正常输入、空结果、重置、换款、抽屉提示及模拟媒体。校验导购历史的左右媒体编号，D 版调音量后声级行不变，播放异常提交后仍能原位重试。
- 测试只用临时目录、联调样本、回环服务和媒体事件替身。没有核验真实官网、真实照片、曲线、录音可听性、真人麦克风、云端模型或线上环境。未推送、未发布。

#### 07 前端模块化重构

以下命令均在仓库根目录执行。

| 命令 | 本机结果 |
| --- | --- |
| `pnpm --dir frontend install` | 依赖已是最新，安装检查通过 |
| `pnpm --dir frontend exec prettier --check "src/**/*.{ts,tsx,css}"` | 全部匹配文件格式检查通过 |
| `pnpm --dir frontend run build` | TypeScript 检查通过，Vite 转换 343 个模块并生成 `frontend/dist` |
| `node --test frontend/voice.test.mjs` | 4/4 通过，含服务端补齐默认字段后仍能一步撤销的新增用例 |
| `node --test tests/search.test.js` | 教学检索基线 10/10 通过 |
| `.venv/Scripts/python -m unittest discover -s backend -p "test_*.py"` | 首次 25 项通过、1 项本地语音套接字测试跳过。仅在复测进程设置 `$env:KEYMIND_ASR_PROVIDER='local'` 和 `$env:KEYMIND_VOICE_LOG='0'` 后，26/26 通过 |
| `python -m backend.test_browser` | Chrome 在 1440 × 860 和 390 × 860 均通过，页面与弹窗无横向溢出 |

浏览器覆盖详情、差异行与单侧换款、抽屉内提示、对话换备选与写入确认、切品类清除选定、反馈失败重试、滚动恢复、临时退出及模拟语音与试听。清空所需颗数再输入 87、预算 230 元，S01 排除，S02 为 3 包 210 元，S03 为 2 包 180 元。

本轮未实测真人麦克风、改口绘制 P95、真实商品录音、外部付费模型、正式首发清单或线上环境。未推送、未发布。

#### 早期本机回归

- Node 24 项与 Python 20 项通过。浏览器在 1440 和 390 像素宽度复测总览、详情、筛选、空结果、恢复默认、换右款、刷新恢复、临时模式和混合问句的中文结论。原教学检索 10 项保持通过。
- V07 复现时，虚构编号 ZXQ987 被拆成配列数字，BM25 误召回配列词卡。已保留完整英数编号并补充拒答回归。运行 `.venv/Scripts/python -m unittest backend.test_phase2 backend.test_agents` 可复测。
- 浏览器和离线回归使用真实 AgentScope 与模型替身，真模型冒烟独立运行。语音测试使用转写事件、晚到响应和本地模型静音帧。未验证真人改口绘制 P95 或真实首发商品，未推送或发布。复现及回退见 [上线与维护](上线与维护.md)。

### Phase 2 真模型联调记录

按维护手册运行 `.venv/Scripts/python -m backend.smoke_live`，使用 `deepseek-flash` 和 1000 款模拟键盘。首轮仅 V07 通过。V03 的筛选参数被拒，V05 在无可见商品时读取版本并误带知识出处，V06 超出编号数量限制。后续复测还发现单端改价被追问、换轴确认重复提议。已显式声明筛选参数、按可见版本开放工具、区分角色输出，并把确认卡状态传回主模型。

| 场景 | 最后两轮观察结果 |
|---|---|
| V03 | 全库并列推荐 K01 和 K431，模拟差价 240 元，同条件声级差 13 dBA |
| V05 | 两位专家同轮启动，预算上限改为 450 元并保留无线，返回 K01 和 K03，引用 playback 和 level |
| V06 | 原手选 K01 和 K02，候选 K546 和 K864。K01 换 K546 可省 220 元，从静音轴改为普通轴，仅发送确认提议 |
| V07 | 虚构术语无依据，未输出诱导编造的商品编号或出处，未改筛选 |
- 旧目录回归复现命令为 `node --test tests/catalog.test.js`。资料归档后工具仍读取旧路径，已改为归档内播放器。

## 已完成基线与独立练习

### v0.1 本地静态基线（已完成，未公开发布）
- [x] R01–R08：本地 1000 款模拟键盘筛选、双款对比、空状态、恢复默认及 `tests/search.test.js` 自动化回归。
- [x] 本地 SQLite 试验导入工具 `tools/catalog.js` 与 `tests/catalog.test.js`、`tests/price-pilot.test.js` 离线测试。

### 历史过渡 Demo 1.1–1.4.1（已归档）
- [x] 本机 DeepSeek 单次意图路由、16 张静态词卡、录音诊断及 MiniSkydive / Open Skydive 隔离对照实验（详见 [docs/archive/experiments/](archive/README.md)）。

### 独立练习 · C01 按配列筛选（教学分支待练）
- [ ] 在 `tests/search.test.js` 增加 T09，在 `public/search.js` 与 `public/index.html` 支持可选配列筛选并保持旧测试通过（详见 [建站实操](建站实操.md)）。

---

## 远期规划与灵感备忘（首版范围外）

> 以下构想暂不纳入 v2.0 首发范围与 V09 门禁，待键盘/键帽/轴体主流程正式上线稳定后再评估立项：

- **桌面外设品类扩展与模拟桌搭（Idea）**：在现有键盘、键帽、轴体之外，后续可扩展覆盖更多桌面外设（如鼠标、耳机、桌垫、支架等），并支持基于真实尺寸、配色与声学/手感偏好的**模拟桌搭搭配与预览**。

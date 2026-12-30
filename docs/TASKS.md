# KeyMind 产品任务

这里只追踪产品交付。个人学习进度见 [学习看板](../learn/README.md)。需求以 [PRD](PRD.md) 为准，架构以 [技术设计与架构](技术设计与架构.md) 为准。

---

## 2026-12-30 Wave 3 收口接线与实证基准（本机与 ECS 预览，正式发布待 V09）

- [x] 汇总 [E22 工程基准总报告](experiments/E22_engineering_benchmark/REPORT.md)，同步 README 与 [Nginx 模板](../deploy/nginx/keymind.conf)。预览站公开只读能力清单，公网访问指标返回 404，Prometheus 通过回环采集。

- [x] **Wave 3 前端与性能铁证**：导购轨迹入口升级为带焦点提示的胶囊按钮，打通手动筛选 / 导购 / 语音定稿三路零匹配一键放宽（语音中间帧不展示、收尾时禁用），并完成 [E22 双宽度 CDP 基准](experiments/E22_engineering_benchmark/frontend_perf.md)（1440/390 下 10 Hz 电平更新时网格/对比/详情重渲染均 100→0 次）。
- [x] **Wave 3 后端运行时接线**：接通反馈异步审计队列（含 Redis 6.0 Lua 原子兼容）、V3 入库 `sanitize_intake` 清洗、可选 `KEYMIND_RECORD_CASSETTE_DIR` 脱敏录制回放、手动浏览与语音定稿 300 ms 限时零命中放宽试算及 CI 夜间金丝雀门禁。见 [运行时测试](../backend/test_w3_runtime_wiring.py)。

## 2026-12-29 发布前清理与知识库扩充（本机，未发布）

- [x] **全量工程化多分支重构（Wave 0 + Wave 1 六分支 + Wave 2 集成）**。在独立集成分支 `agent_engineering_optimization_checklist` 完成九大工程维度与五项 JD 补缺落地（详见 [ADR-001](adr/ADR-001-agent-engineering-multi-branch-review.md)）：Wave 0 公共契约与 7 类端口协议；Wave 1 正交并行交付编排/DAG/去尾跳/三层上下文压缩/记忆水合/默认 `GroundedSynthesizer`（含强锚定回退）、统一 Harness/修复注入误截断/三态熔断/语音前缀折叠/单飞取消/OTel+Prometheus/Replay CLI、标准 MCP Server & Client（`backend/mcp_bridge`）与 `/.well-known/agent.json`、前端高频瞬态状态解耦（100 次语音电平更新下列表/对比/详情重渲染 0 次）/`ErrorBoundary`/轨迹条/放宽卡/RUM/CDP 性能脚本、Redis 运行态适配器/异步队列/Docker+Grafana 栈/V3 SQLite 索引审计/混合压测（20 并发 323.3 QPS、P95 143.3 ms）与本地故障演练（3/3 通过，LLM 500 熔断 MTTR 2.82 ms、Redis 重启 MTTR 0.015 ms、快照回滚 MTTR 11.67 ms）、五维评测运行器与三段式防烧错门禁/6 类轨迹归因/混合 Judge/Badcase 回流飞轮/V3 Checkpoint DAG。Wave 2 完成 `api.py`（净减 2 行，拆出 `http_middleware.py` 与 `routes_ops.py`）、`composition.py` 与 `.github/workflows/ci.yml` 接线；后端+EvalOps 回归、Node 229/229、Prettier/`tsc`/`vite build`、Docker Compose 校验及 Chrome 1440/390 双视口 E2E（词卡位移 0.00 px）全部通过（未推送远端、未发布）。
- [x] **Wave 1-1 导购编排与上下文**。接入确定性直查、类型化专家派发、跨轮记忆、确认复核、单项澄清与零命中试算。V3 异步查询支持取消，重排文本上限 350 字符。[离线用例](../backend/test_agent_loop_context.py)覆盖快照恢复、跨轮预算、证据冲突、幻觉回退和 SQLite 中断。浏览器账本往返、线上模型时延及发布待后续验证。
- [x] **RAG 知识库易读性重写与深度百科扩充（78 → 398 张正式卡）**。在分支 `codex/rag-knowledge-300` 按风格 A（`summary` 60–95 字白话直出、`body` 120–200 字展开机理/选购与边界）全量重写 78 张存量正式卡，并分批新增 320 张正式卡至 **398 张**（[rule.json](../knowledge/rule.json) 76、[official.json](../knowledge/official.json) 276 正式 + 1 草稿 `capacitive`、[community.json](../knowledge/community.json) 46；品类覆盖键盘 172 / 轴体 124 / 键帽 102），[来源台账](../knowledge/sources.json)扩充至 230 条（外部链接均已实测访问原文核验，零未引用、零重复 URL），[题集](../knowledge/eval.tsv)扩充至 437 题（401 正例 + 36 拒答）。独立复跑 `knowledge_build`（398）、`unittest backend.test_retrieval`（20/20）、离线 `knowledge_eval`（RRF Top-1 **99.0% (397/401)**、Top-2/Top-3 **100%**、拒答 **100% (36/36)**；RRF+重排 Top-3 **100%**）及真实云端 `--live --rerank`（`text-embedding-v4` + `gte-rerank-v2`：RRF Top-1 **99.3% (398/401)**、RRF+重排 Top-1 **99.5% (399/401)**、Top-2/Top-3 **100%**、拒答 **88.9% (32/36)**、降级 0，398 卡向量预热 3.91 s）；前端 36 项参数/标签术语在词法、离线向量、真实向量与真实重排四路下均 **36/36 (100%)** 命中。本机已刷新 `.local/knowledge.json` 与 `.local/sample.db`，尚未推送远端或发布。
- [x] **J 移除临时实录筛选和麦克风回听工具**。按[维护手册](上线与维护.md#测试录音与上线前清理)扫描后端及前端源码，临时标记为零。Chrome 在 1440 和 390 px 下恢复带旧筛选的任务，首次请求保留预算且不含 `hasAudio`。V3 默认和重置后均为 1,129 个版本。关闭留存后 `voiceLog=false`，[回听接口测试](../backend/test_phase3.py)覆盖留存开启和关闭时均返回 404。
- [ ] **【待决策】语音输入是否展示执行轨迹**（2026-12-29 线上实测记录）。语音定稿零匹配一键放宽已在 Wave 3 完成前后端闭环；语音预览期间是否需要轻量化轨迹提示（当前仅在导购浮窗 [AgentDrawer](../frontend/src/features/agent/AgentDrawer.tsx) 展示）留待后续权衡。

## 2026-12-28 语义预览回归（本机，未发布）

- [x] **E19 F 约数追问、改口和清除**。[主站测试](../backend/test_semantic_preview.py)覆盖约数与明确范围、同版回跳、清除后改口和超时收流。[E19 离线回放](experiments/E19/README.md)验证多字段推断及非键盘数值。主站 78/78、E19 48/48，流式整例规则 16/43、混合与纯模型模拟各 43/43。未调用线上模型。

## 2026-12-26 语音筛选与测试回听（本机，未发布）

- [x] **E19 V04 续说防回跳与 3 分钟录音**。[前端回放](../frontend/voice.test.mjs)复现“然后”“嗯”和起音打断，12 段转写仅发起 5 次有效预览。用[后端回放](../backend/test_semantic_preview.py)核对每帧均为 K01、K25、K403、K763，追加“必须无线”首帧起仅 K01。改口至 450 元并取消无线，再说“预算不限”，旧限制均清除。[双宽度浏览器用例](../backend/test_browser.py)验证高亮、长转写提交和 02:40 提醒。采用脱敏转写和模拟流，真人时延仍待验收。复测与回退见[维护手册](上线与维护.md)。
- [x] **E19 v2 主站审查返工**。[字段表、金额映射与 BM25](../backend/infrastructure/semantic_schema.py)已独立，[规则](../backend/infrastructure/speech_preview.py)与[流式预览](../backend/infrastructure/semantic_preview.py)共用偏好表达式。补测跨事件循环重建、上游降级告警脱敏和坏行隔离。[停录分流](../frontend/src/app/commands.ts)可接受“适合办公用”，仍拦截“哪款适合办公”等咨询。回归见[后端测试](../backend/test_semantic_preview.py)与[前端测试](../frontend/voice.test.mjs)。
- [x] **E19 v2 接入主站（V04）**。[后端规则与语义流](../backend/infrastructure/semantic_preview.py)对接三品类目录，[语音浮窗](../frontend/src/features/voice/VoiceHud.tsx)区分显式与推断条件。离线复现“450到550，改到500”保留原区间，“取消无线”跨段保持清除。新增[后端 18 项](../backend/test_semantic_preview.py)和[前端 8 项](../frontend/voice.test.mjs)通过。Chrome 1440 / 390 px 模拟语音与模型，验证“500以内，办公室别吵，适合女生用”的候选从 620 到 212 再到 25，移除并锁定静音后为 65。真人改口 P95 待测。回退见[维护手册](上线与维护.md)。
- [x] [E19 v2 流式筛选与万字段检索](experiments/E19/REPORT.md)（复现手册见 [README](experiments/E19/README.md)）完成离线回放与杭州 ECS 五组线上对照（`hybrid` + 10,000 字段 `K=20` + 2.5s/5.0s 硬超时）。首选 `deepseek-flash` 流式达整例 **93.0% (40/43)**、实际条件 **95.3% (41/43)**、零代码鼠标 **7/7**、Schema Recall@20 **43/43**（召回 P50 `0.75 ms`）、首语义字段 P50/P95 **`467.9 / 725.7 ms`**（较非流式快 86.7 / 117.1 ms）、定稿 P50/P95 **`523.9 / 767.9 ms`**、0 超时 0 错误；全组预算元转分 12/12 准确；`qwen-plus` 实际条件 88.4% 但定稿 P50 1650 ms；`qwen-flash` 仅 41.9%；`qwen-turbo` 当前接口返回 404。以上为独立实验结果。
- [x] [E19 多品类语义解析与高亮](experiments/E19/README.md)完成 Open Skydive 0.6.4 / MiniSkydive 0.2.0 固定源码剖析、Schema 驱动三组框架、24 项离线单测及杭州 ECS 真实 `--live` 对照（43 条用例含 41 帧真人转写与零代码鼠标扩展：`deepseek-flash` `pure_llm` 整例 36/43、实际筛选条件 40/43、显式 F1 96.5%、P50 1959 ms；`hybrid` 首条反馈 0.6 ms、Token 省 36%；`qwen-flash` 虽快约 2 倍但分单位换算与 JSON 稳定性不足）。后续改用元单位协议后补测并决定主站接入方案；V04 真人绘制时延待测。
- [x] 主动开麦后默认留存 WAV、识别事件、轮次日志和元信息。Chrome 模拟麦克风经 AudioWorklet、WebSocket 和本机 Zipformer，完成及取消两轮均可回放。异常断连与上游失败另有离线测试。显式设置 `KEYMIND_VOICE_LOG=0` 可关闭留存与回听。
- [x] **V08 本机回归**。统一浏览器任务和请求契约，核对 89 天恢复、长期保留与滚动恢复。将购物车记录设为 91 天前再滚动，确认时间戳不变，刷新后购物车为空。删除记录后再滚动不会重建任务。服务端测试录音独立管理。
- [x] **回听工具**。在「记录」中查看、播放、刷新和确认删除录音，录制中拒绝清空。转写中隐藏主机路径与密钥，保留 `PBT/ABS`、`K01/K02` 等原词。在独立副本按[维护手册](上线与维护.md)移除工具和徽章，构建、页面加载与条件预览通过，回听接口返回 404。
- [x] **V04 界面与 V10 试听**。复测连接缓冲、就绪计时、双层字幕、锁定、定稿与内联提示。先说“450 到 550”，再说“改到 500”，原区间保留并追问端点。补充“最高改到 500”后更新上限并清除提示。先说“500 左右”再补明确区间，停录后按区间保存。双列和总览出现同一版本时，语音指定左款试听应从当前双列播放。真人多轮时延仍待验收。
- [x] [离线门禁](上线与维护.md)通过。格式与构建通过，Node 46 项（含静态基线 10 项）、后端 64 项、历史实验 2 项、E18 6 项均通过。移除留存环境变量后单独复跑 Phase 3 的 17 项。Chrome 在 1440 × 860 和 390 × 860 连续两轮通过，最近一轮的 30 张截图位于本机 `.local/ui/`。

## 2026-12-24 收工记录

- [x] 暖白松绿新版前端与语音服务已接通。本机 8788 在 1440 和 390 px 均显示实际云端模型、底部输入和购物车。当前服务开启语音，关闭录音日志和开放式 Agent 问答，商品仍为模拟数据。
- [x] [E18 四模型对照与延迟复测](experiments/E18/README.md)完成。百炼首选 Qwen Audio 3.1，Fun-ASR 备选。B02 单条回放末声到正确候选从 1303 ms 降至 790 ms，最终转写到候选为 29 ms。多人多轮结果待测。
- [x] 整理[商品检索索引](research/2026-12-24/README.md)，核对 1,088 行、5,892 条来源关联及 5,893 项带来源的规格线索。913 行有来源，完整同版核验为 0。
- [x] 本机构建、格式检查、Node 36 项（含原筛选 10 项）、后端 35 项、归档实验 2 项、E18 离线 6 项通过。双宽度 Chrome 以模拟转写复测正常查询、无结果、重置、对比、加购、试听及语音改口。先筛 500 元以内且无线，再说“最高改到 450，取消一下无线的要求”，候选从 310 变为 513，手选 K02 保留。

## 下一阶段待办

### 2026-12-27 真实商品台账（V3）接入网站与预览机替换待办

> 跨品类通用实验台账（184 款型号 / 1,129 张版本卡，见 [12-通用商品台账与泛化近似召回设计](technical/12-通用商品台账与泛化近似召回设计.md)）、双轨近似召回引擎（[recall.py](../backend/experimental_v3/recall.py)）及四维 OOD 盲测对照（[E20 报告](experiments/E20/REPORT.md)）已完成离线验证。照片获取、开源 3D 建模与新版卡片交互方案见[设计文档 13](technical/13-真实商品照片3D建模与新版卡片交互设计.md)。T1–T6.5 已全部审阅并完成本地提交（未推送远端、未发布）。

- [x] **阶段 1–2B 离线底座已就绪（本地 3 个原子提交，未推送）**：跨品类建库管线（[ingest.py](../backend/experimental_v3/ingest.py)，27 项单测）、双轨泛化近似召回（[recall.py](../backend/experimental_v3/recall.py)，29 项单测）、四维 OOD 盲测集与防泄漏审计（[check_ood_leakage.py](../evals/product_recall/check_ood_leakage.py)，146/146 通过，24 项单测）；本机已生成 `.local/experimental_v3/catalog_v3.db`（48.9 MB，不入 Git）。

#### 一、媒体与 3D 数据资产管线（T1 / T3 / T5 / T6 / T6.5 / T6.6）

- [x] **T1 · 照片获取管线 + 配色提取 + 本机相册式挑图工作台**：按「型号 + 颜色」两级粒度，优先复用 [sources.csv](research/2026-12-24/sources.csv) 抓取干净官网/商店/产品库商品图（本地 WebP 自托管、SHA-256 命名），自动提取 3D 键盘配色与外观配置，并提供仅本机开关（`KEYMIND_MEDIA_REVIEW=1`）可见的相册式挑图、本地传图与配色微调页面（21 项单测 + 86 项回归通过，外网实抓待运行 `fetch`）。
- [x] **T3 · 开源 Three.js 参数化 3D 键盘引擎 + 统一影棚静图批渲染**。[键盘组件](../frontend/src/features/keyboard3d/Keyboard3DCanvas.tsx)支持六种配列的 GLB 模具、逐键取色、顶面刻字、旋钮、小屏、透视视角敲击和交互旋转。[纯白背景正交俯拍批渲染](上线与维护.md#生成键盘影棚缩略图)已用 Rainy 75、AK820 Pro 和 Crush 80 在本机验证。列表、同版试听和详情实拍切换由 T4 接入。
- [x] **T5 · 白底实拍优先与 AgX 柔光箱影棚（已审阅提交 `60073ff`）**。[混合影棚](technical/13-真实商品照片3D建模与新版卡片交互设计.md#t5-混合影棚)在本机重绘 Rainy 75、AK820 Pro 和 Crush 80 的 15 个条目，2 项实拍、13 项 3D。指定 AK820 Pro 照片取色为黑壳 `#111111`、黄色强调键 `#fddc37`。Prettier、前端构建、Node 148/148、后端 10 套 228/228、Chrome 1440/390 px 回归全部通过。对照图保存在 `.local/ui/v3/`，尚未推送远端或发布。[重绘与回退](上线与维护.md#生成键盘影棚缩略图)。
- [x] **T6 · 静态纯白正俯拍三层管线（已审阅提交 `f4b329e`）**。[十款真库试点](technical/13-真实商品照片3D建模与新版卡片交互设计.md#t6-实施与试点)保留 111 张候选，型号默认封面 7 款实拍（70%）、3 款 AgX 3D，含配色共重绘 32 条。工作台可设置来源偏好。[AI 转正](../backend/experimental_v3/topdown_ai.py)须由离线命令显式开启，双服务及四道质检由模拟请求验证。前端构建、Node 148/148、后端 11 套 245/245 和 Chrome 1440/390 px 全部独立复跑通过。对照图在 `.local/ui/v3/t6_pilot_10_grid.png`。未全库批跑、未推送或发布。[配置与回退](上线与维护.md#可选的离线-ai-转正)。
- [x] **T6.5 · L0 图片搜索补源与本地历史图导入（已审阅提交）**。[本地导入和按需搜索](technical/13-真实商品照片3D建模与新版卡片交互设计.md#325-任务-t65l0-图片搜索补源与本地历史图导入)保留人工锁，挑图台提示核对型号。[8 款真库试点](technical/13b-图片搜索补源步骤设计.md#5-试点与回退)保留 17 张候选，7 款有主图（87.5%，零串款），3 款实拍直出、5 款 3D，VGN A75 暂缺合格图；含配色重绘 18 条。独立复跑 Node 148/148、后端 12 套 266/266、Chrome 1440/390 px 全部通过。未全库运行、未推送、未发布。[命令与回退](上线与维护.md#本地导入与图片搜索补源)。
- [x] **T6.6 · 正俯拍主体裁切与 3D 取色修复（已审阅提交）**。离线重评并重绘 KM0020，[十款试点](technical/13-真实商品照片3D建模与新版卡片交互设计.md#t6-实施与试点)升至 8 款实拍、2 款 3D。独立复跑 Node 148/148、后端 12 套 271/271、Chrome 1440/390 px 全部通过。未推送、未发布。
- [ ] **T7 · 3D 顶面自动 UV 贴图投影（支线进阶）**：按 [设计文档 13 第 3.3 节](technical/13-真实商品照片3D建模与新版卡片交互设计.md#33-任务-t7-详细设计支线进阶正俯拍静态图自动-uv-投影到-3d-顶面) 试验将 T6 归一化正俯拍顶面纹理投影到 3D 键帽与外壳顶面，免人工规则自动还原 Rainy 75 云朵、个性键帽、铭牌与指示灯。
- [ ] **真实打字音切段转码与媒体打包**：`catalog_v3.db` 中已有 **153 / 1,129** 张版本卡绑定 **436 段**同版实录 WAV（共 344.3 MB）；严格仅播同版实录（未收集到同版录音的版本不提供播放、绝不回退模拟音），支持 `/api/v1/media/v3/` `Range` 试听。
- [x] **三品类过渡策略**：V3 真实商品模式下保留顶栏「键帽 / 轴体」页签并提示「真实数据整理中，敬请期待」，不与旧模拟库混用。

#### 二、新版前端卡片与交互升级（T4）

- [x] **V12 · 同版实录单键与单品试听**。封面与详情一键播放，3D 点按和实体键盘取同版大小键原声，待复核音先放行。语音卡支持换段、对比、详情。新增[离线复核表与测试筛选移除步骤](上线与维护.md#测试录音与上线前清理)。仅本机验证，媒体转码打包与发布另计。

- [x] **类型与字段格式化层（[types.ts](../frontend/src/features/catalog/types.ts)、[formatters.ts](../frontend/src/features/catalog/formatters.ts)）**：扩展 `Item`、`Criteria` 与 [V3 参数分组](../frontend/src/features/compare/v3Specs.ts)，承载 24 核心规范参数、长尾扩展参数、优缺点/原话证据摘录、未知核心字段清单、多段同版实录列表、3D 外观配置、影棚静图/实拍图地址及 `categoryStatus`。
- [x] **平铺版本卡片与标签科普联动筛选（[ProductCard.tsx](../frontend/src/features/catalog/ProductCard.tsx)、[ProductArt.tsx](../frontend/src/features/catalog/ProductArt.tsx)）**：保持按 `version_id` 平铺的清爽升级布局（统一 3D 影棚静图 + 品牌/型号/版本 + 透明参考价/待核价 + 最多 5 个已知规格标签 + 1 行动态亮点/命中依据）；点击小标签先弹出白话科普并附「按此条件筛选」按钮；仅在筛选条件缺失被宽松放行时显示黄色提醒。
- [x] **筛选栏与顶部搜索（[FilterRail.tsx](../frontend/src/features/catalog/FilterRail.tsx)、[ActiveFilterChips.tsx](../frontend/src/features/catalog/ActiveFilterChips.tsx)、[CatalogGrid.tsx](../frontend/src/features/catalog/CatalogGrid.tsx)）**：补齐轴体类型、外壳材质、结构、连接方式细分、旋钮与小屏。搜索沿用 T2 的真实台账召回接口。
- [x] **4 块分层详情抽屉与双列对比矩阵（[DetailDrawer.tsx](../frontend/src/features/compare/DetailDrawer.tsx)、[CompareMatrix.tsx](../frontend/src/features/compare/CompareMatrix.tsx)）**：按「真 3D/实拍切换与试听 → 真实评测口碑与原话出处 → 核心 24 参数分组表（未知项永不隐藏）→ 底部折叠更多细节」分层呈现。
- [x] **严格同版多段打字音播放器（[SoundPlayer.tsx](../frontend/src/features/compare/SoundPlayer.tsx)）**：支持单张版本卡切换多段同版实录并联动 3D 按键敲击动画，缺同版录音时不放录音、绝不回退 `/demo-typing.wav`。
- [x] **语音浮窗实时对比卡（[VoiceHud.tsx](../frontend/src/features/voice/VoiceHud.tsx)）**：同步更新 `VoiceCompareCard` 展示的新版核心规格与严格同版试听，保持桌面 1440 px 与手机 390 px 宽度下不溢出、左右对齐。
- [x] **T4 · 本机双视口验收（已审阅提交 `1a52f0c`）**。[真库 Chrome 回归](../backend/test_browser_v3.py)覆盖 1,129 个版本的目录，在 1440×860 和 390×860 下验证静态首屏、同版试听、科普筛选、四块详情及差异对比。语音使用模拟转写。含 [V3 单测](../frontend/v3_catalog.test.mjs)的 Node 测试通过 147/147，后端 10 套核心测试通过 218/218。额外全量后端检查的既有冻结摘要差异见[设计与验收记录](technical/13-真实商品照片3D建模与新版卡片交互设计.md)。

#### 三、主站后端接入改造与召回联合拒答门禁（T2）

- [x] **E20 召回修复（离线）**：重排冷启动计入时限，向量分块续建并限制 429 重试，按品类解析文本属性，主站与评测启用 2–6 项联合校验。数据锁与引擎摘要分开核验，复测见[维护手册](上线与维护.md)。真实五路评测仍单独跟踪。
- [x] **T2 · 主站后端接入新台账、召回引擎与知识速查（[composition.py](../backend/composition.py)、[catalog_v3_adapter.py](../backend/infrastructure/catalog_v3_adapter.py)、[api.py](../backend/presentation/api.py)）**：支持通过 `KEYMIND_CATALOG_V3` 只读加载 `catalog_v3.db`、在 `/api/v1/catalog/browse` 与 `/api/v1/catalog/preview/stream` 接入 `ProductRecallEngine`、新增 `/api/v1/knowledge/lookup` 标签科普速查接口、对齐 24 核心字段 Schema（含 6 项新增筛选项与 `keycap/switch` 的 `coming_soon` 状态），并安全托管 `/api/v1/media/v3/`（支持同版录音 `Range` 试听）。
- [x] **补齐「组合无解」联合拒答门禁**：在 [recall.py](../backend/experimental_v3/recall.py) 增加 opt-in `joint_feasibility=True` 跨字段成对联合可行性校验并补单测回归（200 项后端单测全通过）。
- [x] **本机执行 E20 真实 `--live` 五路评测与 A–J 修复前后归档**：已在当前分支使用真实 `text-embedding-v4` + `gte-rerank-v2` + `deepseek-flash` 完成 `8e18ea0` 基线与 `7ae8472` 修复后全 4 分段（`dev` / `blind_test` × 标注 / 端到端）及空缓存分块续传实测，并连同 A–J 各专题修复前后证据归档至 [A–K 实验总报告](experiments/resume-eval/README.md) 与 [E20 专题报告](experiments/resume-eval/REPORT_G.md)（预览机线上复跑待整包部署后执行）。

#### 四、预览机替换发布与远端推送门禁

- [ ] **整包替换预览机并真人实测**：完成上述改造并通过全量后端、Node 及双宽度 Chrome（1440 / 390 px）回归后，将新版代码、`catalog_v3.db` 与转码后的真实录音打包部署为新预览版本替换当前预览机，复测正常检索、空结果、恢复默认、新版卡片详情/对比、真实打字音试听及语音改口。
- [ ] **确认无误后推送 Git 远端**：预览机实测通过并获用户确认后，再将 `codex/e19-semantic-skydive` 推送至远端分支（数据库与大媒体文件保持 `.gitignore` 不入库）。

#### 五、性能与语音体验优化待办（冷启动与实时 RAG 稳定性）

> 完整实验口径、数据表与三路 3D 视觉对照图见 [E21 实验报告](experiments/E21/REPORT.md)。

- [x] **3D 模型冷启动加载慢优化**（瓶颈分析、三路实测数据与方案见[设计文档 13 第 3.4 节](technical/13-真实商品照片3D建模与新版卡片交互设计.md#34-已知性能瓶颈与优化方向3d-模型冷启动加载慢)与[部署设计第 3.1 节](technical/08-部署运维与CICD设计.md#31-静态资源与媒体加速演进oss与cdn规划)）：已完成本机代码层全套解耦优化并保留 OSS + CDN 远期规划（暂未引入 OSS 代码）：
  - **缓存分级与传输压缩**：抽离无框架依赖纯函数 [cache_headers.py](../backend/presentation/cache_headers.py) 接入 [api.py](../backend/presentation/api.py)（`/assets/*`、V3 内容寻址媒体与版本化 `/models/keyboard3d/*?v=2` 返回 `public, max-age=31536000, immutable`；未版本化模型与片段返回 `max-age=86400`；动态 `/api/v1/*`、HTML 与错误响应严格保持 `no-store`），[keymind.conf](../deploy/nginx/keymind.conf) 启用 `gzip_comp_level 5`（保留 SSE `gzip off`）；
  - **三路压缩对照实验与 Meshopt 落地**：离线脚本 [optimize_keyboard_glb.mjs](../tools/optimize_keyboard_glb.mjs) 与 Chrome 基准 [bench_3d_coldstart.py](../backend/bench_3d_coldstart.py) 完成 54 次真实 Headless Chrome 冷启动对照（Original vs Meshopt vs Draco，1920×1200）；最终选定 **Meshopt + 16 位高精度量化 + 离线 `softenLip` 法线烘焙**（运行时与离线共用 [geometry.ts](../frontend/src/features/keyboard3d/geometry.ts)，独立 [modelLoader.ts](../frontend/src/features/keyboard3d/modelLoader.ts)，无需独立 WASM 文件）：38 个 GLB 总大小 `19.48 -> 4.14 MiB`（**-78.74%**），Gzip-5 `9.58 -> 2.69 MiB`（**-71.92%**）；10 Mbps / 30 ms 限速冷启动首帧中位数 Standard `4,016 -> 2,975 ms`（**-25.91%**）、MOA `4,424 -> 2,152 ms`（**-51.36%**）；双样板画质 PSNR 均 > 57 dB（肉眼零可见退化）；
  - **图集缓存、空闲预拉与首帧淡入**：[legends.ts](../frontend/src/features/keyboard3d/legends.ts) 缓存最近 4 种布局的 4096px 离屏 Canvas（各场景独立管理 GPU 纹理，不做跨组件 `WebGLRenderer` 复用池）；无 React 依赖模块 [preload.ts](../frontend/src/features/keyboard3d/preload.ts) 在目录空闲时低优先级预拉 Three.js 拆包与 15 个高频 75%/80% GLB（自动跳过省流/2G/影棚模式）；[DetailGallery.tsx](../frontend/src/features/compare/DetailGallery.tsx) 与 [scene.ts](../frontend/src/features/keyboard3d/scene.ts) 落地正俯拍静图占位 + 首帧渲染完成后 220 ms 平滑淡入。
  - **独立门禁复验**：Prettier、Vite 构建、Node 185/185、后端 5 套 117/117（含新增 [test_cache_headers.py](../backend/test_cache_headers.py) 8 项）、Chrome `test_browser` 与 `test_browser_v3`（1440 / 390 px，验证 `idle preload: 15/15 GLBs served from cache` 与淡入过渡）全部通过（本机验证，未推送、未发布）。
- [x] **语音大模型冷启动慢优化**（瓶颈分析与方案见[语音调度设计第 6 节](technical/03-实时语音与Skydive调度设计.md#6-已知性能瓶颈与优化方向语音大模型冷启动慢)）：已落地独立异步预热模块 [warmup.py](../backend/infrastructure/warmup.py) 并接入 FastAPI `lifespan`（[api.py](../backend/presentation/api.py)），按 `Warmable` 协议并发执行本机 Zipformer 静音尾帧预热（[zipformer.py](../backend/infrastructure/zipformer.py)）、百炼 ASR 热词表 ID 预解析（[dashscope_asr.py](../backend/infrastructure/dashscope_asr.py)）、Qdrant 向量索引与连接池预建（[knowledge.py](../backend/infrastructure/knowledge.py)、[retrieval.py](../backend/infrastructure/retrieval.py)）及云端语义预览连接池与 1-token 前缀预热（[semantic_preview.py](../backend/infrastructure/semantic_preview.py)，支持 `KEYMIND_STARTUP_WARMUP=0` / `KEYMIND_LLM_WARMUP=0` 隔离）；前端 [SpeechAdapter](../frontend/src/voice.ts) 拆分为并行 `capture()` 与 `connect()`，连接缓冲扩至 40 帧（4 秒），后端接收队列扩至 64 帧（[speech.py](../backend/infrastructure/speech.py)）。独立复跑 Prettier、构建、Node 176/176、后端 137/137（含新增 [test_voice_warmup.py](../backend/test_voice_warmup.py) 17 项）、Chrome 1440/390 px 回归均通过；离线基准 [bench_voice_coldstart.py](../backend/bench_voice_coldstart.py) 5 轮中位数显示：模拟开麦就绪 `323.13 -> 121.02 ms`（-62.5%）、模拟 LLM 首包 `123.80 -> 22.94 ms`（-81.5%）、本机 Qdrant 首次检索 `22.03 -> 2.20 ms`（-90.0%）、本机 Zipformer 首完整编码窗口 `20.17 -> 12.36 ms`（-38.7%）（本机验证，未推送、未发布）。
- [x] **录音过程中实时 RAG（知识卡）跳动问题优化**（根因分析与方案见[语音调度设计第 7 节](technical/03-实时语音与Skydive调度设计.md#7-已知体验问题与优化方向录音过程中实时-rag知识卡跳动)）：已落地后端 `knowledgeOffset` / `w` 原文区间水位与术语规范化（[semantic_preview.py](../backend/infrastructure/semantic_preview.py)、[api.py](../backend/presentation/api.py)）、前端独立无 React 依赖状态模块 [knowledgeState.ts](../frontend/src/features/voice/knowledgeState.ts)（防历史重弹、防 `partial` 空卡闪覆、按出处集合去重、关闭后旧区间不复活而新位置可再问）及固定语音条高度（[VoiceHud.tsx](../frontend/src/features/voice/VoiceHud.tsx)、[composer.css](../frontend/src/features/compare/composer.css)）。独立复跑 Prettier、构建、Node 167/167、后端 114/114 及 Chrome 1440/390 px 回归全部通过，实测两视口词卡垂直最大位移均为 `0.00 px`（本机验证，未推送、未发布）。

### 2026-12-27 预览环境（preview11）真人语音实测新增问题

> 来源：2026-12-27 部署 `preview11-voice-live-actions` 后真人开麦实测暴露的两项体验与状态 Bug，已完成离线与双宽度浏览器回归修复（待重新部署预览机并真人复测）。

- [x] **实时对比卡缺少商品照片（视觉/信息缺失）**。在 [VoiceHud.tsx](../frontend/src/features/voice/VoiceHud.tsx) 的 `VoiceCompareCard` 中复用 [ProductArt.tsx](../frontend/src/features/catalog/ProductArt.tsx) 与 [composer.css](../frontend/src/features/compare/composer.css) 5 行 `subgrid` 排版，支持同版实物图、模拟键盘示意图（含播放敲击动画）及键帽/轴体示意图；Chrome 1440 / 390 px 验收通过，左右图片与文字严格对齐且无溢出。
- [x] **同轮继续追加筛选时，早期已执行的「试听」与「对比」指令被重新绑定并重复触发（高优 Bug）**。在 [api.py](../backend/presentation/api.py) 与 [semantic_preview.py](../backend/infrastructure/semantic_preview.py) 新增可选 `commandOffset` 及 `spanStart / spanEnd` 契约，服务端在 `_apply` 直接忽略 `spanStart < commandOffset` 的历史指令；在 [voice.ts](../frontend/src/voice.ts) 与 [store.tsx](../frontend/src/app/store.tsx) 实现按转写段与 Unicode 码点锚定的消费水位（仅在 `play` / `compare` 执行时推进、缺录音同样消费、`clarify` 不推进，ASR 改短自动夹紧段末）。新增后端 5 项、前端 5 项及双视口浏览器全链路回归（连续换序 `K01 → K06 → K108 → K169` 无重放、对比卡不重弹不篡改、同轮再说新指令正常触发）。

### 2026-12-26 预览环境真人语音实测问题汇总与明日待办

> 来源：2026-12-26 预览环境两轮真人连续语音实测（90 秒与 122 秒，云端 Qwen Audio 3.1 + 语义流式预览）及本轮工程盘点。明日按优先级逐项拆解与实现。

#### 一、真人语音实测暴露的体验问题与缺失能力

- [x] **语音中追问术语被误当成筛选条件覆盖旧条件（高优 Bug）**。在 [speech_preview.py](../backend/infrastructure/speech_preview.py) 与 [semantic_preview.py](../backend/infrastructure/semantic_preview.py) 扩展“……呢”“我没看懂”等追问语境遮罩与提示词约束，并在 [commands.ts](../frontend/src/app/commands.ts) 放行混合追问但拦截纯追问；“75配列，98配列呢。我没看懂这个意思啊”已锁定保留 `75%` 不覆写。离线回归见 [backend/test_semantic_preview.py](../backend/test_semantic_preview.py) 与 [frontend/voice.test.mjs](../frontend/voice.test.mjs)；真人实机仍待验收。
- [x] **语音条上方同层实时知识卡（新需求）**。复用 [semantic_preview.py](../backend/infrastructure/semantic_preview.py) 同一次 NDJSON 流（`{"q":"..."}`），在 [api.py](../backend/presentation/api.py) 直连 `Knowledge.retrieve()`（Qdrant 向量 + BM25 + 别名 + 加权 RRF，不二次调用 `RAGAgent`），于 [VoiceHud.tsx](../frontend/src/features/voice/VoiceHud.tsx) 语音条正上方同层展示 1–2 条词卡摘要与出处（模拟/已审核标记、无据提示、关闭去重、不改筛选与撤销栈）。离线单测及 Chrome 1440 / 390 px 验收通过；云端真模型触发准确率仍待真人实测。
- [x] **语音中实时执行「试听」指令**。复用单次 NDJSON 流（`{"cmd":"play","target":"...","w":"..."}`），由 [api.py](../backend/presentation/api.py) 按当前预览页序号、可见双列左右、编号或唯一全名确定性绑定（核对原文边界并兼容“第一个键盘”“左边那个”等口语尾词），在 [store.tsx](../frontend/src/app/store.tsx) 按 `actionKey` 去重直接播放且**保持麦克风持续采音**（不静音/不断帧），缺录音或目标不明时内联提示。离线单测及 Chrome 1440 / 390 px 验收通过（验证持续发送 PCM 帧）；真机浏览器 AEC 效果与云端模型准确率待真人实测。
- [x] **语音中实时执行「对比」指令**。复用单次 NDJSON 流（`{"cmd":"compare","targets":[...],"w":"..."}`），服务端复核两款同品类不同版本与差价/声级差，在 [VoiceHud.tsx](../frontend/src/features/voice/VoiceHud.tsx) 与知识卡共用的语音条正上方浮层卡呈现左右双列、核心规格与卡内试听；绝不静默覆盖手选，仅点击「写入手选」并确认后替换，且完成帧保留已确认筛选避免序号漂移。离线单测及 Chrome 1440 / 390 px 验收通过；真机实测待验收。
- [x] **语音「排序」能力**。在 [catalog.py](../backend/domain/catalog.py)、[semantic_schema.py](../backend/infrastructure/semantic_schema.py) 与 [CatalogGrid.tsx](../frontend/src/features/catalog/CatalogGrid.tsx) 打通 5 档排序（新增 `price_desc` 高价优先；键盘/轴体 5 档、键帽 3 档），沿用 E19 Schema 驱动解析无新增正则。离线单测与前端构建通过；真人多说法实测待验收。
- [x] **结束口令自然口语覆盖不足**。在 [voice.ts](../frontend/src/voice.ts) `finishCommand` 补齐“就这么多 / 就是这么多 / 结束了 / 先这样 / 好了就这样 / 就这样吧 / 就这样”，保留句中、否定、假设、疑问与“预算就这么多 / 钱就这么多”防误触测试。离线 46 项前端语音单测通过；真人连说待验收。
- [ ] **规则层裸价格误触预算上限（已确认本轮暂缓，未改动）**。吐槽或旁白中提到“变成 109 块”时，[speech_preview.py](../backend/infrastructure/speech_preview.py) 命中 `数字 + 块/元` 直接覆写 `maxFen` 导致候选归零；本轮未修改，后续按语境再评估收紧。
- [x] **键盘轴体手感类型**。真实台账模式已支持 `switchType` 的线性轴、段落轴、有声段落轴、磁轴与矮轴筛选。静音单独使用 `quiet`，保留与轴体类型组合的能力。真人连说效果仍待实测。

#### 二、本轮工程与验证尚未完成项

- [ ] **3 分钟录音上限满时长真人实测**。已实测 122 秒正常完结且改口响应流畅；仍需真人实录跨过 `02:40` 倒计时轻提示至 `03:00` 上限，确认前端提示与服务端 `180s / 200s` 边界衔接无异常。
- [ ] **GitHub 远端分支推送与 PR 合入**。当前本地分支 `codex/e19-semantic-skydive` 已累计验证通过的 Phase A、Phase B-1、语音防回跳及本轮 3 批语音优化提交（未 push、未发布），待用户授权后推送远端并走 CI 审查。

<details>
<summary>已归档 / 取消的工程备选方案</summary>

- **（已取消归档）Phase B-2 前端状态层深度重构**：原计划将 [store.tsx](../frontend/src/app/store.tsx) 拆解为无 React 依赖的 `WorkspaceController` 与独立 `VoiceLevelStore`（`useSyncExternalStore`）。鉴于当前商品总览分页仅渲染 12 张卡、10 Hz 电平更新实测无明显卡顿，经 2026-12-26 讨论决定取消该项重构并归档，避免过度工程化。

</details>

### 商品检索与同版数据（2026-12-25 续做）

- [ ] 按[细类缺口](research/2026-12-24/gaps.csv)优先补 10 类至少 37 行。继续查 69 行仅有线索、106 行未命中和 4 行有来源无参数的记录，逐条登记来源、版本冲突与未查原因。
- [ ] 先选 3–5 款覆盖键盘、轴体、键帽的真实小样，按版本收集官方价、同版图片、站内录音、实测 dBA、适用曲线与审核摘录。按[维护手册](上线与维护.md)在本机准备 `frozen.json`、`evidence.json` 和 `knowledge.json`。
- [ ] 运行 `python -m backend.release check .local/intake/frozen.json .local/intake/evidence.json .local/intake/knowledge.json`，再用独立副本制造缺价、错版录音和虚构样本，验证 V09 逐项阻断并定位版本。

**[商品视频采集 V3.2](technical/11-商品视频批量采集方案.md)**　B 站为默认主平台，抖音和小红书为可选补漏平台。全量未放行。

- [x] 归档 [V2 代码](archive/video_intake_v2/code/) 与[复验记录](archive/video_intake_v2/README.md)。保留原始文件，旧测试以 `.disabled` 隔离。
- [x] 完成 [V3.1 阶段一代码](../pipelines/video_intake/)和[离线测试](../pipelines/video_intake/tests/)，覆盖三平台响应解析、型号排异、分桶配额、共享合集、原始音轨与字幕、VAD/BGM、按需 OCR、SQLite WAL、双队列、熔断与增量补采。
- [x] 在 Windows 仓库外配置 `$HOME\.venv_intake`、CUDA 12.6 版 PyTorch 与 torchaudio、[运行依赖](../pipelines/video_intake/requirements.txt)和 Playwright Chromium。`E:\keymind_intake_v3\models\` 三套模型的 31 个文件通过大小与 SHA-256 校验。RTX 3070 Ti 上已验证本地转写、静音与纯音处理，FFmpeg 解码、抽帧、RapidOCR 和 `--check-env` 通过。
- [x] 三平台均已导出登录文件。`--check-env` 只核对登录标记，在线会话按需验证。
- [x] V3.2 默认只采 B 站，新增 `--platforms`、品牌与型号排异、教程噪声过滤、同款标题去重、轴体和配色线索。默认目标为评测 4 条、打字音 5 条，单款上限 10 条，试听优先补新轴。清理混合旧库，复用 42 条合格原料。中断后修复 8 条过期元数据，67 条离线验证通过。
- [x] 完成[固定 14 款 B 站试点](technical/11-商品视频批量采集方案.md)，两遍后覆盖 13 款，45 条评测、27 条打字音，3 款两桶达标。KM0515 手搜找到了另列为 KM0516 的旧名素材，不能判定客观无片。重跑 KM0001 新增 0 条，前后 `--verify` 均为 72 条、0 个问题。两套 Python 测试各 134 项和 Node 搜索 10 项通过。
- [x] 完成[阶段二、三独立派生和并发调度](technical/11-商品视频批量采集方案.md)。72 条原料中 53 条产出 142 段原采样率双声道 WAV，19 条无合适片段。DeepSeek 提取 41 条、跳过 31 条，两阶段均无失败。含 KM0001 调试累计 203,001 tokens，估算 0.43820152 元。重复运行切片 0 段、调用 0 次。318 个原料文件未变，校验 72 条、0 个问题。两套 Python 测试各 171 项和 Node 搜索 10 项通过。
- [x] 拆分[音轨下载与 FFmpeg 校验线程池](technical/11-商品视频批量采集方案.md)。`--download-workers` 默认 3，可选 1–4，B 站搜索与详情仍单线程间隔 3–6 秒。在途任务预留分桶、标题和轴体线索，满额停查，失败释放。离线覆盖并发、熔断、补缺、共享合集与 OCR 收尾。全量提速幅度未实测。
- [x] 完成[打字音分轴与搭载整机复验](technical/11-商品视频批量采集方案.md)。只补 3 条 360p RapidOCR，F87 Pro 分出 3 轴，F108 分出 4 轴。14 款试点重切后共 141 段，112 段已定轴（OCR 13、规格回填 20），多轴待定位 3 段，未标轴 26 段。冰魄轴和磁玉轴按搭载整机分组。复用全部 41 条提取，新增模型调用 0 次，原音轨和字幕未变。
- [x] 完成[商品级断点续跑与熔断恢复](technical/11-商品视频批量采集方案.md)。离线验证按下载记录和平台检查点跳过商品、保留完整派生报告、跨批复用搜索结果、风控降速、原词重试和达到上限后保存进度。未联网复跑全量。
- [x] 完成[B 站高清短片与单遍续跑](technical/11-商品视频批量采集方案.md)。离线验证打字音画质升级、评测多角度选段、批末串行预切、分遍检查点和独立搜索限速。真实片源画质、选段效果与风控频率待联网复验。
- [ ] 全量放行前确认 KM0515 与 KM0516 的旧名和版本映射，复核 KM0949 第二遍触发风控后的试听缺口，复听 4 条低人声占比评测和 KM0031 的 79 字短字幕。按 `derived/index/pilot_inspection.md` 检查键音、版本、字幕错词与多来源冲突，核对费用后再决定是否放行。本轮未运行全量。
- [ ] 试点放行后，以全量 976 款为分母，两遍自动采集并集中补漏后有效覆盖率目标为 **≥ 85%**（至少 830 款各有 1 条合格原料）。剩余客观无片或停产款逐款留档原因，不阻断转入阶段二、三。采集覆盖率不等于通过 V09 首发门禁。

<details>
<summary>已归档的 V2 历史进度与 2026-12-25 实测留档（详见 docs/archive/video_intake_v2/README.md）</summary>

- [x] 隔离旧工作台、脚本与产物，保留原表、784 张参考图、原有 63 条 BV 视频与 26 份原字幕。112 款键帽不做视频检索。
- [x] 先 CC 后媒体。标题与全片交叉验证、合集截断和连续画面核对、纯音全片 VAD、停顿召回、持续音调排除、同 ID 跨片互补。
- [x] 修复单次视频下载失败和顺延阻塞。下载诊断只保留脱敏阶段与原因码。首轮 7 条失败视频、后续 8 条跳转失败视频全部恢复。主讲明确时隔离局部竞品区间，排除否定表述和未来版本的参数。无效视频与未知 CC 分开处理，可用候选全无 CC 时按优先级顺延至多 3 条讲解。
- [x] 接入按关键词与页码查询的搜源步骤，缓存页面、各款已纳入的 BV 和暂停点。按缺声音、缺参数、缺证据分别补词或翻页，每款累计 8、16、24 个不同 BV 分阶段处理，双齐即停。搜索间隔至少 10 秒。支持浏览器按页续传。92 项单测与冒烟通过。
- [x] 主目录 65 条全片复核，22 条原生 CC、26 条辅助转写、17 条全片未检出人声。固定试点从 6/14 到 9/14（64.29%），17 段增至 26 段 WAV。Hi75 只有配色参数，单列该限制。65/65 重跑复用，成品和统计文件摘要一致。
- [x] 独立目录 `fresh/pilot01` 累计 61 个候选、54 个完成 CC 预查、33 份原生 CC、44 条下载、29 段 WAV。浏览器补录后 F108 双齐，固定试点从 9/14 提升到 10/14（71.43%）。9 款使用原生 CC 参数、1 款使用辅助转写。旧库 BV 交集为 0，但 F108 新下载的评测与主库一条字幕高度相似，不能算作内容完全独立。保留 1 条元信息错误。
- [ ] （已由 V3 取代）验收无人值守搜源。`fresh/pilot02` 4 款零预喂试点在首条 302 停批，自动转搜“KBDFans 键盘 横评”第 1 页返回 `SEARCH_RENDER_REQUIRED`。
- [ ] （已由 V3 取代）分波采集 976 款。V2 主库累计 41 款（4.20%），双齐 10 款（1.02%），第 1 波 11 条媒体因 `REDIRECT_HOST` 被拒。

</details>

### 仍需实现或验收

- [ ] **商品混合召回未实现**。待真实数据核验后，按[第 10 篇](technical/10-商品混合召回现状与后续计划.md)准备独立标注集，按 `versionId` 比较规则、BM25、向量及 RRF 融合。记录 Recall@K、错版和漏召、硬条件违规数、P95、成本及向量失效降级。
- [ ] **语音 V04**。连续说“五百以内、必须无线、不对，改到四百五、取消无线要求”，插入手改和慢响应，测末声到正确候选 P50/P95、误触发和漏筛。复查 300 ms 断句、否定、结束口令及“预算无线”歧义，必要时同批对照 Fun-ASR。
- [ ] **正式导购与知识库**。用审核快照替换样例词卡，联调新版浮窗与真实导购，按 V03、V05、V06、V07 验收引用、撤销和降级。用真实资料复测 V08 到期恢复、长期保留和删除。
- [ ] **正式发布**。真实商品快照通过全量 V09 后，用同版实物图和录音复测 V10 对比、换位、试听与加购，演练回退。公网发布另行授权。

---

## v2.0 架构重构与分阶段落地（对标 Globex 技术栈 · 进行中）

### 文档与架构定型（已完成）
- [x] 将旧版冗余技术文档（原 00–22）、旧 PRD 与 E01–E17 历史实验完整归档至 [docs/archive/](archive/README.md)。
- [x] 重绘清晰直观的 [系统总体架构图](technical/01-系统总体架构图.svg)，确立“网站宿主 + 实时语音/Skydive + AG-UI/Orchestrator + MainAgent + 统一 Harness + QueryAgent / RAGAgent + 权威只读数据层”五层架构。
- [x] 重构精简版 [PRD](PRD.md) 与 [技术设计与架构](技术设计与架构.md)，收敛为 7 篇高内聚专题（`docs/technical/01–07`），新增 [07-前端架构与UI交互设计](technical/07-前端架构与UI交互设计.md)。

### 全库总览与浮动导购（本机联调）

- [x] 完成 [09 · 前端视觉与交互设计提案](technical/09-前端视觉与交互设计提案.md) 初稿、桌面总览与手机语音静态示意图，列出分批执行和独立复核要求。
- [x] 采纳后续暖白松绿稿，更新 [07 交互规范](technical/07-前端架构与UI交互设计.md)。全宽商品库保留搜索排序，收起筛选条件。底部输入支持文字、语音、实时预览和带出处的按需回复。
- [x] V10 已在 1440 和 390 像素宽度用模拟库与转写事件回归。按序号临时对比，手选独立。支持左右加购、右上角加号、本机购物车和互斥试听时的整键盘敲击示意。
- [x] 写明 [Globex 与 KeyMind 的商品混合召回差异和交接步骤](technical/10-商品混合召回现状与后续计划.md)。
- [ ] **商品混合召回未实施，等待真实数据采集和核验完成后另开对话。** 再按第 10 篇核对语义描述覆盖度和独立标注，评估字段约束、BM25 与向量融合。

### Phase 1 · 确定性查询引擎与数据契约（本机样例已验证）
- [x] 建立 Python + FastAPI 后端骨架与 DDD 分层目录（`presentation / application / domain / infrastructure`）。
- [x] 实现商品目录数据模型与 `CatalogQueryUseCase`（整数分 `Money`、官网优先官方参考价、轴体整包计价、硬条件未知不放行、同级偏好并排取舍）。
- [x] 使用 1000 款测试版本跑通手动总览与 D 版双列对比，通过 PRD **V01、V02、V03** 及原 **T01–T05** 回归。

### Phase 2 · MainAgent + 双子智能体 + 统一 Harness（DeepSeek 冒烟通过，待正式资料与向量验收）

- [x] **V05 / V07 导购引用与派发离线回归**。回查带测量条件的词卡，核对摘要、正文与撤销处理。模拟纯知识命中和空结果，检查单次派发与只读交付。保持页面条件不变，仅切换目录修订，验证工具执行与证据交付取消。见[派发测试](../backend/test_agents.py)、[护栏测试](../backend/test_guards.py)和[引用渲染测试](../frontend/reference.test.mjs)。真实模型派发效果待复测。
- [x] 接入 AgentScope 2.x 与 AG-UI 流式协议（`POST /api/v1/ag-ui/run` + SSE + 取消接口）。
- [x] 实现 `MainAgent`、`task_dispatch`（`SubAgent as Tool`，上下文隔离与同轮并发）以及 `QueryAgent`、`RAGAgent`。
- [x] 实现共享会话级 `HarnessToolMiddleware` + `ToolResilienceMiddleware`（Pre-Call 权限/顺序硬拦截、In-Call 超时熔断取消、Post-Call Schema/`LoopDetector`/L3 注入过滤/服务端 ID 与出处强核验）。
- [x] 支持带代码块的结构化回复、脱敏核验诊断和基于本轮事实的中文导购结论，经 AG-UI `text.delta` 展示。
- [x] 移除哈希向量，接入可选兼容 Embeddings、Qdrant 与 BM25/别名回退。新增[显式冒烟入口](../backend/smoke_live.py)及离线协议回归。
- [x] 通过 DeepSeek 官方接口运行 V03、V05、V06、V07 真模型冒烟。修复后连续两轮全部通过，凭据只用于联调进程。
- [x] Phase 3 用百炼 text-embedding-v4 实测返回 1024 维向量。未配置或接口不可用时回退到 BM25 与词卡别名。
- [x] 实现审核知识快照读取、独立撤销清单及引用回查。临时夹具已验证本地模型替身的 RAG 检索和撤销后重放。
- [ ] **【正式知识库替换与真人验收】** 保持 `Knowledge` 与 `RAGAgent` 契约不变，在 `store.snapshot()` 接入已审核知识库快照（替换 16 张样例词卡），验收 PRD **V03、V05、V06、V07**。

### Phase 3 · 实时语音与 Skydive 双工调度（已选云端模型，待真人多轮验收）
- [x] 完成 [E18 真人 ASR 对照实验准备](experiments/E18/README.md)，提供 20 条语料、本机录音页、逐题核对与流式回放。已用模型附带样音验证。
- [x] 完成 E18 本机首轮真人录音和复核。20 条共 92.2 秒，Zipformer 命中 29/63 个关键词，另用 SenseVoice 离线核对。V04 单样本上屏复测见下文。
- [x] [E18 四款百炼实时语音对照](experiments/E18/README.md) 完成同批 80 次回放。Qwen Audio 3.1 术语组 19/19，优先进入真人 V04，Fun-ASR 备选。未锁定生产配置。
- [x] 复测并修正 E18 的 B01 口语取消无线、B03 波浪号区间、B04 纯有线、C02 配列与科普问句、C03 每包数量、D04“就是这些”结束口令、D05“预算无限”及“预算无线”歧义提示。仍需在真人连说中验收实机触发。
- [x] 选用 Qwen Audio 3.1 作为百炼默认模型，静音断句 300 ms，完整条件立即预览。完成 [E18 B02 云端与浏览器复测](experiments/E18/README.md)，同一条音频两次从估算末声到正确候选分别为 1303 和 790 ms。多轮真人 P95 仍待验收。
- [x] 服务与冒烟入口读取根目录可选 `.env`，进程变量优先。新增[百炼小规模自测](../backend/smoke_cloud.py)，Qwen 真接口接收 400 毫秒静音并正常结束。
- [x] 接入百炼四种模型、术语上下文与热词表，展示实际通道。桩测覆盖增量、定稿、取消、断连和资源释放。四款真实接口回放见 E18。
- [x] 「说完了」「结束语音」「就这些」在尾句定稿时停录，收到 finished 后提交一次。仅有口令不提交。浏览器在 1440 和 390 像素宽度通过模拟语音复测。
- [x] 普通模式按开关保存 WAV、转写、预览及 Agent/Harness 核验结果。验证取消、关闭开关、跨模式关联、临时模式零写入与 SSE 重读去重。清理见[维护手册](上线与维护.md)。
- [x] 复现旧实验测试找不到 matrix-main.jsonl 的问题，修正归档路径和 UTF-8 解码。运行 `.venv/Scripts/python -m unittest discover -s demo/experiments` 通过。
- [ ] 在更多真人改口中验收误触发率和改口绘制 P95，检查 300 ms 断句是否拆散预算、否定与结束口令。
- [x] 落地独立 `SpeechAdapter` 与 Skydive 风格双工调度层（流式转写防抖、打断取消、只读快速预览）。
- [x] 实现 `criteriaRevision` 与 `viewActionRevision` 双修订号分离，彻底解决历史 E16 的同轮自动刷新误拦截，同时守住手选与换位保护。
- [ ] 验收 PRD **V04、V08**（边说边改口不被旧响应覆盖、改口绘制 P95、本机 90 天恢复、长期保留与删除；纯实验对比选定最优后直接配置锁定，不留冗余实验模块）。
- [x] **【前端架构与 UI 重构 · 按 07 专篇落地】** 引入 Tailwind CSS v4 + Design Tokens，将 `frontend/src/main.tsx`（1205 行单体）拆分为 `styles / services / app / features / components` 分层，落地滑出式导购/详情抽屉、Skydive 语音 HUD 与非阻塞弹窗，并通过 `frontend/voice.test.mjs` 与 `backend/test_browser.py`（1440px / 390px）回归。

### Phase 4 · 真实首发数据核验与上线（工程回归通过，未上线）

- [x] 提供 [Ubuntu 22.04 2C2G 部署包](../deploy/README.md)与[离线部署测试](../backend/test_deploy.py)。未公开发布。
- [x] 整理[商品详细参数采集规范](商品详细参数采集规范.md)，列出三品类全量采集字段、键帽高度体系、前高测量口径及原表完整规格索引。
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


## 2026-12-25 · 知识百科与跨品类检索（本机，未发布）

- [x] V05、V07 共享[分词、向量与加权 RRF](../backend/infrastructure/retrieval.py)，正文进入索引。知识问答跨三品类召回，近分优先当前页面，最多返回三段。向量缓存不保存问题，重排失败保留融合顺序。商品混合召回仍关闭。
- [x] 整理[规则、官方资料和社区说法](../knowledge/README.md)，[来源台账](../knowledge/sources.json)登记 52 项，51 项已核验。HHKB 旧链接返回 403，原卡降为草稿。静电容由另行核实的 REALFORCE 资料支撑。共 78 条可导出，1 条草稿。与上轮 37 条正式卡、4 条草稿相比，新增 38 条，4 条转正，1 条降级。
- [x] [离线评测](../backend/knowledge_eval.py)覆盖全部正式段落。94 题含 81 个正例（61 个跨品类）和 13 个拒答。旧线性 Top-3 命中 20/81，拒答 6/13。RRF 和 RRF 加重排均为 81/81、13/13。词法向量和重排替身用于回归，题集参与调参，不能据此推断真实模型收益。复现可在键盘页问线性轴触发力，在键帽页问买键帽能不能分期付款，后者应拒答。
- [x] 按[维护手册](上线与维护.md)运行后端 49 项（含 14 项新增检索单测）、Node 36 项、历史实验 2 项，均通过。前端构建通过，默认 Prettier 对 34 个 CRLF 文件告警，按自动识别换行检查通过。Chrome 手机宽度首次在模拟试听状态断言失败，未改断言，之后两轮 1440 和 390 均通过。知识导出通过 check_cards 和临时商品夹具的 release check，临时库验证 78 条导入与默认 16 条恢复。
- [ ] 真实密钥下独立留出题评估阈值与长句泛化；重新核验受阻来源、正式商品证据和真人验收后再申请发布。联调回退可关闭两个模型通道，运行 `.venv/Scripts/python -m backend.seed` 后重启。未切换正式快照。

### 2026-12-25 · 真模型、真向量重排与浏览器全量复测

- **真模型与云端接口冒烟**：运行 `.venv/Scripts/python -m backend.smoke_live` 与 `backend.smoke_cloud` 均通过（使用 `.env` 配置的 DeepSeek 与百炼接口）：
  - `smoke_live`：V03（K01/K431 差价 24000 分、声级差 13 dBA）、V05（同轮并发 QueryAgent + RAGAgent，K01/K03 引用 `playback,level`）、V06（触发换轴确认卡 `ui.propose` K546/K864）、V07（`ZXQ987` 明确拒答）全部通过；
  - `smoke_cloud`：`text-embedding-v4` 返回 1024 维向量，`qwen-audio-3.1-asr-flash-streaming` 接收 400 ms 静音正常结束。
- **78 条正式词卡真向量与重排抽测**：配置 `KEYMIND_EMBEDDING_MODEL=text-embedding-v4` 与 `KEYMIND_RERANK_MODEL=gte-rerank-v2` 进行实测：
  - 冷启动首次编码 78 条词卡（串行分批）耗时 `32.06s`，超过 `retrieve` 的 4 秒上限会触发词法降级；预热写入 `.local/vectors/`（1.77 MB）后，8 条代表性提问（含跨品类 `PBT 和 ABS 区别`、`线性轴触发力`、`Cherry 和 OEM 哪个更低`，社区黑话 `麻将音更安静吗`，以及 4 条拒答 `ZXQ987 的试听音量`、`购买键盘可以开电子发票吗`、`这把键盘的保修期有多久`、`键盘上的按键怎么拆下来清理？`）在 `RealEmb+RRF` 下 **8/8 命中与正确拒答**（单次 1.88–3.84s，`PBT` 首条余弦相似度 `0.910`）；
  - `gte-rerank-v2` 实测往返耗时 `5.08s`，超过 `Reranker` 的 1.5 秒上限，按设计自动降级保留 RRF 原序，未阻断返回。
  - **向量连接复用优化与 94 题全量真向量对照**：在 [retrieval.py](../backend/infrastructure/retrieval.py) 复用同事件循环下的 `httpx.AsyncClient` 连接池，并对 `text-embedding-v*` 超过 10 条的文档分批采用 4 并发编码；在 [knowledge_eval.py](../backend/knowledge_eval.py) 增加 `Top-1/2/3`、`P50/P90/P95/P99` 及显式 `--live` / `--rerank` / `--eval-file` 开关（默认仍为离线替身零费用回归）。
  - 78 条词卡冷启动编码由 `32.06s` 降至 **`3,332.4 ms`（3.33s）**（落入 4 秒上限内）；
  - 94 题全量 `text-embedding-v4` + RRF（热缓存 40.8 ms，降级 0）：**`Top-1 = 81/81 (100.0%)`、`Top-2 = 81/81`、`Top-3 = 81/81`、拒答 `13/13 (100.0%)`**（对比离线替身 RRF `Top-1 = 71/81`、`Top-2 = 80/81`、`Top-3 = 81/81`）；单次检索延迟 **`P50 / P90 / P95 / P99`** 由优化前 `1623.9 / 2119.5 / 2329.6 / 2585.6 ms` 降至 **`378.9 / 665.9 / 799.6 / 1876.5 ms`**。
  - 注意：`eval.tsv` 曾参与前期调参，尚未在独立留出题集上完成盲测。
- **前端构建与双宽度浏览器回归**：`prettier --end-of-line auto --check "frontend/src/**/*.{ts,tsx,css}"` 通过；`npm.cmd --prefix frontend run build` 通过（350 个模块，生成 `frontend/dist`）；`python -m backend.test_browser` 在 1440×860 与 390×860 均通过，并在 `.local/ui/` 留存 22 张双宽度页面截图。
- **语音预览边界修复与离线全量回归**：修补 `C02` 纯科普问句、`D05` “预算无线”歧义提示与 `D04` “就是这些”结束口令；`pipelines/video_intake`（38 项）、Node（36 项）及 Python 后端全量单测（49 项）均已通过，待本轮最终文档校验后一并提交推送。

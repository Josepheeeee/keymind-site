# 执行提示词 · 分支 `codex/voice-hud-recording`

> **用途**：本文件为可直接交给 GPT / Codex 执行的完整开发与自测指令。实施前必须先阅读根目录 [AGENTS.md](../../../AGENTS.md)，严格遵守仓库协作约定与简体中文交付要求。

---

## 0. 开始前必做核对

1. 确认当前处于分支 `codex/voice-hud-recording`（执行 `git rev-parse --show-toplevel`、`git branch --show-current`、`git status --short`），不要覆盖他人未提交修改，**不要切回 `main`，不要自行 `git push` 或触发公网部署**。
2. 阅读受影响的规范文档：
   - [docs/PRD.md](../../PRD.md)（重点：第 3.3 节实时语音、第 4 节历史与临时模式、V04 / V08 / V10）
   - [docs/technical/03-实时语音与Skydive调度设计.md](../../technical/03-实时语音与Skydive调度设计.md)
   - [docs/technical/07-前端架构与UI交互设计.md](../../technical/07-前端架构与UI交互设计.md)
   - [docs/上线与维护.md](../../上线与维护.md)
3. 严禁修改 `public/` 静态教学基线目录（保持 `tests/search.test.js` 10/10 不受影响）；严禁提交任何 `.env`、密钥或 `.local/` 下的录音与缓存文件。

---

## 1. 本次需求目标（已与产品负责人逐项确认）

本次在 **v2 主站（`frontend/` + `backend/`）** 上聚焦四块联动改动，按可单独验证的模块顺序实现：

### 目标 A · 采音默认自动录音留存（全场景默认开启，测试阶段标记）

1. **后端默认开启录音落盘**：
   - 修改 [backend/composition.py](../../../backend/composition.py)：将 `KEYMIND_VOICE_LOG` 的默认行为由“仅等于 `'1'` 时开启”改为**只要未显式设为 `'0'` 即默认开启**（即 `os.getenv("KEYMIND_VOICE_LOG", "1") != "0"`）。
   - 保留显式设置 `KEYMIND_VOICE_LOG=0` 时可彻底关闭留存的能力（确保 CI 与后续上线前可一键关闭）。
   - 保持百炼默认模型 `qwen-audio-3.1-asr-flash-streaming` 及 `max_sentence_silence = 300` ms 不变（本次不调整断句参数，等待真机录音数据积累后再评估）。
2. **完整记录取消与异常轮次的状态**：
   - 扩展 [backend/infrastructure/voice_trace.py](../../../backend/infrastructure/voice_trace.py) 与 [backend/infrastructure/speech.py](../../../backend/infrastructure/speech.py)：
     - 每轮录音目录 `.local/voice-traces/<traceId>/` 继续保存 `audio.wav`（16 kHz / 16-bit / mono）、`asr_events.jsonl`、`turn_trace.jsonl`，并写入轻量元信息文件 `meta.json`（含 `traceId`、`createdAt`、`status`：`recording | completed | cancelled | error`、`durationMs`、`provider`、`model`、`finalTranscript`、`criteriaSummary` 等）。
     - **用户中途点击「取消本轮」或异常断连时，仍保留已录制的 `audio.wav` 与事件日志**，仅将 `status` 标记为 `cancelled` 或 `error`，便于测试阶段排查识别与断句问题。
     - 严格沿用脱敏与路径安全约束：只允许 32 位十六进制 `traceId` 访问，禁止路径穿越，不暴露本机绝对路径或任何 API Key。

### 目标 B · 彻底移除「临时模式」（前后端 + 测试 + 文档同步清理）

产品当前阶段不再需要临时模式，需**全栈彻底移除**（而非仅隐藏按钮）：

1. **前端清理**：
   - [frontend/src/app/AppShell.tsx](../../../frontend/src/app/AppShell.tsx)：移除顶栏「记录」菜单中的「临时模式 / 退出临时模式」入口、`临时` 标签切换、临时模式顶部横幅。
   - [frontend/src/app/store.tsx](../../../frontend/src/app/store.tsx)：移除 `mode` 状态、`temporary` 派生字段、`switchMode()`、`exitTemporary()` 及 `ag-ui/runs/exit/cancel` 调用；所有请求不再区分 temporary。
   - [frontend/src/app/persistence.ts](../../../frontend/src/app/persistence.ts)：移除 `mode === "temporary"` 跳过分支，仅保留普通模式的 90 天 / 长期保留、滚动恢复与「删除记录」。
   - [frontend/src/components/FeedbackModal.tsx](../../../frontend/src/components/FeedbackModal.tsx)、[frontend/src/features/compare/DetailDrawer.tsx](../../../frontend/src/features/compare/DetailDrawer.tsx)、[frontend/src/features/compare/ShoppingCart.tsx](../../../frontend/src/features/compare/ShoppingCart.tsx)、[frontend/src/features/compare/SoundPlayer.tsx](../../../frontend/src/features/compare/SoundPlayer.tsx)、[frontend/src/features/catalog/types.ts](../../../frontend/src/features/catalog/types.ts)：清理所有 `temporary` / `Mode` 引用。
2. **后端清理**：
   - [backend/presentation/api.py](../../../backend/presentation/api.py)、[backend/application/guard.py](../../../backend/application/guard.py)、[backend/application/orchestrator.py](../../../backend/application/orchestrator.py)、[backend/infrastructure/speech.py](../../../backend/infrastructure/speech.py)、[backend/infrastructure/voice_trace.py](../../../backend/infrastructure/voice_trace.py)：移除 `temporary` 模式分支、`feedback` 的 temporary 403 拦截、`TraceStore` 对 `mode == "normal"` 的条件限制及 `exit` 临时清理逻辑（保留正常请求取消接口 `/api/v1/ag-ui/runs/{turn}/cancel`）。
   - 接口字段处理：统一移除无意义的 `mode: "temporary"` 分支；若 `Meta` 仍保留 `mode` 字段，请确保前后端契约一致（推荐直接清理冗余 `mode` 字段或固定默认，同步更新相关测试和接口契约文档）。
3. **测试与文档同步**：
   - 更新 [backend/test_agents.py](../../../backend/test_agents.py)、[backend/test_catalog.py](../../../backend/test_catalog.py)、[backend/test_phase2.py](../../../backend/test_phase2.py)、[backend/test_phase3.py](../../../backend/test_phase3.py)、[backend/test_browser.py](../../../backend/test_browser.py) 中涉及临时模式的断言，改为覆盖“普通模式恢复、删除记录清理、默认自动录音留存与取消轮次保留”。
   - 同步更新 [docs/PRD.md](../../PRD.md)（更新第 4 节与 V08）、[docs/技术设计与架构.md](../../技术设计与架构.md)、[docs/technical/03-实时语音与Skydive调度设计.md](../../technical/03-实时语音与Skydive调度设计.md)、[docs/technical/06-接口契约与演进路线.md](../../technical/06-接口契约与演进路线.md)、[docs/technical/07-前端架构与UI交互设计.md](../../technical/07-前端架构与UI交互设计.md)、[docs/上线与维护.md](../../上线与维护.md)。

### 目标 C · 测试阶段临时「录音回听抽屉」（必须模块级隔离、带明确标记、可整块移除）

> **硬性架构要求**：本能力仅用于当前测试阶段的数据核对与识别调优，**后续上线前要整块删除**。因此必须做到**高内聚、低耦合、明确标注 `TEMP_TEST_ONLY` / 「测试临时」**，移除该目录及对应注册入口后主站仍能零报错编译与运行。

1. **后端独立路由模块**（建议新建独立文件 `backend/presentation/voice_review_temp.py`，头部注释清晰标明 `TEMP_TEST_ONLY: 上线前移除`）：
   - 仅当 `traces` 启用（即 `voiceLog=True`）时挂载以下同源 API（受 `valid_origin` 保护）：
     - `GET /api/v1/dev/voice-traces`：列出已保存的录音记录（按创建时间倒序），返回 `traceId`、`createdAt`、`durationMs`、`status`（`completed` / `cancelled` / `error` / `recording`）、`provider`、`model`、`transcript`（合并的最终/最新转写文本）、`criteriaSummary`（最近一次解析出的条件摘要，若无则为空）、`hasAudio`。
     - `GET /api/v1/dev/voice-traces/{traceId}/audio`：流式/Range 返回对应 `audio.wav`（`audio/wav`，`X-Content-Type-Options: nosniff`，严格校验 `traceId` 为 32 位十六进制）。
     - `DELETE /api/v1/dev/voice-traces/{traceId}`：删除单条录音目录（含 WAV 与 jsonl）并从内存活跃表移除。
     - `DELETE /api/v1/dev/voice-traces`：一键清空 `.local/voice-traces/` 下所有录音目录并清空活跃表。
   - **安全约束**：禁止暴露文件系统绝对路径；正在录制的活跃 trace 删除前先安全关闭文件句柄或拒绝冲突；所有删除走 `POST` 或 `DELETE` 时必须走 `valid_origin` 同源校验。
2. **前端独立特性模块**（新建独立目录 `frontend/src/features/voice-review/`，如 `VoiceReviewDrawer.tsx` + `voiceReviewApi.ts` + `voice-review.css`，头部均标注 `TEMP_TEST_ONLY`）：
   - **入口**：放在顶栏「记录」`<details>` 菜单中（仅在 `features.voiceLog` 为真时显示「录音回听（测试）」按钮），点击滑出右侧抽屉（桌面宽约 `460px`，窄屏 `100vw`，`Esc` 与遮罩点击可关闭，不引入原生 `confirm`/`alert`，复用 [ConfirmDialog.tsx](../../../frontend/src/components/ConfirmDialog.tsx) 做删除/清空确认）。
   - **界面标记**：抽屉头部醒目标注徽章「测试阶段临时工具 · 上线前移除」。
   - **每条记录展示**：
     - 录制时间、时长（如 `00:07`）、状态标签（已完成 / 已取消 / 异常）与识别通道/模型名；
     - 内置音频回放控件（`<audio controls>` 或复用站内互斥播放控制，确保不会与商品键音同时叠播）；
     - 识别转写全文（无转写时显式标「未识别出有效文字」）；
     - 解析出的条件摘要（如 `≤ 450 元 · 必须无线`，无则不硬凑）；
     - 单条「删除」按钮。
   - **顶部操作**：支持「刷新列表」与「一键清空全部录音」（走 `ConfirmDialog` 危险态二次确认）。

### 目标 D · `VoiceHud` 实时识别完整体验增强（对齐暖白松绿视觉）

严格围绕 [frontend/src/features/voice/VoiceHud.tsx](../../../frontend/src/features/voice/VoiceHud.tsx)、[frontend/src/voice.ts](../../../frontend/src/voice.ts)、[frontend/src/app/store.tsx](../../../frontend/src/app/store.tsx) 与 [frontend/src/features/compare/composer.css](../../../frontend/src/features/compare/composer.css) 落地以下 5 项增强（必须保持暖白 `#fdfcf8` / 松绿 `#263e2b` 视觉统一，且在 `1440px` 与 `390px` 下均无横向溢出）：

1. **明确的三阶段状态机 + 首段 PCM 缓冲防丢首字**：
   - 将语音生命周期明确区分为 `connecting`（正在连接麦克风与识别服务）→ `listening`（收到 WebSocket `ready` 后进入「正在听」，计时器此时才开始走）→ `finishing`（正在定稿…）。
   - **首段缓冲防丢字**：在 `SpeechAdapter.open()`（[frontend/src/voice.ts](../../../frontend/src/voice.ts)）中，拿到 `getUserMedia` 并加载 `pcm.js` `AudioWorklet` 后即可开始本地环形/队列缓冲（上限约 2 秒，如 20 帧 × 100 ms = 64 KB PCM，超出丢弃最旧帧），一旦 WebSocket 收到 `ready` 立即按序补发缓冲帧，再无缝切回实时发送；若在 `ready` 前取消或断连，立刻释放缓冲与音轨。
   - 建连阶段在 `VoiceHud` 显示「正在连接…」、弱化静态波形，文案提示「正在连接麦克风与识别服务，马上就绪（提前开口会自动缓冲）…」。
2. **双层字幕流（已定稿 vs 识别中）与扩充高亮**：
   - 不再把 `voice.final` 和 `voice.partial` 混成同一样式。改为：
     - **已定稿句段（`final`）**：深色清晰正体（`#1e2f1d`）+ 条件词底色高亮；
     - **识别中增量（`partial`）**：浅色斜体（`#70806e`，`font-style: italic`）+ 末尾光标，让用户一眼看清哪些字已稳定、哪些字还在动态修正。
   - 扩充 `Transcript` 条件高亮正则，覆盖：`maxFen`（含上限/以内/改到）、`minFen`（以上/起/下限）、预算区间（如 `450到550` / `450-550` / `450~550`）、`wireless`（无线/有线）、`quiet`（静音轴）、`numpad`（数字区）、`layout`（`60%/65%/75%/98%/100%/TKL`）、`requiredQty`（轴体颗数，如 `87颗`）、`preference` / `equalPriorityGroups`（安静/静音优先、便宜/省钱/低价）。继续严守「不给已手动锁定字段或否定前缀词错误高亮」的规则。
3. **独立条件芯片 + 手动锁定标记（`🔒`）**：
   - 在 `VoiceHud` 底部操作行上方/左侧，将当前生效条件渲染为独立芯片（沿用现有 `activeFields` + `describe`），旁显 `匹配 N 款`：
     - 语音解析出的条件芯片支持点击 `×` **就地移除并立即触发 `manual()` 手动锁定**，后续重复转写不会把它盖回；
     - 用户手动改过或锁定的条件芯片使用独立锁态样式并带 `🔒`（含无障碍标签 `aria-label="已手动锁定"`），视觉上与语音条件清晰区分。
4. **歧义与零匹配内联提示条**：
   - 当 `catalog/preview` 返回 `hint`（如 `请说明是“预算不限”还是“必须无线”`、`要改预算下限还是上限？`、`请说明明确的预算区间。`）或 `preview.total === 0` 时，直接在 `VoiceHud` 字幕下方渲染琥珀色内联提示条（`.voice-inline-hint`），不再只依赖页面角落的全局 Toast，且在条件恢复正常或新有效预览返回后自动清除。
5. **临时「REC 自动留存中」标识（可随回听模块关闭/移除）**：
   - 当 `features.voiceLog` 为真时，在 `VoiceHud` 顶部音轨栏显示克制的红色脉冲点 + 「REC 留存中（测试）」小徽章（`connecting` 时显示静态点「自动留存·测试」；遵循 `prefers-reduced-motion: reduce` 禁用脉冲动画）。`features.voiceLog` 为假时不渲染。

---

## 2. 强制保留的兼容性与不变式

- 保持 [frontend/src/voice.ts](../../../frontend/src/voice.ts) 对 `Skydive`、`SpeechAdapter`、`finishCommand` 的导出契约兼容 [frontend/voice.test.mjs](../../../frontend/voice.test.mjs)，并**新增单测**覆盖：首段 PCM 缓冲在 `ready` 后顺序补发、超时/取消时清空缓冲、上限截断行为。
- 保持 `criteriaRevision` 与 `viewActionRevision` 双修订号防乱序与手选隔离不变。
- 保持 [backend/test_browser.py](../../../backend/test_browser.py) 中所有核心无障碍定位锚点（`<article>`、`.empty`、`<footer>`、`aria-label="语音筛选"` 等）可稳定回归，并新增覆盖：
  - `VoiceHud` 建连态 → `ready` 双层字幕（`final` vs `partial`）、内联歧义提示、芯片点击移除并锁定、临时 REC 标识；
  - 顶栏「记录」→「录音回听（测试）」抽屉打开、展示状态/转写/音频控件、单条删除与一键清空；
  - 确认页面上已不存在任何「临时模式」按钮或横幅。

---

## 3. 验证清单（修改完成后必须全部实际执行并贴出结果）

在仓库根目录（Windows PowerShell 5.1）依次执行以下全部离线回归，全部通过才算完成：

```powershell
# 1. 前端格式检查与构建
pnpm --dir frontend exec prettier --end-of-line auto --check "src/**/*.{ts,tsx,css}"
pnpm --dir frontend run build

# 2. Node 全量离线测试（含旧静态教学站 10 项 + 前端语音状态机新增用例）
node --test tests/*.test.js frontend/*.test.mjs

# 3. 后端、历史实验与 E18 离线测试
$env:KEYMIND_ASR_PROVIDER = 'local'
$env:KEYMIND_VOICE_LOG = '0'
$env:KEYMIND_EMBEDDING_MODEL = ''
$env:KEYMIND_RERANK_MODEL = ''
$env:NO_PROXY = '127.0.0.1,localhost'
.venv/Scripts/python -m backend.seed
.venv/Scripts/python -m unittest discover -s backend -p "test_*.py" -v
.venv/Scripts/python -m unittest discover -s demo/experiments -v
.venv/Scripts/python -m unittest discover -s docs/experiments/E18 -v

# 4. 另跑专项检查：不设 KEYMIND_VOICE_LOG 时默认开启 voiceLog=True
Remove-Item Env:KEYMIND_VOICE_LOG -ErrorAction SilentlyContinue
.venv/Scripts/python -m unittest backend.test_phase3 -v

# 5. 双宽度（1440×860 与 390×860）浏览器端到端回归 + 留存截图供监督验收
$env:KEYMIND_VOICE_LOG = '0'
$env:KEYMIND_UI_SCREENSHOTS = '1'
.venv/Scripts/python -m backend.test_browser
```

---

## 4. 文档更新与交付输出要求

1. 按 [AGENTS.md](../../../AGENTS.md) 同步更新：
   - [docs/PRD.md](../../PRD.md)、[docs/技术设计与架构.md](../../技术设计与架构.md)、[docs/technical/03-实时语音与Skydive调度设计.md](../../technical/03-实时语音与Skydive调度设计.md)、[docs/technical/06-接口契约与演进路线.md](../../technical/06-接口契约与演进路线.md)、[docs/technical/07-前端架构与UI交互设计.md](../../technical/07-前端架构与UI交互设计.md)、[docs/上线与维护.md](../../上线与维护.md)
   - [docs/TASKS.md](../../TASKS.md)（更新本次进度）
   - [CHANGELOG.md](../../../CHANGELOG.md)（在“未发布”段记录用户可见变化，并明确标注录音回听抽屉为测试阶段临时工具）
2. 最终回复使用**简体中文**，按以下结构交付，供监督 Agent（Antigravity）逐项验收：
   - **改动清单**（按 A/B/C/D 四个目标列出改动文件与关键设计；单独列出所有 `TEMP_TEST_ONLY` 文件与移除步骤）
   - **验证证据**（逐条贴出上述全部命令的实际通过数、新增用例清单及 `.local/ui/` 截图清单）
   - **未测部分**（诚实列明：如未连接真实百炼 API Key / 真机麦克风 P95 / 真实手机软键盘等）
   - **回退方法**（单分支回退方式及临时模块独立移除方法）
   - **暂存与提交提醒**：只提交本分支相关代码与文档改动，**不要 `git push`**，等待监督验收通过后再由用户授权推送。

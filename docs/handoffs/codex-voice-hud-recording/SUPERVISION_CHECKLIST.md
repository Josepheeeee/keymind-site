# 监督验收清单 · 分支 `codex/voice-hud-recording`

> **监督角色**：Antigravity（独立审查 GPT / Codex 的代码差异、测试证据、临时模块可移除性与 1440/390 截图，不轻信口头“已完成”声明）。

---

## 1. 静态代码与架构边界核查

- [ ] **分支与工作区洁净度**：确认改动全部落在 `codex/voice-hud-recording`，未动 `public/`，未把 `.env`、密钥、`.local/` 纳入暂存或提交。
- [ ] **临时模式彻底清除**：全局 grep `temporary`、`switchMode`、`临时模式`、`exitTemporary`（排除归档 `docs/archive/` 与 `tempfile.TemporaryDirectory`），确认前后端与活跃文档无残留死代码或旧按钮。
- [ ] **默认自动录音留存**：
  - `backend/composition.py` 在未设置 `KEYMIND_VOICE_LOG` 时默认启用 `TraceStore`，设 `KEYMIND_VOICE_LOG=0` 时可完整关闭。
  - `meta.json` 正确记录 `completed` / `cancelled` / `error` 状态，取消与断连轮次仍保留 WAV 供排查。
  - `traceId` 校验严格限制 32 位 hex，无路径穿越，无 API Key / 绝对路径泄露。
- [ ] **`TEMP_TEST_ONLY` 模块可整块移除性**：
  - 后端临时回听路由独立封装在单文件（如 `backend/presentation/voice_review_temp.py`），仅在 `traces` 启用时挂载，且走 `valid_origin` 校验。
  - 前端临时回听抽屉独立封装在 `frontend/src/features/voice-review/`，顶部和 UI 均有「测试阶段临时工具」标记；检查主代码仅有一处条件挂载入口，删掉该模块后主流程零报错。
  - 确认单条删除与一键清空走站内 `ConfirmDialog`，无浏览器原生 `confirm/alert/prompt`。
- [ ] **`VoiceHud` 完整增强核查**：
  - `SpeechAdapter.open()` 实现建连前首段 PCM 缓冲（带上限保护）、`ready` 后按序补发、取消/断连即时释放音轨与缓冲。
  - `VoiceHud` 明确区分 `connecting` / `listening` / `finishing` 状态，收到 `ready` 前不开始走秒表也不谎称“正在听”。
  - `final` 与 `partial` 双层视觉分离（深色正体 vs 浅色斜体）；扩充后的高亮覆盖区间/颗数/偏好且不误标否定词与锁定字段。
  - 生效条件以独立芯片展示，点击 `×` 触发 `manual()` 锁定；手动锁定芯片有 `🔒` 标识；歧义与零匹配在浮窗内联显示。
  - 临时 `REC` 徽章尊重 `prefers-reduced-motion: reduce`，且随 `features.voiceLog` 开关显示。

---

## 2. 独立复跑验证命令（监督方亲自执行）

- [ ] `pnpm --dir frontend exec prettier --end-of-line auto --check "src/**/*.{ts,tsx,css}"`
- [ ] `pnpm --dir frontend run build`
- [ ] `node --test tests/*.test.js frontend/*.test.mjs`（确认新增首段缓冲单测与旧 10 项静态站测试全过）
- [ ] 后端与实验全量离线单测（同时覆盖 `KEYMIND_VOICE_LOG=0` 与未设置默认值两种场景）
- [ ] `KEYMIND_UI_SCREENSHOTS=1 .venv/Scripts/python -m backend.test_browser`（1440×860 与 390×860 均无横向溢出）

---

## 3. 视觉截图人工审看（`.local/ui/`）

- [ ] 桌面 1440px 与手机 390px 下 `VoiceHud` 建连态、双层字幕态、歧义/锁标态排版清晰、无遮挡、无文字重叠、无横向滚动条。
- [ ] 桌面 1440px 与手机 390px 下「录音回听（测试）」抽屉布局正常，状态标、播放器、转写文本、删除按钮完整可点。
- [ ] 顶栏「记录」菜单中已无「临时模式」项，页面无临时模式横幅。

---

## 4. 文档同步与退回条件

- [ ] `PRD.md`、`技术设计与架构.md`、`03`、`06`、`07`、`上线与维护.md`、`TASKS.md`、`CHANGELOG.md` 均与实际代码一致，未把未上线变化标为已发布。
- **任意以下情况直接退回 GPT 修正**：
  1. 存在未清理的临时模式死代码或失效测试；
  2. 临时回听逻辑与主业务紧耦合、无法清晰识别和整块删除；
  3. 仅改 UI 未补首段 PCM 缓冲或缺少对应自动化单测；
  4. 390px 窄屏存在横向溢出或浮窗遮挡关键按钮；
  5. 未实际运行测试或虚报测试结果。

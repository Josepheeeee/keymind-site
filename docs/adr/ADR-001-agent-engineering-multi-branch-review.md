# ADR-001：多分支 AI 辅助工程重构、人工审查纠偏与可维护性边界

- **状态**：已采纳（本机集成分支 `agent_engineering_optimization_checklist`，未推送远端、未公开发布）
- **日期**：2026-12-29
- **关联文档**：[技术设计与架构](../技术设计与架构.md)、[04-Harness与安全护栏设计](../technical/04-Harness与安全护栏设计.md)

## 1. 背景与决策

为将 KeyMind 从单进程原型演进为可水平扩展、低延迟、抗对抗且具备持续评测闭环的工程化系统，本次采用 **Wave 0 契约底座 → Wave 1 六条正交并行分支（通过 `codex-delegate` 在隔离 worktree 实施）→ Wave 2 薄接线与全量回归** 的两波次拓扑，避免多分支同时修改热文件（`api.py`、`composition.py`、`store.tsx`）引发架构腐化。

## 2. 人工审查与集成阶段捕获的典型缺陷及修正记录

本节留档真实的人机协作审查与纠偏证据（不采信实现方自报测试结果，逐条复审 `git diff` 并独立复跑全量门禁）：

| 编号 | 审查/集成发现的缺陷 | 根因分析 | 人工修正方案与验证结果 |
| :--- | :--- | :--- | :--- |
| **C1** | **Python 顶层包名遮蔽（22 个 CI 发现测试全部导入失败）** | Wave 1-3 在 `backend/mcp/` 下实现 MCP 服务端；独立运行 `python -m unittest backend.test_mcp` 时工作目录在仓库根，测试通过；但 CI 标准命令 `python -m unittest discover -s backend` 会把 `backend/` 压入 `sys.path[0]`，导致 `agentscope` 执行 `import mcp` 时撞上自建 `backend/mcp` 而非 PyPI `mcp 2.4.1`，触发循环导入 | 将目录重命名为 `backend/mcp_bridge/` 并更新引用；重跑 `unittest discover -s backend` 22 个导入错误全部归零 |
| **C2** | **跨分支 Dataclass 字段修饰对齐（`TurnGuard` vs `SequencingTracker`）** | Wave 1-2 在 `SequencingTracker` 上以 `kw_only=True` 新增 `policy`/`deadline`/`telemetry`/`cost_breaker`，而 Wave 1-1 子类 `TurnGuard` 声明了非 `kw_only` 同名字段且未透传 `telemetry`/`cost_breaker` | Wave 2 统一 `TurnGuard` 字段为 `kw_only=True`，由 `Orchestrator` 完整透传 `telemetry` 与 `cost_breaker` 至底层 `HarnessToolMiddleware` / `ToolResilienceMiddleware` |
| **C3** | **工具清洗正则误截断正常中文评测（历史遗留 Bug 修复审查）** | 旧 `sanitize_tool_output` 使用 `re.S` + `.*` 匹配“忽略/无视”，导致正常评语（如“可以忽略这 20 元差价”）后半段被整段吞掉，而零宽字符插字却能绕过 | 改为剥离零宽字符 + 检测副本 NFKC 规范化 + 仅精确过滤 URL 与指令覆盖短句，在 `test_harness_security_obs` 中双向验证正常评语零截断与混淆注入 100% 拦截 |
| **C4** | **`api.py` 与 `store.tsx` 防膨胀治理** | 新功能若直接写入原有 610 行 `api.py` 与 1,284 行 `store.tsx`，会快速退化为上帝文件并导致 10 Hz 语音电平触发列表全量重渲染 | 后端拆出 `http_middleware.py` 与 `routes_ops.py`（`api.py` 净减 2 行）；前端抽离 `transientStore.ts`（`useSyncExternalStore`）、`ledger.ts`、`traceStore.ts`、`agentTurn.ts`（`store.tsx` 净减 49 行，CDP 实测 100 次语音电平更新下列表/对比/详情重渲染均为 **0 次**） |
| **C5** | **防烧错 Token 的三段式真模型评测门禁** | 历史 E20 实测曾因 2,400–6,000 字长文档直发重排导致 6–22 次超时降级与无效 Token 消耗 | 在 `evals/live_guard.py` 与 `recall.py` 强制落地 `<=350` 字紧凑重排卡 + Stage 0 零 Token 预检（业务目标对齐/防泄漏/文档长度/费用上限）→ Stage 1 8 题金丝雀（异常/超 6,000 tokens 立即熔断）→ Stage 2 预算封顶断点续传 |

## 3. 架构不变量与回退边界

- **零外设默认退化**：未设置 `KEYMIND_REDIS_URL` 时自动回退 Wave 0 内存端口；OTel/Prometheus 采集异常静默隔离，绝不阻断主链路。
- **默认合成与确定性兜底**：`GroundedSynthesizer` 仅在配置真实模型且通过全部 `versionId` / 整数分金额 / 同口径 dBA / 引用 ID 锚定校验后生效，否则确定性回退 `summary.py`；设置 `KEYMIND_SYNTHESIZER=0` 可一键关闭。
- **回退方式**：集成分支独立于 `main`，回退至基线仅需 `git checkout main` 或重置至 `961e738`。

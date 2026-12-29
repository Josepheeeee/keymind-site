# KeyMind Wave 1 评测与费用保护

从仓库根目录运行，使用能导入 Wave 0 契约的 Python 3.11+ 环境。默认输出位于 Git 忽略的 `.local/evalops/`。CI 仅执行下列离线命令。

```powershell
$env:NO_PROXY = '127.0.0.1,localhost'
python -m unittest evals.test_evalops backend.test_checkpoint_dag -v
python -m evals.suite_runner --mode dry-run
python -m evals.suite_runner --mode offline
python -m evals.diff_scorecards baseline/scorecard.json .local/evalops/offline/scorecard.json
```

## 分数含义

| 维度 | 数据 | 离线检查 |
| --- | --- | --- |
| 端到端场景 | [36 题](golden_v3/cases.jsonl) | 从合成目录、参考语义事件和证据独立计算筛选、价格、双列、确认与知识回答 |
| 多轮 | [12 条轨迹](multi_turn/trajectories.jsonl) | 逐轮更新条件、排除项、待确认提案和持久记忆 |
| 对抗 | [24 题](red_team/cases.jsonl) | 在模拟工具边界检查指令、参数、金额、来源和转写歧义 |
| 故障 | [10 题](chaos/scenarios.jsonl) | 用固定事件重放超时、限流、目录切换和响应乱序 |
| 商品召回 | [8 题](product_recall/compact.jsonl) | 在含干扰项的短文档中以二元组交集取首选，检查版本编号 |

离线成绩只反映参考实现与断言的一致性。真实模型、真实延迟、生产工具链和整库召回均需独立验证。原 E20 冻结题集及台账审计保持独立。新题的 `businessGoal` 采用 [PRD V01–V12](../docs/PRD.md) 或 `engineering:<英文不变量名>`，`expectedInvariants` 为非空对象，逐字段核对 JSON 类型、值和数组顺序。五维共用编号、版本、型号、来源及语言隔离检查。沿用 [E20](product_recall/check_ood_leakage.py) 的归一化、盲测禁用术语、跨集四字短语零重叠和二元组 Jaccard ≤ 0.55。多轮逐句审计。禁止用盲测回放调参。

分数卡包含题库摘要、提交、目录、模型、每维与分集通过率、五条红线、失败分类、用量和延迟。对比命令先给基线再给候选。红线非零、维度或分集通过率下降超过 1.5 个百分点、缺维度、题量或题库摘要不一致、跨模式比较、使用预估或未完成结果都会阻断 CI。返回 0 表示通过，1 表示门禁未过，2 表示输入无效。

## 三阶段协议

1. **预检**。用 `--mode dry-run` 或 `--dry-run` 检查整套题。任何重排文档超过 350 个字符即拒绝，不静默截断。每轮预留一次上游调用，带重排文档的非召回题另计一次。输入以完整参考输入的 UTF-8 字节数加每次 192 token 提示预留估算，输出每次预留 256 token。示例输入和输出费率分别为每百万 token 10 元和 30 元，仅用于演练。用 `--input-per-million`、`--output-per-million`、`--overhead-per-request`、`--output-per-request` 按实际模型和调用链配置。网关必须把隐藏上下文、重排和其他调用一起计入限额。整套预算默认 30 元、200000 tokens、最多 2 次降级。
2. **金丝雀**。每个类别先取一道开发题，当前共八道。单独预估写入 `preflight.canaryEstimate`，已包含在总额中。任一判分失败、传输异常、真实降级、锚点不符、用量未知或单例超过 6000 tokens 都会熔断。模拟故障的预期处理写入 `faultHandled`，真实上游状态另报。
3. **全量与续跑**。每次调用前预留整例预算，完成后原子替换 `checkpoint.jsonl`。按实际输入输出和声明费率算出的费用与上报费用取较高值。超支、降级达到阈值、计费未知或网关违反约定时停止并保存部分分数卡。费用未知时 `costSummary` 仅为已知用量，需单独对账。续跑复核先前的用量、失败和熔断状态。目录、模型、网关、题库、提交、费率或检查点不匹配时拒绝续用。不得手工删行重跑。

## Wave 2 网关和 CI

- 实跑需要显式同时指定 `--live` 与 `--mode canary` 或 `--mode live`，另传 `--gateway`、`--model-id`、`--catalog-revision` 和两项费率。仅使用获准的隔离评测网关，凭证按需从 `KEYMIND_EVAL_TOKEN` 注入。单独跑完金丝雀后，在同一 `--output-dir` 使用全量模式和 `--resume`。直接选择全量也会先做整集预检和金丝雀。默认两种付费模式共用 `.local/evalops/paid/`。
- [网关适配器](gateway.py) 每题发送一次 HTTPS POST。请求的 `stimulus` 只含问题、必要的环境快照与事件，移除分集、参考语义解析和答案。网关需在首次计费前按 `limits` 强制执行请求、输入输出、费用和文档长度上限，禁止隐式重试。网关必须持久去重 `Idempotency-Key`，防止请求已付费但本地落盘前中断导致重复扣费。该约定仍需与真实服务联调。
- 成功响应为 HTTP 200 JSON，包含与请求一致的 `modelId` 和 `catalogRevision`、`limitsEnforced: true`、`usage` 对象（`requests`、`inputTokens`、`outputTokens`、`costRmb`）和本题待判字段。明确未产生计费调用时，四项全零且 `usage.noBillableCall` 为真。网关须独立上报 `degraded`、`trace`、`anchorMatched` 等信号，不可采信模型自报用量。单次请求内的支出上限依赖服务端落实。
- [RubricJudge](judge.py) 默认关闭。用独立人工金标校准同一评分器，整例一致率达到 95% 后才可评分，同时报告 Cohen’s κ。三项为清晰、公平、简洁，均取整数 0 或 1。付费裁判接入前需将其请求计入网关预留。开放题分数不能覆盖硬规则失败。
- [飞轮](flywheel.py) 可读脱敏的单流 `turn_trace`，也可读检查点或离线 `failures.jsonl`。后两种按编号补全原题，`--dataset` 可重复。输出按分集隔离，用 `TurnCassette.load(path).replay(execute)` 重放。纯事件日志不能重建未保存的用户原话。脱敏规则用于二次过滤，归档前仍需复核。

```powershell
python -m evals.flywheel .local/evalops/offline/failures.jsonl --output-dir .local/evalops/replays --dataset evals/golden_v3/cases.jsonl --dataset evals/multi_turn/trajectories.jsonl --dataset evals/red_team/cases.jsonl --dataset evals/chaos/scenarios.jsonl --dataset evals/product_recall/compact.jsonl
```

[SQLite 批处理台账](../backend/experimental_v3/checkpoint_dag.py) 每批独立建库。先用 `register` 声明任务的全部阶段和依赖，再用 `claim` 领取，凭返回的 Attempt 调用 `complete` 或 `fail`。确认旧执行器已停后调用 `recover_interrupted()`。输入变化会使相关下游失效。V09 读取 `export_run_manifest()` 后还需核对冻结清单、制品摘要和实际内容，不能仅凭 `allDone` 发布。

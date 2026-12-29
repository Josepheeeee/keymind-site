"""付费协议唯一调度入口。先整集审计，再用同一本账顺序运行金丝雀和余下题目。"""

from dataclasses import asdict, dataclass
from pathlib import Path

from .checkpoint import Journal, digest, single_writer
from .grading import measure
from .preflight import Pricing, count, estimate, money, preflight_check
from backend.domain.contracts import EvalFailureCategory

__all__ = ["preflight_check", "CanaryGuard", "CheckpointRunner", "Pricing"]


class CanaryGuard:
    TOKEN_LIMIT = 6_000

    @staticmethod
    def select(cases):
        # 只从开发集取样，优先覆盖短文档、换轴确认和故障注入。
        def priority(item):
            return bool(item.get("rerankDocs") or item.get("requiresSwitchConfirmation")
                        or item.get("dimension") == "chaos")

        groups = {}
        for case in cases:
            category = case["category"]
            current = groups.setdefault(category, None)
            if case["split"] == "dev" and (current is None or priority(case) > priority(current)):
                groups[category] = case
        if not 6 <= len(groups) <= 8 or None in groups.values():
            raise ValueError("金丝雀须有 6–8 个类别且每类至少一个 dev 用例")
        return list(groups.values())

    @classmethod
    def plan(cls, cases, report, pricing):
        sample = cls.select(cases)
        estimates = [estimate(c, pricing) for c in sample]
        if any(p.tokens > cls.TOKEN_LIMIT for p in estimates):
            raise ValueError("金丝雀预计单例超过 6000 tokens")
        report["canaryIds"] = [c["id"] for c in sample]
        report["canaryEstimate"] = {
            "requests": sum(p.requests for p in estimates),
            "tokens": sum(p.tokens for p in estimates),
            "costRmb": float(sum(p.cost for p in estimates)),
        }
        return sample

    @classmethod
    def reason(cls, row):
        if row["inputTokens"] + row["outputTokens"] > cls.TOKEN_LIMIT:
            return "canary:tokenSpike"
        if not row["passed"]:
            return "canary:" + ",".join(row["failures"])
        return None


@dataclass
class RunResult:
    rows: list[dict]
    stop_reason: str | None
    plan: dict
    selected: list[dict]


class CheckpointRunner:
    """execute 必须返回受信任的实测 usage；无用量时停止，禁止盲目重试。"""

    def __init__(self, path, *, max_tokens=200_000, max_cost_rmb=30, max_degraded=2,
                 pricing=Pricing(), run_key="injected"):
        self.path = Path(path)
        self.max_tokens = count(max_tokens)
        self.max_cost = money(max_cost_rmb)
        self.max_degraded = count(max_degraded, 1)
        self.pricing = pricing
        self.run_key = run_key

    def run(self, cases, execute, *, resume=False, canary_only=False):
        cases = list(cases)
        plan = preflight_check(cases, max_tokens=self.max_tokens, max_cost_rmb=self.max_cost,
                               pricing=self.pricing)
        canaries = CanaryGuard.plan(cases, plan, self.pricing)
        order = canaries + [c for c in cases if c not in canaries]
        selected = canaries if canary_only else order
        identity = digest([self.run_key, asdict(self.pricing), order])
        with single_writer(self.path):
            journal = Journal(self.path, identity, order, resume)
            if len(journal.rows) > len(selected):
                raise ValueError("检查点已进入全量阶段，不能回到金丝雀模式")
            reason = self._run(journal, selected, len(canaries), execute)
            return RunResult(journal.rows, reason, plan, selected)

    def _run(self, journal, selected, n_canaries, execute):
        cost = money(0)
        tokens = degraded = 0
        for index, case in enumerate(selected):
            # 已完成记录也要重新累计并执行所有熔断判定，不能通过 --resume 跳过失败。
            if index < len(journal.rows):
                row = journal.rows[index]
            else:
                reserve = estimate(case, self.pricing)
                if tokens + reserve.tokens > self.max_tokens:
                    return "max_tokens"
                if cost + reserve.cost > self.max_cost:
                    return "max_cost_rmb"
                try:
                    row = measure(case, execute, paid=True, pricing=self.pricing)
                except KeyboardInterrupt:
                    return "interrupted"
                if index < n_canaries and CanaryGuard.reason(row) == "canary:tokenSpike":
                    row["failures"].append("tokenSpike")
                    row["passed"] = False
                    row["failureCategory"] = EvalFailureCategory.L5_HARNESS_REJECT.value
                journal.append(row)
            cost += money(row["costRmb"])
            tokens += row["inputTokens"] + row["outputTokens"]
            degraded += row["degraded"]
            if index < n_canaries and (reason := CanaryGuard.reason(row)):
                return reason
            if row["usageUnknown"]:
                return "unknownUsage"
            if "gatewayContract" in row["failures"]:
                return "gatewayContract"
            if tokens > self.max_tokens:
                return "max_tokens"
            if cost > self.max_cost:
                return "max_cost_rmb"
            if degraded >= self.max_degraded:
                return "max_degraded"
        return None

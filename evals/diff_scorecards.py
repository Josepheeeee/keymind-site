"""CI 对比，passRate 使用 0–1 比例。退出码 1 表示回归，2 表示输入无效。"""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from .judge import REDLINES
from .preflight import money
from .product_recall.check_ood_leakage import _unique_keys


def _rate(value):
    if type(value) not in (int, float, Decimal):
        raise ValueError("缺少有效 passRate")
    rate = Decimal(str(value))
    if not rate.is_finite() or not 0 <= rate <= 1:
        raise ValueError("passRate 必须在 0–1 之间")
    return rate


def diff_scorecards(baseline: dict, candidate: dict) -> list[str]:
    issues = []
    for card in (baseline, candidate):
        if card.get("status", "complete") != "complete" or card.get("mode") in ("canary", "dry-run"):
            return ["不能用预估、金丝雀或未完成的分数卡判定全量通过"]
        if not card.get("dimensions"):
            raise ValueError("缺少评测维度")
    for key in ("datasetHash", "mode"):
        if baseline.get(key) != candidate.get(key):
            issues.append(f"{key} 不一致")
    metrics = candidate["redlines"]
    for key in set(baseline["redlines"]) | set(REDLINES) | set(metrics):
        if key not in metrics or money(metrics[key]) > 0:
            issues.append(f"红线 {key} 缺失或非零")

    def compare(name, before, after):
        if before.get("total") != after.get("total"):
            issues.append(f"{name} 题量不一致")
            return
        if before.get("total") == after.get("total") == 0:
            return
        delta = _rate(before["passRate"]) - _rate(after["passRate"])
        if delta > Decimal("0.015"):
            issues.append(f"{name} 下降 {delta * 100:.4f} 个百分点")

    for name, old in baseline["dimensions"].items():
        new = candidate["dimensions"].get(name)
        if not new:
            issues.append(f"缺少维度 {name}")
            continue
        compare(name, old, new)
        for split, stats in old.get("splits", {}).items():
            other = new.get("splits", {}).get(split)
            if other is None:
                issues.append(f"缺少分集 {name}/{split}")
            else:
                compare(f"{name}/{split}", stats, other)
    return sorted(issues)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args(argv)
    try:
        cards = [json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys)
                 for p in (args.baseline, args.candidate)]
        issues = diff_scorecards(*cards)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.error(str(exc))
    print(json.dumps({"passed": not issues, "issues": issues}, ensure_ascii=False))
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())

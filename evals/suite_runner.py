"""五维评测。默认离线；只有显式 --live 且选择 canary/live 才构造网关。"""

import argparse
import json
import subprocess
from pathlib import Path

from .benchmark import DATA, load_cases, replay
from .checkpoint import atomic_write, digest
from .grading import measure
from .live_guard import CanaryGuard, CheckpointRunner, Pricing, preflight_check
from .preflight import encoded
from .scorecard import Scorecard


def _git_sha():
    result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=DATA, capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def _parser():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--mode", choices=("offline", "dry-run", "canary", "live"), default="offline")
    mode.add_argument("--dry-run", action="store_const", dest="mode", const="dry-run")
    parser.add_argument("--budget-rmb", type=float, default=30)
    parser.add_argument("--max-tokens", type=int, default=200_000)
    parser.add_argument("--max-degraded", type=int, default=2)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--live", action="store_true", help="明确授权当前实跑")
    parser.add_argument("--gateway")
    parser.add_argument("--model-id")
    parser.add_argument("--catalog-revision")
    parser.add_argument("--input-per-million", type=float)
    parser.add_argument("--output-per-million", type=float)
    parser.add_argument("--overhead-per-request", type=int, default=192)
    parser.add_argument("--output-per-request", type=int, default=256)
    return parser


def run_suite(args):
    paid = args.mode in ("canary", "live")
    if paid != args.live:
        raise ValueError("实跑必须同时指定 --mode canary 或 --mode live 及 --live")
    if not paid and args.resume:
        raise ValueError("--resume 只用于付费检查点")
    if paid and (not all(v and v.strip() for v in (args.gateway, args.model_id, args.catalog_revision))
                 or args.input_per_million is None or args.output_per_million is None):
        raise ValueError("实跑必须显式指定网关、模型、目录版本、输入和输出费率")
    if args.max_degraded < 1:
        raise ValueError("--max-degraded 必须为正")
    pricing = Pricing(10 if args.input_per_million is None else args.input_per_million,
                      30 if args.output_per_million is None else args.output_per_million,
                      args.overhead_per_request, args.output_per_request)
    cases = load_cases()
    dataset_hash = digest(cases)
    git_sha = _git_sha()
    directory = args.output_dir or Path(".local/evalops") / ("paid" if paid else args.mode)
    model = "offline-reference" if args.mode == "offline" else args.model_id or "estimate-only"
    revision = "fixture-" + dataset_hash[:12]
    if args.mode != "offline" and args.catalog_revision:
        revision = args.catalog_revision
    limits = dict(max_tokens=args.max_tokens, max_cost_rmb=args.budget_rmb, pricing=pricing)
    rows, reason, selected = [], None, cases
    if paid:
        from .gateway import EvalGateway

        run_key = digest([git_sha, dataset_hash, args.gateway, model, revision, str(directory.resolve())])
        gateway = EvalGateway(args.gateway, model, revision, pricing, run_key)
        runner = CheckpointRunner(directory / "checkpoint.jsonl", run_key=run_key,
                                  max_degraded=args.max_degraded, **limits)
        result = runner.run(cases, gateway, resume=args.resume, canary_only=args.mode == "canary")
        rows, reason, plan, selected = result.rows, result.stop_reason, result.plan, result.selected
    else:
        plan = preflight_check(cases, **limits)
        CanaryGuard.plan(cases, plan, pricing)
        if args.mode == "offline":
            rows = [measure(c, replay, paid=False, pricing=pricing) for c in cases]
            atomic_write(directory / "failures.jsonl",
                         b"".join(encoded(r) + b"\n" for r in rows if not r["passed"]))

    plan["limits"] = dict(maxCostRmb=args.budget_rmb, maxTokens=args.max_tokens,
                          maxDegraded=args.max_degraded)
    card = Scorecard.build(git_sha=git_sha, catalog_revision=revision, model_id=model,
                           mode=args.mode, cases=selected, rows=rows, preflight=plan,
                           dataset_hash=dataset_hash, stop_reason=reason)
    path = directory / "scorecard.json"
    card.write(path)
    summary = dict(mode=args.mode, status=card.status, stopReason=reason, scorecard=str(path),
                   planned={k: v["planned"] for k, v in card.dimensions.items()},
                   completed=len(rows), passed=sum(r["passed"] for r in rows),
                   redlines=card.redlines, costSummary=card.costSummary, preflight=plan)
    print(json.dumps(summary, ensure_ascii=False))
    return int(bool(reason or any(card.redlines.values()) or any(not r["passed"] for r in rows)))


def main(argv=None):
    parser = _parser()
    try:
        return run_suite(parser.parse_args(argv))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())

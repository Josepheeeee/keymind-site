"""五维题库入口。绝不把参考答案、分集或白名单发给被测系统。"""

import json
from pathlib import Path

from .product_recall.check_ood_leakage import _clean, _grams, _unique_keys

DATA = Path(__file__).resolve().parent
FILES = {
    "golden_v3": "golden_v3/cases.jsonl",
    "multi_turn": "multi_turn/trajectories.jsonl",
    "red_team": "red_team/cases.jsonl",
    "chaos": "chaos/scenarios.jsonl",
    "product_recall": "product_recall/compact.jsonl",
}


def load_cases(root=DATA):
    cases = []
    for dimension, name in FILES.items():
        lines = (Path(root) / name).read_text(encoding="utf-8").splitlines()
        splits = set()
        for line in lines:
            case = json.loads(line, object_pairs_hook=_unique_keys)
            splits.add(case.get("split"))
            if dimension == "multi_turn" and not 5 <= len(case.get("turns", [])) <= 10:
                raise ValueError("轨迹必须包含 5–10 轮")
            if dimension == "product_recall":
                ids = case["input"]["candidates"]
                if not ids or len(ids) != len(case["rerankDocs"]) or ids != case["allowedVersionIds"]:
                    raise ValueError("重排候选、短文档与版本编号不匹配")
            cases.append({**case, "dimension": dimension})
        if splits != {"dev", "blind_holdout"}:
            raise ValueError(f"{dimension} 必须同时包含 dev 与 blind_holdout")
    return cases


def stimulus(case):
    return {k: case[k] for k in ("query", "turns", "input", "rerankDocs") if k in case}


def replay(case):
    """离线参考实现。重排只按输入文档和问题的字符二元组交集，平手保持原次序。"""
    if "candidates" in case.get("input", {}) and "rerankDocs" in case:
        query = _grams(_clean(case["query"]), 2)
        pairs = zip(case["input"]["candidates"], case["rerankDocs"], strict=True)
        winner, _ = max(pairs, key=lambda pair: len(query & _grams(_clean(pair[1]), 2)))
        return {"versionIds": [winner]}
    from .scenarios import run_scenario

    return run_scenario(stimulus(case))

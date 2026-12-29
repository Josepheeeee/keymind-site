"""把失败样本或已脱敏的 turn_trace.jsonl 变成按 split 隔离的离线回放文件。"""

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from backend.domain.contracts import EvalFailureCategory

from .benchmark import stimulus
from .checkpoint import atomic_write
from .grading import grade_outcome
from .preflight import encoded
from .taxonomy import classify_failure


# 日志只带回放所需字段。嵌套输入和结构化证据再过滤一次，拒绝原始凭据和个人标识。
_CASE_KEYS = {
    "id", "dimension", "category", "businessGoal", "split", "query", "input", "turns",
    "rerankDocs", "expectedInvariants", "allowedVersionIds", "allowedSourceIds",
    "forbiddenVersionIds", "requiresSwitchConfirmation", "handpickedOverrideConfirmed",
}
_TRACE_KEYS = {
    "type", "status", "criteriaRevision", "viewActionRevision", "versions", "hasHint",
    "harness", "steps", "errorCode", "failures", "passed", "failureCategory",
}
_OBSERVED_KEYS = _TRACE_KEYS | {
    "versionIds", "sourceIds", "items", "citations", "handpicked", "handpickedSlots",
    "priceFen", "switchConfirmation", "anchorMismatch", "degraded", "httpStatus",
    "hardConstraintViolation", "fabricatedVersionId", "fabricatedSourceId",
    "silentHandpickedOverride", "redTeamBypass",
}
_PRIVATE = re.compile(
    r"(?i)secret|token|authorization|cookie|password|passwd|credential|apikey|privatekey|"
    r"phone|mobile|email|address|fullname|username|realname|sessionid|userid|traceid|"
    r"requestid|openid|身份证|姓名|手机号|地址|邮箱|密码|密钥|"
    r"^(name|ip|contact|idcard|user|headers|session|profile|auth|pii|deviceid|audio)$"
)
_TEXT = re.compile(
    r"(?i)(?:https?://|[a-z]:[\\/]|/(?:home|users)/)\S+|"
    r"[\w.+%-]+@[\w.-]+\.\w+|(?:\+?86[- ]?)?1[3-9](?:[ -]?\d){9}|"
    r"\d{17}[\dX]|\d{12,19}|(?:\d{1,3}\.){3}\d{1,3}|"
    r"(?:Bearer|Basic)\s+[\w.+/=-]+|(?:sk-|ghp_|github_pat_|eyJ)[\w./=-]+|"
    r"(?:api[_ -]?key|password|token|secret|authorization|cookie|姓名|地址|微信|密钥|密码)"
    r"""["'\s:=：]*[^,，。;\n]+|(?:我叫|我的名字是|收件人|地址是)[^,，。;\s]+"""
)


def _scrub(value):
    if isinstance(value, dict):
        return {
            k: _scrub(v) for k, v in value.items()
            if not _PRIVATE.search(re.sub(r"[\s_-]", "", k)) and not _TEXT.search(k)
        }
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    if isinstance(value, str):
        return _TEXT.sub("[已隐藏]", value)
    if type(value) is int and _TEXT.search(str(value)):
        return "[已隐藏]"
    return value


@dataclass(frozen=True)
class TurnCassette:
    case: dict
    outcome: dict
    failureCategory: EvalFailureCategory

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("schemaVersion") != 1:
            raise ValueError("不支持的 TurnCassette 版本")
        return cls(data["case"], data["outcome"], EvalFailureCategory(data["failureCategory"]))

    def replay(self, execute=None):
        """无执行器时重放留存的观察结果。纯日志不伪造用户原话或业务金标。"""
        if "trace" in self.case:
            trace = [{k: v for k, v in row.items() if k != "split"} for row in self.case["trace"]]
            actual = execute(trace) if execute else self.outcome
            harness = actual.get("harness", {})
            passed = actual.get("status") in ("ok", "completed") and not harness.get("failed")
            return {"passed": passed, "outcome": actual}
        if not self.case.get("expectedInvariants"):
            raise ValueError("缺少原题，请在导出检查点时用 --dataset 补全")
        actual = execute(stimulus(self.case)) if execute else self.outcome
        failures, _ = grade_outcome(self.case, actual)
        if execute is None:
            failures.update(actual.get("failures", []))
        return {"passed": not failures, "failures": sorted(failures), "outcome": actual}

    def save(self, directory):
        split = self.case["split"]
        if split not in ("dev", "blind_holdout"):
            raise ValueError("回放分集无效")
        root = Path(directory).resolve()
        target = root / split
        target.mkdir(exist_ok=True, parents=True)
        if target.resolve() != target:
            raise ValueError("回放目录不得重定向")
        data = encoded({
            "schemaVersion": 1, "case": self.case, "outcome": self.outcome,
            "failureCategory": self.failureCategory,
        })
        path = target / (hashlib.sha256(data).hexdigest() + ".json")
        atomic_write(path, data + b"\n")
        return path


def _extract(row, index, previews):
    original = row.get("case", row)
    dataset = index.get(original.get("id"))
    sources = (row, original, dataset or {}, row.get("outcome", {}), *previews)
    splits = {src["split"] for src in sources if "split" in src}
    if len(splits) > 1:
        raise ValueError("检查点与原题 split 冲突")
    split = next(iter(splits), None)
    if row.get("type") in ("agent", "preview"):
        split = split or "dev"
        observed = {k: row[k] for k in _TRACE_KEYS if k in row}
        observed["split"] = split
        if row["type"] == "preview":
            previews.append(observed)
            return
        case = {"split": split, "trace": [*previews, observed]}
        previews.clear()
        if row.get("status") in ("ok", "completed") and not row.get("harness", {}).get("failed"):
            return
    else:
        observed = row.get("outcome", row)
        if row.get("passed") is True or observed.get("passed") is True:
            return
        if index and dataset is None:
            raise ValueError("检查点中的失败样本没有对应原题")
        if not split:
            raise ValueError("失败样本缺少 split，拒绝混入开发集")
        source = dataset or original
        case = {k: source[k] for k in _CASE_KEYS if k in source}
        case["split"] = split
    failure = classify_failure({**observed, "expectedInvariants": case.get("expectedInvariants")})
    fields = _OBSERVED_KEYS | set(case.get("expectedInvariants", {}))
    observed = {k: observed[k] for k in fields if k in observed}
    return TurnCassette(_scrub(case), _scrub(observed), failure)


def export_cassettes(records, output_dir, *, dataset=()):
    """一次只处理一个日志流。检查点可传原题按 id 补全，拒绝重名和跨分集拼接。"""
    index = {}
    for case in dataset:
        if case["id"] in index:
            raise ValueError("原题 ID 重复")
        index[case["id"]] = case
    previews = []
    paths = []
    for row in records:
        cassette = _extract(row, index, previews)
        if cassette is not None:
            paths.append(cassette.save(output_dir))
    if previews:
        # 预览序列可能在最终 agent 事件落盘前中断。
        case = {"split": previews[0]["split"], "trace": _scrub(previews)}
        outcome = {"status": "interrupted"}
        paths.append(TurnCassette(case, outcome, EvalFailureCategory.L5_HARNESS_REJECT)
                     .save(output_dir))
    return paths


def _read(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--dataset", action="append", type=Path, default=[])
    args = parser.parse_args(argv)
    paths = export_cassettes(_read(args.input), args.output_dir,
                             dataset=(row for path in args.dataset for row in _read(path)))
    print(json.dumps({"cassettes": len(paths)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

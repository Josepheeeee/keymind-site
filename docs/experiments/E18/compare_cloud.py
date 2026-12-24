"""本机按题配对检查四份既有结果，不发出云端请求。"""

import argparse
import hashlib
import json
import math
import re
from pathlib import Path

from evaluate import CASES, DATA, normalize, score
from crosscheck import metrics, preview

MODELS = {
    "qwen-audio-3.1-asr-flash-streaming": "Qwen Audio 3.1",
    "fun-asr-realtime": "Fun-ASR",
    "paraformer-realtime-v2": "Paraformer v2",
    "qwen3-asr-flash-realtime": "Qwen3 ASR",
}


def percentile(values, q):
    return sorted(values)[math.ceil(q * len(values)) - 1] if values else "—"


def paired(runs):
    by_model = {}
    fingerprints = {}
    for run in runs:
        rows = []
        for code, case in CASES.items():
            row = json.loads((run / f"{code}.json").read_text(encoding="utf8"))
            file = DATA / "recordings" / Path(row["file"]).name
            digest = hashlib.sha256(file.read_bytes()).hexdigest()
            if (
                row["id"] != code
                or not file.name.startswith(code + "-")
                or digest != row["sha256"]
                or fingerprints.setdefault(code, digest) != digest
            ):
                raise ValueError(f"{code} 文件指纹或题号不一致")
            if "error" in row:
                raise ValueError(f"{row['model']} 的 {code} 未正常定稿，请单列失败")
            if row["text"] != "".join(e["text"] for e in row["events"] if e["final"]):
                raise ValueError(f"{code} 定稿拼接不一致")
            if any(row[k] != v for k, v in score(case, row["text"]).items()):
                raise ValueError(f"{code} 题面或评分规则已改变")
            rows.append(row)
        model = rows[0]["model"]
        if (
            model in by_model
            or model not in MODELS
            or any(r["model"] != model for r in rows)
        ):
            raise ValueError("模型重复或不一致")
        by_model[model] = rows
    if by_model.keys() != MODELS.keys():
        raise ValueError("需要四个模型各一份结果")
    return by_model


def table(lines, headers, rows):
    def fmt(xs):
        return (
            "|"
            + "|".join(str(x).replace("|", "／").replace("\n", " ") for x in xs)
            + "|"
        )

    lines.extend([fmt(headers), fmt(["---"] * len(headers)), *map(fmt, rows), ""])


def summarize(by_model):
    lines = [
        "# E18 · 四款实时语音模型逐题对照",
        "",
        "所有模型使用相同的 20 条录音。关键词和编辑数按原题计算，保留口语增词、同音错误和提示词回显。时间单位为毫秒。",
        "",
    ]
    summary, groups = [], []
    for model, label in MODELS.items():
        rows = by_model[model]
        hits, all_keys, exact, edits = metrics(rows)
        chars = sum(r["chars"] for r in rows)
        first = [r["first_ms"] for r in rows]
        tail = [
            r["tail_ms"] for r in rows if r["tail_ms"] is not None and r["tail_ms"] >= 0
        ]
        repeats = sum("机械键盘选购术语" in normalize(r["text"]) for r in rows)
        summary.append(
            [
                label,
                hits,
                all_keys,
                exact,
                f"{edits}/{chars} ({edits / chars:.2%})",
                repeats,
                percentile(first, 0.5),
                percentile(first, 0.95),
                len(tail),
                percentile(tail, 0.5),
                percentile(tail, 0.95),
            ]
        )
        groups.append(
            [label]
            + [metrics([r for r in rows if r["id"].startswith(g)])[0] for g in "ABCD"]
        )
    table(
        lines,
        [
            "模型",
            "关键词 /63",
            "全中 /20",
            "一致 /20",
            "编辑数与 CER",
            "术语提示回显",
            "首字 P50",
            "首字 P95",
            "末声有效数",
            "定稿 P50",
            "定稿 P95",
        ],
        summary,
    )
    lines += [
        "首字从音频起点计，包含前导静音，可能是错字。定稿从最后一个过能量阈值的音频块末尾估算，负值单列在原始报告，汇总排除。两者都不含建连、查询与页面绘制。",
        "",
    ]
    table(lines, ["模型", "基础 /12", "改口 /22", "术语 /19", "停顿与口令 /10"], groups)
    lines += ["## 转写对照", ""]
    table(
        lines,
        ["题号", "题面", *MODELS.values()],
        [
            [code, case["text"], *[by_model[m][i]["text"] for m in MODELS]]
            for i, (code, case) in enumerate(CASES.items())
        ],
    )
    lines += [
        "## 直接输入筛选预览",
        "",
        "仅比较全文定稿与题面，未执行页面操作。金额为分，C03 使用轴体，D05 预置 500 元和要求数字区，其余无初始条件。",
        "",
    ]

    def show(code, text):
        return json.dumps(preview(code, text), ensure_ascii=False)

    table(
        lines,
        ["题号", "题面预览", *MODELS.values()],
        [
            [
                code,
                show(code, case["text"]),
                *[
                    show(
                        code,
                        "，".join(
                            e["text"] for e in by_model[m][i]["events"] if e["final"]
                        ),
                    )
                    for m in MODELS
                ],
            ]
            for i, (code, case) in enumerate(CASES.items())
        ],
    )
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stamp", help="本机四款模型共享的运行时间戳")
    stamp = parser.parse_args().stamp
    if not re.fullmatch(r"\d{8}-\d{6}-\d{6}", stamp):
        parser.error("运行时间戳格式错误")
    base = DATA / "runs"
    runs = [base / f"{stamp}-{m}" for m in MODELS]
    report = summarize(paired(runs))
    out = base / f"{stamp}-comparison.md"
    out.write_text(report, encoding="utf8")
    print(out)

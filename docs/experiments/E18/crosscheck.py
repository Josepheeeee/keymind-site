"""按指定 E18 运行的文件指纹，离线复核同一批语音。"""

import argparse
import hashlib
import json
from pathlib import Path

from evaluate import CASES, DATA, samples, score
from backend.domain.catalog import SearchCriteria
from backend.infrastructure.speech_preview import preview_transcript
from dataclasses import asdict


def preview(code, text):
    base = (
        SearchCriteria(maxFen=50000, numpad=True) if code == "D05" else SearchCriteria()
    )
    result, hint = preview_transcript(
        text, base, "switch" if code == "C03" else "keyboard"
    )
    empty = asdict(SearchCriteria())
    return {k: v for k, v in asdict(result).items() if empty[k] != v} | (
        {"hint": hint} if hint else {}
    )


def metrics(rows):
    hits = sum(len(CASES[r["id"]]["keys"].split()) - len(r["missed"]) for r in rows)
    return [
        hits,
        sum(not r["missed"] for r in rows),
        sum(not r["edits"] for r in rows),
        sum(r["edits"] for r in rows),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    run = parser.parse_args().run.resolve()
    if run.parent != (DATA / "runs").resolve():
        parser.error("请选择 E18 的本机运行目录")
    import numpy as np
    import sherpa_onnx

    model = DATA / "check-model"
    recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(model / "model.int8.onnx"),
        tokens=str(model / "tokens.txt"),
        num_threads=2,
        language="zh",
        use_itn=False,
    )
    original, checks = [], []
    for code, case in CASES.items():
        row = json.loads((run / f"{code}.json").read_text(encoding="utf8"))
        file = DATA / "recordings" / Path(row["file"]).name
        if (
            row["id"] != code
            or not file.name.startswith(code + "-")
            or hashlib.sha256(file.read_bytes()).hexdigest() != row["sha256"]
        ):
            raise ValueError(f"{code} 录音与运行记录不一致")
        stream = recognizer.create_stream()
        stream.accept_waveform(
            16000, np.frombuffer(samples(file), dtype="<i2").astype("float32") / 32768
        )
        recognizer.decode_stream(stream)
        text = stream.result.text
        original.append(row)
        checks.append(
            dict(
                id=code,
                sha256=row["sha256"],
                **score(case, text),
                referencePreview=preview(code, case["text"]),
                streamPreview=preview(
                    code, "，".join(e["text"] for e in row["events"] if e["final"])
                ),
                offlinePreview=preview(code, text),
            )
        )

    lines = [
        "# E18 · 同一录音的流式与整句核对",
        "",
        "两路均与题面对照。整句离线转写只辅助复核，不测实时延迟。",
        "",
        "|模型|命中关键词|关键词全中句数|逐字一致句数|编辑数|",
        "|---|---|---|---|---|",
    ]
    for group, label in [(original, original[0]["model"]), (checks, "SenseVoice int8")]:
        lines.append("|" + label + "|" + "|".join(map(str, metrics(group))) + "|")
    lines.extend(["", "|题号|题面|流式定稿|离线整句|", "|---|---|---|---|"])
    for row, other in zip(original, checks, strict=True):
        lines.append(
            "|"
            + "|".join(
                x.replace("|", "／").replace("\n", " ")
                for x in [
                    row["id"],
                    CASES[row["id"]]["text"],
                    row["text"],
                    other["text"],
                ]
            )
            + "|"
        )
    lines.extend(
        [
            "",
            "## 绕过识别的预览对照",
            "",
            "直接调用 preview_transcript。C03 使用轴体，其余用键盘。D05 预置 500 元和独立数字区。仅列非默认字段，金额单位为分。没有执行提交。",
            "",
            "|题号|题面|流式定稿|离线整句|",
            "|---|---|---|---|",
        ]
    )
    for row in checks:
        lines.append(
            "|"
            + row["id"]
            + "|"
            + "|".join(
                "`" + json.dumps(row[field], ensure_ascii=False) + "`"
                for field in ["referencePreview", "streamPreview", "offlinePreview"]
            )
            + "|"
        )
    out = run / "crosscheck"
    out.mkdir(exist_ok=True, mode=0o700)
    (out / "check.json").write_text(
        json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf8"
    )
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print(out / "report.md")


if __name__ == "__main__":
    main()

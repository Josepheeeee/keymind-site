"""E18 · 只回放已确认保存的录音，默认本机 Zipformer。"""

import argparse
import csv
import hashlib
import json
import math
import os
import queue
import re
import struct
import sys
import threading
import time
import unicodedata
import wave
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DATA = ROOT / ".local/experiments/E18"
sys.path.insert(0, str(ROOT))
from backend.infrastructure.speech import BLOCK, Local
from demo.start_local import MODEL, cache_base, valid_cache

with (HERE / "corpus.tsv").open(encoding="utf8") as source:
    CASES = {row["id"]: row for row in csv.DictReader(source, delimiter="\t")}


def local_model():
    folder = Path(os.environ.get("KEYMIND_ASR") or cache_base() / MODEL)
    if not valid_cache(folder):
        raise ValueError("请先准备并校验 Zipformer 14M 模型。")
    return Local(folder)


def normalize(text):
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[^a-z0-9\u3400-\u9fff]", "", text)
    for word, digits in [
        ("四百五十", "450"),
        ("四百五", "450"),
        ("两百三十", "230"),
        ("二百三十", "230"),
        ("七十五", "75"),
        ("七五", "75"),
        ("八十七", "87"),
        ("三十五", "35"),
        ("三百", "300"),
        ("四百", "400"),
        ("五百", "500"),
        ("六百", "600"),
    ]:
        text = text.replace(word, digits)
    return text


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row = row, [i]
        for j, y in enumerate(b, 1):
            row.append(min(prev[j] + 1, row[-1] + 1, prev[j - 1] + (x != y)))
    return row[-1]


def score(case, text):
    ref, got = normalize(case["text"]), normalize(text)
    missed, start = [], 0
    for key in case["keys"].split():
        token = re.sub(
            r"\d+", lambda m: r"(?<!\d)" + m.group() + r"(?!\d)", normalize(key)
        )
        match = re.compile(token).search(got, start)
        if match:
            start = match.end()
        else:
            missed.append(key)
    return dict(text=text, missed=missed, edits=distance(ref, got), chars=len(ref))


def samples(path):
    with wave.open(str(path), "rb") as wav:
        if (
            wav.getparams()[:3] != (1, 2, 16000)
            or not 1 <= wav.getnframes() <= 30 * 16000
        ):
            raise ValueError("需要 30 秒内的 16 kHz 单声道 PCM16 WAV")
        pcm = wav.readframes(wav.getnframes())
        if len(pcm) != wav.getnframes() * 2:
            raise ValueError("录音不完整")
        return pcm


def last_voice(pcm):
    # 与本地 Utterance 同一能量阈值，末声只作粗估。
    last = None
    for i in range(0, len(pcm), BLOCK):
        block = pcm[i : i + BLOCK]
        if sum(n * n for (n,) in struct.iter_unpack("<h", block)) >= 160**2 * (
            len(block) // 2
        ):
            last = round((i + len(block)) / 32)
    return last


def recognize(provider, pcm, realtime=True):
    stream = provider.open()
    events, result = [], queue.Queue()
    started = time.monotonic()
    try:
        stream.start()
        begin = time.monotonic()

        def consume():
            try:
                for text, final in stream.events():
                    events.append(
                        dict(
                            ms=round((time.monotonic() - begin) * 1000),
                            text=text,
                            final=final,
                        )
                    )
                result.put(True)
            except Exception:
                result.put(False)

        threading.Thread(target=consume, daemon=True).start()
        for offset in range(0, len(pcm), BLOCK):
            chunk = pcm[offset : offset + BLOCK]
            if realtime:
                time.sleep(
                    max(0, begin + (offset + len(chunk)) / 32000 - time.monotonic())
                )
            stream.send(chunk)
        stream.finish()
        if not result.get(timeout=15):
            raise RuntimeError("识别中断")
        finals = [e for e in events if e["final"]]
        if not finals or not events[-1]["final"] or not any(e["text"] for e in finals):
            raise RuntimeError("没有完整定稿")
        end = last_voice(pcm)
        return dict(
            tail_ms=finals[-1]["ms"] - end if end and realtime else None,
            text="".join(e["text"] for e in finals),
            events=events,
            connect_ms=round((begin - started) * 1000),
            first_ms=next(e["ms"] for e in events if e["text"]),
            final_ms=finals[-1]["ms"],
            audio_ms=round(len(pcm) / 32),
        )
    finally:
        stream.close()


def latest(folder):
    return {
        code: files[-1]
        for code in CASES
        if (files := sorted(folder.glob(code + "-*.wav")))
    }


def report(model, rows):
    ok = [r for r in rows if "edits" in r]
    n = len(rows)
    lines = [
        f"# E18 · {model}",
        "",
        f"提交 {n}/{len(CASES)}，完整定稿 {len(ok)}/{n}，"
        f"关键词全中 {sum(not r['missed'] for r in ok)}/{n}，"
        f"逐字一致 {sum(not r['edits'] for r in ok)}/{n}。",
    ]
    if ok:
        errors, total = sum(r["edits"] for r in ok), sum(r["chars"] for r in ok)
        times = sorted(r["first_ms"] for r in ok)
        lines.append(
            f"完整定稿 CER {errors}/{total}（{errors / total:.2%}）。"
            f"音频起点至首个非空转写 P50 / P95 为 {times[math.ceil(0.5 * len(ok)) - 1]} / "
            f"{times[math.ceil(0.95 * len(ok)) - 1]} ms。含前导静音，不计建连。"
        )
        tails = sorted(r["tail_ms"] for r in ok if r.get("tail_ms") is not None)
        if tails:
            lines.append(
                f"估算末声至末次定稿 P50 / P95 为 {tails[math.ceil(0.5 * len(tails)) - 1]} / "
                f"{tails[math.ceil(0.95 * len(tails)) - 1]} ms（{len(tails)}/{n}）。噪声、停录时机和断句均会影响估算。"
            )
    lines.extend(
        [
            "",
            "以下均为毫秒。首字和末次定稿从音频起点计，不能代表用户说完到候选上屏的等待时间。",
            "",
            "|编号|参考|识别|漏词或乱序|编辑数|建连|音长|首字|末次定稿|估算末声后定稿|",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for r in rows:
        got = r.get("text", "失败").replace("|", "／").replace("\n", " ")
        cells = [
            r["id"],
            CASES[r["id"]]["text"],
            got,
            r.get("error") or "、".join(r["missed"]) or "—",
        ]
        cells.extend(
            str(r[k]) if r.get(k) is not None else "—"
            for k in [
                "edits",
                "connect_ms",
                "audio_ms",
                "first_ms",
                "final_ms",
                "tail_ms",
            ]
        )
        lines.append("|" + "|".join(cells) + "|")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cloud", metavar="MODEL", help="明确授权向百炼发送所选录音，可能计费"
    )
    parser.add_argument("ids", nargs="*", help="如 A01 B01，默认每题最新一次")
    args = parser.parse_args()
    files = latest(DATA / "recordings")
    ids = list(dict.fromkeys(args.ids or files))
    if not ids or any(code not in files for code in ids):
        parser.error("没有找到所需的已保存录音")
    if args.cloud:
        from backend.infrastructure.dashscope_asr import DashScope, MODELS

        if args.cloud not in MODELS or not os.getenv("DASHSCOPE_API_KEY"):
            parser.error("请核对模型名并在进程中配置 DASHSCOPE_API_KEY")
        provider = DashScope(args.cloud, os.environ["DASHSCOPE_API_KEY"])
    else:
        provider = local_model()
    folder = (
        DATA
        / "runs"
        / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + "-" + provider.model)
    )
    folder.mkdir(mode=0o700, parents=True)
    rows = []
    for code in ids:
        path = files[code]
        row = dict(
            id=code,
            file=path.name,
            model=provider.model,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        try:
            data = recognize(provider, samples(path))
            row.update(data)
            row.update(score(CASES[code], data["text"]))
        except Exception as exc:
            row["error"] = type(exc).__name__
        rows.append(row)
        (folder / (code + ".json")).write_text(
            json.dumps(row, ensure_ascii=False, indent=2), encoding="utf8"
        )
        (folder / "report.md").write_text(report(provider.model, rows), encoding="utf8")
        print(code, row.get("error", "完成"), flush=True)
        if args.cloud and "error" in row:
            print("本次云端回放已停止，未重试。")
            break
    print(folder / "report.md")
    return int(any("error" in r for r in rows))


if __name__ == "__main__":
    sys.exit(main())

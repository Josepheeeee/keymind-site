"""只核对 synth.ps1 的四条输入。标点不计，数字写法、同音词和缺字按原样保留。"""
import json
import re
import sys
from pathlib import Path


def normalize(text):
    return re.sub(r"[\s，。！？,.!?]", "", text)


def score(name, data):
    items = data["results"]
    expected = {"Huihui0", "Huihui1", "Kangkang0", "Kangkang1"}
    if {r["sample"] for r in items} != expected or len(items) != len(expected):
        raise ValueError("需要 synth.ps1 生成的两个音色和两种句尾，共四条输入")
    counts = [0] * 4
    positions = [[] for _ in counts]
    print(f"{name}  共 {sum(r['duration_s'] for r in items):.3f} 秒音频")
    for item in items:
        ending = "取消无线要求" if item["sample"].endswith("0") else "无线不是必须"
        keys = ["五百元以内", "必须无线", "四百五十元以内", ending]
        final = normalize(item["final"])
        for i, key in enumerate(keys):
            matched = final.endswith(key) if i == 3 else key in final
            counts[i] += int(matched)
            first = next((e["audio_s"] for e in item["events"] if key in normalize(e["text"])), None)
            if first is not None:
                positions[i].append(first)
        print(item["sample"], final)
    for title, count, loc in zip(["原上限", "要求无线", "修改上限", "解除无线"], counts, positions):
        span = f"{min(loc):.2f}–{max(loc):.2f} 秒" if loc else "未出现"
        print(f"{title}  终稿逐字命中 {count}/4  首次出现的输入音频位置 {span}")


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("ort-results.json")
    for name, data in json.loads(path.read_text(encoding="utf8")).items():
        score(name, data)

"""仅在 intake/v09_draft 下制作待核副本，无发布操作。"""
import argparse
import json
from pathlib import Path
import shutil

from .core import save, digest

CATEGORIES = {"键盘":"keyboard", "键帽":"keycap", "轴体":"switch"}


def candidates(rows):
    found = {}
    for key, row in rows.items():
        if not row["clips"]:
            continue
        for ref, group in zip(row["refs"], row["evidence"]):
            vid, config = ref.get("versionId"), ref.get("configuration")
            if (not vid or not config or ref.get("品类") not in CATEGORIES
                    or vid != group["versionId"] or ref["原表ID"] != group["原表ID"]):
                continue
            params = [p for p in group["params"] if p["versionId"] == vid]
            sources = {p["来源ID"] for p in params}
            photo = next((p for p in group["photos"] if p.get("file") and p["来源ID"] in sources), None)
            clip = next((c for c in row["clips"] if not c.get("binding") or all(
                c["binding"].get(k) == ref.get(k) for k in ("原表ID","versionId","configuration"))), None)
            if not photo or not clip:
                continue
            found.setdefault(vid, (key, ref, params, photo, clip))
    return found


def copy_asset(base, path, out):
    path = (base/path).resolve()
    if not path.is_relative_to(base.resolve()) or not path.stat().st_size:
        raise ValueError("草案素材无效")
    name = digest(path)+path.suffix
    shutil.copyfile(path, out/name)
    return name


def export(base, count=3):
    if not 3 <= count <= 5:
        raise ValueError("只允许 3–5 个版本")
    rows = json.loads((base/"直链/复核索引.json").read_text("utf8"))
    choices = candidates(rows)
    if len(choices) < count:
        raise ValueError(f"仅有 {len(choices)} 个具备逐版参数、声音和同来源参考图的候选")
    out = base/"v09_draft"
    out.mkdir(exist_ok=True)
    data = []
    for vid, (key, ref, params, photo, clip) in list(choices.items())[:count]:
        identity = dict(versionId=vid, configuration=ref["configuration"])
        pending = dict(identity, verified=False)
        cat = CATEGORIES[ref["品类"]]
        evidence = {
            "photo": dict(pending, file=copy_asset(base, photo["file"], out), kind="同来源参考图，待核同版实拍"),
            "recording": dict(pending, file=copy_asset(base, Path("试听")/clip["file"], out),
                              playbackPassed=None, source=key, start=clip["start"], end=clip["end"]),
            "level": dict(pending, dba=None),
        }
        if cat == "switch":
            evidence["curve"] = pending
        data.append(dict(identity, category=cat, name=ref["型号"], 原表ID=ref["原表ID"],
                         parameters=params, offers=[], simulated=None, authorization=None, evidence=evidence))
        if cat == "switch" and ref.get("记录类型") == "厂商规格款":
            data[-1]["switchName"] = ref["品牌"]+" "+ref["configuration"]
    save(out/"frozen.json", [r["versionId"] for r in data])
    save(out/"evidence.json", data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", choices=range(3,6), default=3, type=int)
    exported = export(Path(__file__).resolve().parents[2]/".local/intake", parser.parse_args().count)
    print([r["versionId"] for r in exported])

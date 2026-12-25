import json
import re
from pathlib import Path


def load(local=None):
    data = json.loads(Path(__file__).with_suffix(".json").read_text("utf8"))
    if local and local.exists():
        overrides = json.loads(local.read_text("utf-8-sig"))
        for key, value in overrides.items():
            if key == "videos":
                for vid, settings in value.items():
                    data[key].setdefault(vid, {}).update(settings)
            elif key in data:
                data[key] = value
            else:
                raise ValueError("未知规则字段 "+key)
    if not isinstance(data["hosts"], list) or any(
            not re.fullmatch(r"[a-z0-9.-]+", h) for h in data["hosts"]):
        raise ValueError("来源须为完整小写主机名")
    for rule in data["videos"].values():
        validate(rule)
    return data


def validate(rule):
    last = 0
    for item in rule.get("segments", []):
        a, b = item["start"], item["end"]
        if type(a) is not int or type(b) is not int or not last <= a < b:
            raise ValueError("配置区间须按毫秒升序且不能重叠")
        if not item.get("原表ID") or not (item.get("versionId") or item.get("configuration")):
            raise ValueError("分段须填写原表ID 和版本或装机配置")
        last = b
    for a, b in rule.get("blocked", []):
        if type(a) is not int or type(b) is not int or not 0 <= a < b:
            raise ValueError("无效禁区")


def terms(words):
    patterns = []
    for word in sorted(set(words), key=len, reverse=True):
        if not word:
            raise ValueError("词表不能含空词")
        token = re.escape(word)
        if word[0].isascii():
            token = r"(?<![a-zA-Z0-9])"+token
        if word[-1].isascii():
            token += r"(?![a-zA-Z0-9])"
        patterns.append(token)
    return re.compile("|".join(patterns) or r"(?!)", re.I)


def inventory(rows):
    for key, row in rows.items():
        for clip in row["clips"]:
            binding = clip.get("binding")
            sources = [binding] if binding else row["refs"]
            for ref in sources:
                yield dict(
                    分类=[ref.get(k) or "待核" for k in ("品类", "品牌", "型号")]
                         + [ref.get("configuration") or ref.get("versionId") or "待核"],
                    归属="区间绑定" if binding else "来源候选",
                    引用=ref, 方式=ref.get("方式") or "待核", 键位=ref.get("键位") or "待核",
                    授权状态=ref.get("授权状态") or "待核", 来源=key,
                    start=clip["start"], end=clip["end"], file=clip["file"],
                    context=clip["context"])

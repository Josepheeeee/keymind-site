"""仅从结构化底稿导出通过门禁的条款。"""

import argparse
import json
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from backend.infrastructure.store import LOCAL, ROOT, release_root, revoked_sources
from backend.release import check_cards, filled, identifier


def validate(cards):
    errors = check_cards(cards, revoked_sources(release_root()))
    if not errors:
        for c in cards:
            if (not filled(c.get("body")) or not filled(c.get("source"))
                    or c.get("simulated") is not False):
                errors.append(f"{c['passageId']} 缺正文、出处或明确的非模拟声明")
    if errors:
        raise ValueError("\n".join(errors))
    return cards


def official_link(value):
    if not isinstance(value, str) or any(c.isspace() for c in value):
        return False
    url = urlsplit(value)
    return (url.scheme == "https" and url.username is None and url.hostname
            and "." in url.hostname and all(
                part and not part.startswith("-") and not part.endswith("-")
                and part.replace("-", "").isalnum() for part in url.hostname.split(".")
            ) and url.port in (None, 443))


def load_sources(directory):
    rows = json.loads((directory / "sources.json").read_text("utf8"))
    if not isinstance(rows, list):
        raise ValueError("来源台账必须是数组")
    sources = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("来源必须是对象")
        key = row.get("sourceId")
        if not identifier(key) or key in sources:
            raise ValueError(f"来源编号缺失或重复 {key}")
        kind = row.get("sourceType")
        if kind not in ("internal_rule", "official_doc", "authoritative_wiki", "community_glossary"):
            raise ValueError(f"{key} 来源类型无效")
        status = row.get("verificationStatus")
        if status not in ("verified", "blocked_or_403", "pending"):
            raise ValueError(f"{key} 核验状态无效")
        if not all(filled(row.get(k)) for k in ("publisher", "notes")):
            raise ValueError(f"{key} 缺发布者或适用说明")
        excerpt = row.get("evidenceExcerpt")
        if not isinstance(excerpt, str) or (status == "verified" and not filled(excerpt)):
            raise ValueError(f"{key} 缺核验依据")
        stamp = row.get("verifiedAt")
        if not isinstance(stamp, str) or status == "verified" and not stamp:
            raise ValueError(f"{key} 缺核验日期")
        if stamp:
            checked = date.fromisoformat(stamp)
            if checked.isoformat() != stamp or checked > date.today():
                raise ValueError(f"{key} 核验日期无效")
        if kind == "internal_rule":
            location = row.get("repoPath")
            if "url" in row or not filled(location):
                raise ValueError(f"{key} 缺仓库文档")
            file, _, section = location.partition("#")
            path = (ROOT / file).resolve()
            if (Path(file).is_absolute() or not path.is_relative_to(ROOT)
                    or not path.is_file() or not section.strip()):
                raise ValueError(f"{key} 仓库路径或章节无效")
        elif "repoPath" in row or not official_link(row.get("url")):
            raise ValueError(f"{key} 缺合法 HTTPS 公开链接")
        sources[key] = row
    return sources


def build(directory=ROOT / "knowledge"):
    cards = []
    sources = load_sources(directory)
    used = set()
    seen = set()
    revoked = revoked_sources(release_root())
    for group in ("rule", "official", "community"):
        rows = json.loads((directory / f"{group}.json").read_text("utf8"))
        if not isinstance(rows, list):
            raise ValueError(f"{group} 必须是数组")
        for c in rows:
            if not isinstance(c, dict) or c.get("status") not in ("published", "draft"):
                raise ValueError(f"{group} 条款或状态无效")
            main, pid = c.get("sourceId"), c.get("passageId")
            extra = c.get("supportingSourceIds", [])
            if not isinstance(extra, list) or not all(map(identifier, [main, pid, *extra])):
                raise ValueError(f"{group} 来源或段落编号无效")
            keys = [main, *extra]
            if (main, pid) in seen or len(set(keys)) != len(keys):
                raise ValueError(f"{pid} 段落或来源重复")
            seen.add((main, pid))
            for key in keys:
                if key not in sources:
                    raise ValueError(f"{pid} 未登记来源 {key}")
                if c["status"] == "published" and (
                    sources[key]["verificationStatus"] != "verified" or key in revoked
                ):
                    raise ValueError(f"{pid} 来源未核验或已撤销 {key}")
            used.update(keys)
            src = sources[main]
            if c.get("source") != (src.get("url") or src.get("repoPath")):
                raise ValueError(f"{pid} 词卡出处与台账不一致")
            if group == "official" and src["sourceType"] not in ("official_doc", "authoritative_wiki"):
                raise ValueError(f"{pid} 需要官方或权威来源")
            if group == "community" and not all(
                term in str(c.get("summary", "")) for term in ("主观", "实测 dBA", "商品事实")
            ):
                raise ValueError(f"{pid} 缺少主观评价边界")
            if c["status"] == "published":
                cards.append(c)
    if sources.keys() - used:
        raise ValueError(f"台账有未引用来源 {sorted(sources.keys() - used)}")
    return validate(cards)


def export(path):
    cards = build()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cards, ensure_ascii=False, indent=2), "utf8")
    return len(cards)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=LOCAL / "knowledge.json")
    path = parser.parse_args().output
    print(path, export(path))

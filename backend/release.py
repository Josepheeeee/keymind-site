"""离线核验、构建与本机快照指针维护。不执行部署。"""

import argparse
import json
import math
import os
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path, PureWindowsPath

from backend.domain.catalog import OfficialOffer, Version
from backend.infrastructure import store

CATEGORIES = {"keyboard": "键盘", "keycap": "键帽", "switch": "轴体"}
SPEC = {
    "keyboard": ("layout", "wireless", "numpad", "switchName", "quiet"),
    "keycap": ("material", "coverage"),
    "switch": ("packSize", "switchName", "quiet"),
}
BOOL = {"quiet", "wireless", "numpad", "siteAbsent"}
IMAGE = {".jpg", ".jpeg", ".png", ".webp"}
AUDIO = {".wav", ".mp3", ".ogg", ".m4a", ".flac"}


def filled(value):
    return isinstance(value, str) and value.strip() not in (
        "",
        "未知",
        "待补录",
        "待核价",
    )


def identifier(value):
    return (
        filled(value)
        and value == value.strip()
        and all(ch.isprintable() for ch in value)
    )


def strings(value):
    return isinstance(value, list) and bool(value) and all(map(filled, value))


def local_file(root, name, kind):
    if (
        not filled(name)
        or PureWindowsPath(name).anchor
        or ":" in name
        or ".." in PureWindowsPath(name).parts
    ):
        raise ValueError
    path = (root / name).resolve(strict=True)
    if (
        not path.is_relative_to(root)
        or not path.is_file()
        or not path.stat().st_size
        or path.suffix.lower() not in (AUDIO if kind == "recording" else IMAGE)
    ):
        raise ValueError
    return path


def check(frozen, rows, root):
    errors = []
    root = root.resolve()
    if not strings(frozen) or not all(map(identifier, frozen)):
        errors.append("首发清单为空或编号无效")
        frozen = []
    if not isinstance(rows, list):
        return errors + ["商品必须是数组"]
    expected = Counter(frozen)
    actual = Counter()
    categories = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or not identifier(row.get("versionId")):
            errors.append(f"商品第 {index + 1} 项缺少 versionId")
            continue
        key = row["versionId"]
        actual[key] += 1

        def fail(reason, key=key):
            errors.append(f"{key} {reason}")

        cat = row.get("category")
        if not isinstance(cat, str) or cat not in SPEC:
            fail("品类无效")
            continue
        categories.add(cat)
        if row.get("simulated") is not False:
            fail("虚构样本或未确认真实性")
        for k in ["name", "configuration", *SPEC[cat]]:
            value = row.get(k)
            if k in BOOL or k == "packSize":
                if k in BOOL and type(value) is not bool:
                    fail("缺少或无效 " + k)
                continue
            if not filled(value):
                fail("缺少 " + k)
        size = row.get("packSize", 1 if cat != "switch" else None)
        if type(size) is not int or size < 1:
            fail("packSize 必须为正整数")
        for field in ("color", "colorFamily"):
            if field in row and not filled(row[field]):
                fail(field + " 无效")
        if type(row.get("siteAbsent", False)) is not bool:
            fail("siteAbsent 无效")
        try:
            if not isinstance(row["offers"], list) or not all(
                isinstance(o, dict)
                and o.get("verified") is True
                and o.get("available") is True
                for o in row["offers"]
            ):
                raise ValueError
            offers = tuple(OfficialOffer(**v) for v in row["offers"])
            for offer in offers:
                if (
                    offer.source not in ("website", "flagship")
                    or not offer.valid()
                    or date.fromisoformat(offer.verifiedAt) > date.today()
                    or date.fromisoformat(offer.expires) < date.today()
                ):
                    fail(f"官方价无效或过期 {offer.source}")
            if len({o.source for o in offers}) != len(offers):
                fail("官方报价来源重复")
            if not Version(
                key, cat, row["name"], offers, siteAbsent=row.get("siteAbsent") is True
            ).quote(1)["priceFen"]:
                fail("官方价缺失或未确认官网无价")
        except (TypeError, ValueError, KeyError):
            fail("官方核价记录不完整或日期无效")
        evidence = row.get("evidence")
        for kind in ["photo", "recording", "level"] + (
            ["curve"] if cat == "switch" else []
        ):
            e = evidence.get(kind) if isinstance(evidence, dict) else None
            if (
                not isinstance(e, dict)
                or e.get("versionId") != key
                or e.get("configuration") != row.get("configuration")
                or e.get("verified") is not True
                or e.get("simulated", False) is not False
            ):
                fail(kind + " 缺失、错版或未核验")
                continue
            if kind == "level":
                db = e.get("dba")
                if (
                    type(db) not in (int, float)
                    or not 0 < db < math.inf
                    or not all(
                        filled(e.get(k)) for k in ("device", "distance", "environment")
                    )
                ):
                    fail("声级条件不全或 dBA 无效")
                continue
            try:
                local_file(root, e.get("file"), kind)
            except (ValueError, OSError, RuntimeError):
                fail(kind + " 本地文件缺失、为空、越界或格式不支持")
            if kind == "recording" and e.get("playbackPassed") is not True:
                fail("未通过站内实播")
    for key in sorted(expected.keys() | actual.keys()):
        if expected[key] != 1:
            errors.append(f"{key} 不在冻结清单内或冻结编号重复")
        if actual[key] != 1:
            errors.append(f"{key} 缺失或编号重复")
    if categories != CATEGORIES.keys():
        errors.append("首发品类不完整")
    return errors


def check_cards(cards, revoked):
    if not isinstance(cards, list) or not cards:
        return ["知识库必须是非空数组"]
    errors = []
    seen = set()
    for i, c in enumerate(cards):
        if not isinstance(c, dict):
            errors.append(f"知识第 {i + 1} 项不是对象")
            continue
        source, passage = c.get("sourceId"), c.get("passageId")
        prefix = f"知识第 {i + 1} 项 {source}/{passage} "
        for field in ("sourceId", "passageId", "title", "summary"):
            if not (identifier if field in ("sourceId", "passageId") else filled)(
                c.get(field)
            ):
                errors.append(prefix + field + " 缺失")
        for field in ("keywords", "claimIds"):
            if not strings(c.get(field)):
                errors.append(prefix + field + " 缺失")
        if strings(c.get("claimIds")) and not all(map(identifier, c["claimIds"])):
            errors.append(prefix + "claimIds 无效")
        if c.get("category") not in CATEGORIES.values():
            errors.append(prefix + "category 无效")
        if c.get("status") != "published" or c.get("simulated", False) is not False:
            errors.append(prefix + "status 未审核或样本")
        if c.get("revoked") is not False or (filled(source) and source in revoked):
            errors.append(prefix + "revoked 已撤销或未确认")
        if filled(source) and filled(passage):
            if (source, passage) in seen:
                errors.append(prefix + "出处重复")
            seen.add((source, passage))
        if "expires" in c:
            try:
                expires = date.fromisoformat(c["expires"])
                if expires < date.today() or expires.isoformat() != c["expires"]:
                    raise ValueError
            except (ValueError, TypeError):
                errors.append(prefix + "expires 无效或过期")
    return errors


def fields(row, base, stage, revision):
    cat = row["category"]
    data = {
        k: row[k]
        for k in (
            "name",
            "simulated",
            "configuration",
            "siteAbsent",
            "color",
            "colorFamily",
            *SPEC[cat],
        )
        if k in row
    }
    evidence = row["evidence"]
    level = evidence["level"]
    data["dba"] = level["dba"]
    data["condition"] = " / ".join(
        json.dumps(level[k], ensure_ascii=False)
        for k in ("device", "distance", "environment", "configuration")
    )
    for kind in ["photo", "recording"] + (["curve"] if cat == "switch" else []):
        src = local_file(base, evidence[kind]["file"], kind)
        name = store.digest(src) + src.suffix.lower()
        dest = stage / "media" / name
        shutil.copyfile(src, dest)
        if not dest.stat().st_size or store.digest(dest) != name.split(".")[0]:
            raise ValueError(f"{row['versionId']} {kind} 构建中发生变化")
        data[kind] = f"/api/v1/media/{revision}/{name}"
    return data


def _write_snapshot(rows, cards, base, root, revision):
    target = store.directory(root, revision)
    if target.exists():
        raise ValueError("修订已存在，禁止覆盖")
    with tempfile.TemporaryDirectory(dir=root) as work:
        stage = Path(work) / "snapshot"
        (stage / "media").mkdir(parents=True)
        path = stage / "catalog.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                create table snapshot(revision text primary key);
                create table versions(id text primary key,category text,data text);
                create table offers(version text references versions(id),data text);
                create index offer_version on offers(version);
                create table passages(data text);
            """)
            db.execute("insert into snapshot values(?)", (revision,))
            for row in rows:
                data = fields(row, base, stage, revision)
                key = row["versionId"]
                db.execute(
                    "insert into versions values(?,?,?)",
                    (key, row["category"], json.dumps(data)),
                )
                db.executemany(
                    "insert into offers values(?,?)",
                    [(key, json.dumps(o)) for o in row["offers"]],
                )
            db.executemany(
                "insert into passages values(?)", [(json.dumps(c),) for c in cards]
            )
        store.read_db(path)
        report = dict(
            revision=revision,
            versions=[r["versionId"] for r in rows],
            categories=Counter(r["category"] for r in rows),
            passages=len(cards),
            sha256=store.digest(path),
            checkedAt=date.today().isoformat(),
        )
        (stage / "report.json").write_text(json.dumps(report), encoding="utf8")
        for file in [path, *list((stage / "media").iterdir())]:
            file.chmod(0o444)
        stage.rename(target)
    print(json.dumps(report, ensure_ascii=False))


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic(path, data):
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        temp = Path(work) / "new.json"
        with temp.open("w", encoding="utf8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(path)


@contextmanager
def maintenance(root):
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".maintenance"
    lock.mkdir()
    try:
        yield
    finally:
        lock.rmdir()


def switch(root, revision=None):
    pointer = root / "current.json"
    state = read(pointer) if pointer.exists() else {}
    target = revision or state.get("previous")
    if not target or target == state.get("current"):
        raise ValueError("没有可切换的不同修订")
    _, versions, cards = store.published(root, target)
    errors = check_cards(cards, store.revoked_sources(root)) if revision else []
    errors.extend(
        f"{v.versionId} 官方价失效" for v in versions if not v.quote(1)["priceFen"]
    )
    if errors:
        raise ValueError("\n".join(errors))
    atomic(pointer, dict(current=target, previous=state.get("current")))
    print("当前指针", target, "重启服务生效")


def main(argv):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("check", "build", "switch", "rollback", "revoke"):
        sub = commands.add_parser(action)
        if action in ("check", "build"):
            sub.add_argument("frozen", type=Path)
            sub.add_argument("evidence", type=Path)
            sub.add_argument(
                "knowledge", type=Path, nargs="?" if action == "check" else None
            )
        if action != "check":
            sub.add_argument("root", type=Path)
        if action in ("build", "switch"):
            sub.add_argument("revision")
        if action == "revoke":
            sub.add_argument("source")
    if argv and argv[0] not in commands.choices and not argv[0].startswith("-"):
        argv = ["check", *argv]
    args = parser.parse_args(argv)
    if args.action in ("check", "build"):
        rows = read(args.evidence)
        base = args.evidence.resolve().parent
        errors = check(read(args.frozen), rows, base)
        cards = read(args.knowledge) if args.knowledge else None
        if args.knowledge:
            root = (
                args.root.resolve() if args.action == "build" else store.release_root()
            )
            errors += check_cards(cards, store.revoked_sources(root))
        if errors:
            raise ValueError("\n".join(errors))
        if args.action == "check":
            print("结构检查通过，仍需人工核验、真人验收及发布授权。")
            return
    root = args.root.resolve()
    with maintenance(root):
        if args.action == "build":
            errors = check_cards(cards, store.revoked_sources(root))
            if errors:
                raise ValueError("\n".join(errors))
            _write_snapshot(rows, cards, base, root, args.revision)
        elif args.action == "revoke":
            if not identifier(args.source):
                raise ValueError("缺少 sourceId")
            atomic(
                root / "revoked.json",
                sorted(store.revoked_sources(root) | {args.source}),
            )
        else:
            switch(root, getattr(args, "revision", None))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        sys.exit(f"暂缓整站发布\n{exc}")

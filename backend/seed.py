"""只构建本机联调快照，绝不作为首发数据。"""

import argparse
import hashlib
import json
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

from backend.infrastructure.store import LOCAL, ROOT


def seed(knowledge=None):
    source = subprocess.check_output(
        [
            "node",
            "-e",
            "process.stdout.write(JSON.stringify(require('./public/catalog')))",
        ],
        cwd=ROOT,
    )
    rows = json.loads(source)
    if knowledge is None:
        cards = json.loads((ROOT / "backend/sample_cards.json").read_text(encoding="utf8"))
    else:
        from backend.knowledge_build import validate

        cards = validate(json.loads(Path(knowledge).read_text("utf8")))
    assert len(rows) == 1000
    for n, row in enumerate(rows):
        row["category"] = "keyboard"
        row["priceFen"] = row.pop("price") * 100
        if row["quiet"] is not None:
            row.update(
                dba=(34 if row["quiet"] else 43) + n % 6,
                condition="模拟 A · 同设备 / 30 cm / 25 dBA 背景 / 标准台架",
            )
    for n, (name, material, color, hexcode) in enumerate(
        [
            ("云海", "PBT", "蓝色", "#8faacb"),
            ("松露", "ABS", "绿色", "#88af9c"),
            ("杏花", "PBT", "粉色", "#dfa9b1"),
        ]
    ):
        rows.append(
            dict(
                id=f"C0{n + 1}",
                category="keycap",
                name=name + " · 104 键套装",
                material=material,
                colorFamily=color,
                color=hexcode,
                priceFen=[10900, 8900, 15900][n],
            )
        )
    for n, (name, size, price) in enumerate(
        [("砂糖线性轴", 10, 3000), ("云雾静音轴", 35, 7000), ("海盐段落轴", 45, 9000)]
    ):
        rows.append(
            dict(
                id=f"S0{n + 1}",
                name=name,
                category="switch",
                packSize=size,
                priceFen=price,
                switchName=name,
                quiet=n == 1,
                color=["#ddb998", "#a1c5be", "#849db9"][n],
            )
        )
    LOCAL.mkdir(exist_ok=True)
    path = LOCAL / "build.db"
    revision = (
        "sample-" + hashlib.sha256(json.dumps([rows, cards]).encode()).hexdigest()[:12]
    )
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        drop table if exists snapshot;drop table if exists versions;drop table if exists offers;drop table if exists passages;
        create table snapshot(revision text primary key);
        create table versions(id text primary key,category text,data text);
        create table offers(version text primary key references versions(id),data text);
        create table passages(id text primary key,data text);
        """)
        db.execute("insert into snapshot values(?)", (revision,))
        for row in rows:
            key, cat, p = row.pop("id"), row.pop("category"), row.pop("priceFen")
            db.execute(
                "insert into versions values(?,?,?)", (key, cat, json.dumps(row))
            )
            db.execute(
                "insert into offers values(?,?)",
                (
                    key,
                    json.dumps(
                        dict(source="website", priceFen=p, verifiedAt="2026-12-24")
                    ),
                ),
            )
        for card in cards:
            if knowledge is None:
                card.update(
                    sourceId="sample-" + card["id"],
                    passageId=card["id"],
                    claimIds=[card["id"]],
                    status="sample",
                    revoked=False,
                )
                key = card["id"]
            else:
                key = json.dumps([card["sourceId"], card["passageId"]])
            db.execute(
                "insert into passages values(?,?)", (key, json.dumps(card))
            )
    path.replace(LOCAL / "sample.db")
    print(revision, len(rows), len(cards))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--knowledge", type=Path)
    seed(parser.parse_args(argv).knowledge)


if __name__ == "__main__":
    main()

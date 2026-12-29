"""离线审计 V3 筛选索引，向标准输出写入 JSON。

python -m backend.tools.audit_v3_indexes catalog_v3.db
python -m backend.tools.audit_v3_indexes catalog_v3.db --copy-to build.db --iterations 50

源库只读。前后两组计时都在同一个内存副本上进行，仅反映筛选 SQL 的热缓存耗时。
通过计划检查后才可导出新构建库，发布前须重新生成快照摘要。
"""

import argparse
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter_ns


@dataclass(frozen=True)
class Probe:
    index: str
    table: str
    columns: tuple[str, ...]
    sql: str
    params: tuple


PROBES = (
    Probe(
        "versions_category_price", "product_versions", ("category", "price_min_fen"),
        "SELECT price_min_fen FROM product_versions WHERE category=? AND price_min_fen<=?",
        ("keyboard", 50000),
    ),
    Probe(
        "attrs_key_str_version", "version_attributes",
        ("canonical_key", "value_norm_str", "version_id"),
        "SELECT version_id FROM version_attributes WHERE canonical_key=? AND value_norm_str=?",
        ("connectivity", "tri_mode"),
    ),
    Probe(
        "attrs_key_num_version", "version_attributes",
        ("canonical_key", "value_norm_num", "version_id"),
        "SELECT version_id FROM version_attributes WHERE canonical_key=? AND value_norm_num BETWEEN ? AND ?",
        ("layout_pct", 75, 87),
    ),
)


def _recommendations(db: sqlite3.Connection) -> list[str]:
    # 真实 V3 已有品类价格索引。按非局部索引的列前缀判断，兼容不同名称及额外覆盖列。
    statements = []
    for probe in PROBES:
        names = db.execute("SELECT name FROM pragma_index_list(?) WHERE partial=0", (probe.table,))
        for (name,) in names:
            info = db.execute("SELECT name FROM pragma_index_info(?) ORDER BY seqno", (name,))
            if tuple(row[0] for row in info)[:len(probe.columns)] == probe.columns:
                break
        else:
            columns = ", ".join(probe.columns)
            statements.append(f"CREATE INDEX {probe.index} ON {probe.table} ({columns})")
    return statements


def _benchmark(db: sqlite3.Connection, probe: Probe, iterations: int) -> dict:
    plan = [r[3] for r in db.execute("EXPLAIN QUERY PLAN " + probe.sql, probe.params)]
    # 不强制 INDEXED BY。只靠 canonical_key 缩小范围仍可能扫描该字段的全部值。
    indexed = not any(line.startswith("SCAN ") for line in plan) and any(
        line.startswith("SEARCH ") and " INDEX " in line
        and all(column in line.partition("(")[2] for column in probe.columns[:2])
        for line in plan
    )
    rows = len(db.execute(probe.sql, probe.params).fetchall())
    start = perf_counter_ns()
    for _ in range(iterations):
        db.execute(probe.sql, probe.params).fetchall()
    mean_ms = (perf_counter_ns() - start) / iterations / 1_000_000
    return {
        "sql": probe.sql, "params": list(probe.params), "plan": plan, "indexed": indexed,
        "rows": rows, "mean_ms": round(mean_ms, 6),
    }


def audit_v3_indexes(
    source: str | Path, *, copy_to: str | Path | None = None, iterations: int = 20
) -> dict:
    """默认仅模拟添加索引，显式指定 copy_to 时也拒绝覆盖任何已有文件。"""
    if iterations < 1:
        raise ValueError("迭代次数须为正数")
    uri = Path(source).resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(":memory:")) as db:
        with closing(sqlite3.connect(uri, uri=True)) as original:
            original.backup(db)
        recommendations = _recommendations(db)
        before = [_benchmark(db, probe, iterations) for probe in PROBES]
        for statement in recommendations:
            db.execute(statement)
        after = [_benchmark(db, probe, iterations) for probe in PROBES]
        ok = all(new["indexed"] and new["rows"] == old["rows"] for old, new in zip(before, after))
        output = None
        if ok and copy_to is not None:
            target = Path(copy_to).absolute()
            target.open("xb").close()
            with closing(sqlite3.connect(target)) as built:
                db.backup(built)
            output = str(target)
    return {
        "ok": ok, "iterations": iterations, "recommendations": recommendations,
        "before": before, "after": after, "copy": output,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path, help="只读 V3 台账")
    parser.add_argument("--copy-to", type=Path, help="可选的新构建库路径，禁止覆盖")
    parser.add_argument("--iterations", type=int, default=20, help="每条 SQL 的计时次数")
    args = parser.parse_args()
    try:
        report = audit_v3_indexes(args.source, copy_to=args.copy_to, iterations=args.iterations)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""SQLite 是调度依据。两个工作线程共享连接，事务与元数据发布共用一把锁。"""
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from threading import RLock

from .config import TYPES
from .matcher import normalize
from .schemas import Candidate, IssueRecord, RawMeta, RETRYABLE, archive_fields, now, public_title

_DDL = """
CREATE TABLE IF NOT EXISTS search_cache (
    platform TEXT, query TEXT, page INTEGER, results_json TEXT NOT NULL, updated_at TEXT,
    PRIMARY KEY(platform,query,page)
);
CREATE TABLE IF NOT EXISTS raw_assets (
    platform TEXT, source_id TEXT, video_type TEXT NOT NULL,
    fetch_status TEXT NOT NULL, asr_status TEXT NOT NULL, ocr_status TEXT NOT NULL,
    meta_json TEXT NOT NULL, collected_pass INTEGER NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY(platform,source_id)
);
CREATE TABLE IF NOT EXISTS asset_products (
    platform TEXT, source_id TEXT, product_id TEXT NOT NULL,
    PRIMARY KEY(platform,source_id,product_id),
    FOREIGN KEY(platform,source_id) REFERENCES raw_assets(platform,source_id)
);
CREATE INDEX IF NOT EXISTS by_product ON asset_products(product_id);
CREATE TABLE IF NOT EXISTS issues (
    id INTEGER PRIMARY KEY, product_id TEXT NOT NULL, code TEXT NOT NULL,
    retryable INTEGER NOT NULL, issue_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT, stage TEXT,
    product_ids TEXT, passes_completed INTEGER DEFAULT 0
);
"""


def atomic_write(path: Path, text: str):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def atomic_json(path, data):
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


class IntakeState:
    def __init__(self, config):
        self.config = config
        self.lock = RLock()
        config.index_dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(config.index_dir / "intake.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(_DDL)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    @contextmanager
    def transaction(self):
        with self.lock, self.db:
            yield self.db

    def rows(self, sql, params=()):
        with self.lock:
            return self.db.execute(sql, params).fetchall()

    def start_run(self, stage, ids):
        with self.transaction() as db:
            return db.execute("INSERT INTO runs(started_at, stage, product_ids) VALUES(?,?,?)",
                              (now(), stage, json.dumps(ids))).lastrowid

    def finish_run(self, run_id, passes):
        with self.transaction() as db:
            db.execute("UPDATE runs SET finished_at=?,passes_completed=? WHERE id=?",
                       (now(), passes, run_id))

    def cache(self, platform, query, candidates, page=1):
        # 带签名的直链只在当次抓取中使用，重搜可取得新凭证。
        data = [dict(archive_fields(c.to_dict()), stream_url="", xsec_token="")
                for c in candidates]
        with self.transaction() as db:
            db.execute("INSERT OR REPLACE INTO search_cache VALUES(?,?,?,?,?)",
                       (platform, query, page, json.dumps(data, ensure_ascii=False), now()))

    def cached(self, platform, query, page=1):
        row = self.rows("SELECT results_json FROM search_cache WHERE platform=? AND query=? AND page=?",
                        (platform, query, page))
        if row:
            return [Candidate.from_dict(v) for v in json.loads(row[0][0])]
        return None

    def record(self, issue: IssueRecord):
        with self.transaction() as db:
            db.execute("INSERT INTO issues(product_id,code,retryable,issue_json) VALUES(?,?,?,?)",
                       (issue.product_id, issue.code, issue.code in RETRYABLE, issue.to_json()))

    def issues(self, retryable=False):
        clause = " WHERE retryable=1" if retryable else ""
        return [IssueRecord.from_json(row[0]) for row in
                self.rows("SELECT issue_json FROM issues" + clause + " ORDER BY id")]

    def asset(self, key):
        rows = self.rows("SELECT * FROM raw_assets WHERE platform=? AND source_id=?", key)
        return rows[0] if rows else None

    def fetched(self, key):
        row = self.asset(key)
        return bool(row and row["fetch_status"] == "done")

    def _product_assets(self, pid):
        for row in self.rows("""SELECT meta_json FROM raw_assets JOIN asset_products USING(platform,source_id)
                WHERE product_id=? AND fetch_status='done'""", (pid,)):
            yield json.loads(row[0])

    def has_title(self, pid, title):
        title = normalize(public_title(title))
        return any(normalize(meta["title"]) == title for meta in self._product_assets(pid))

    def typing_switches(self, pid):
        return {name for meta in self._product_assets(pid) if meta["video_type"] == "typing"
                for name in meta.get("switch_hints", [])}

    def transcribed(self, key):
        row = self.asset(key)
        return bool(row and row["asr_status"] == "done")

    def verified(self, key):
        row = self.asset(key)
        return bool(row and row["fetch_status"] == "done"
                    and RawMeta.from_json(row["meta_json"]).audio.verified_decodable)

    def _publish(self, db, meta):
        directory = self.config.asset_dir(*meta.key)
        atomic_json(directory / "meta.json", meta.to_dict())
        db.execute("UPDATE raw_assets SET meta_json=?,updated_at=? WHERE platform=? AND source_id=?",
                   (meta.to_json(), now(), *meta.key))

    def add(self, meta: RawMeta):
        with self.transaction() as db:
            db.execute("""INSERT INTO raw_assets VALUES(?,?,?,'done','pending','pending',?,?,?)""",
                       (*meta.key, meta.video_type, meta.to_json(), meta.collected_pass, now()))
            db.executemany("INSERT INTO asset_products VALUES(?,?,?)",
                           [(*meta.key, pid) for pid in meta.product_ids])
            self._publish(db, meta)

    def link(self, key, product_id):
        with self.transaction() as db:
            meta = RawMeta.from_json(self.asset(key)["meta_json"])
            if product_id in meta.product_ids or self.has_title(product_id, meta.title):
                return False
            if not meta.is_compilation:
                raise ValueError("单品素材不可跨款关联")
            db.execute("INSERT INTO asset_products VALUES(?,?,?)", (*key, product_id))
            meta.product_ids = sorted([*meta.product_ids, product_id])
            db.execute("""UPDATE raw_assets SET ocr_status='pending'
                          WHERE platform=? AND source_id=? AND ocr_status='skipped'""", key)
            self._publish(db, meta)
            return True

    def mark_status(self, key, *, asr=None, ocr=None):
        # 错误处理不能依赖可能已经损坏的 meta_json。
        with self.transaction() as db:
            db.execute("""UPDATE raw_assets SET asr_status=coalesce(?,asr_status),
                       ocr_status=coalesce(?,ocr_status), updated_at=? WHERE platform=? AND source_id=?""",
                       (asr, ocr, now(), *key))

    def update(self, key, *, asr=None, ocr=None, subtitle=None, ocr_file=None):
        # GPU 耗时期间 Fetch 可能已追加其他商品，始终在锁内重读最新关联。
        with self.transaction() as db:
            row = self.asset(key)
            meta = RawMeta.from_json(row["meta_json"])
            if subtitle:
                meta.subtitle = subtitle
            if ocr_file:
                meta.ocr_file = ocr_file
            meta = RawMeta.from_dict(meta.to_dict())
            db.execute("UPDATE raw_assets SET asr_status=?,ocr_status=? WHERE platform=? AND source_id=?",
                       (asr or row["asr_status"], ocr or row["ocr_status"], *key))
            self._publish(db, meta)

    def assets(self):
        return self.rows("SELECT * FROM raw_assets ORDER BY platform,source_id")

    def pending(self, ids, *, video=False):
        if not ids:
            return []
        params = ",".join("?" for _ in ids)
        clause = "ocr_status='needs_video'" if video else "(asr_status!='done' OR ocr_status='pending')"
        result = self.rows(f"""SELECT DISTINCT platform,source_id FROM raw_assets
            JOIN asset_products USING(platform,source_id) WHERE product_id IN ({params})
            AND fetch_status='done' AND {clause}""", tuple(ids))
        # 本地 GPU 可消费全库，补画面要遵循本次联网平台选择。
        return [tuple(row) for row in result if not video or row[0] in self.config.platforms]

    def counts(self, pid, *, complete=False):
        clause = " AND asr_status='done'" if complete else ""
        rows = self.rows("""SELECT video_type FROM raw_assets JOIN asset_products USING(platform,source_id)
            WHERE product_id=? AND fetch_status='done'""" + clause, (pid,))
        return Counter(r[0] for r in rows)

    def deficits(self, pid, *, complete=False):
        counts = self.counts(pid, complete=complete)
        capacity = max(0, self.config.max_per_product - counts.total())
        return {k: min(capacity, max(0, self.config.target(k) - counts[k])) for k in TYPES}

    def under_quota(self, products, *, complete=False):
        return [p for p in products if any(self.deficits(p.product_id, complete=complete).values())]

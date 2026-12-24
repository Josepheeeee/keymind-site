import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from backend.domain.catalog import OfficialOffer, Version

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / ".local"


def release_root():
    value = os.getenv("KEYMIND_SNAPSHOT_DIR")
    return Path(value).resolve() if value else None


def revoked_sources(root):
    sources = set()
    for base in {LOCAL, root} - {None}:
        path = base / "revoked.json"
        if path.exists():
            ids = json.loads(path.read_text(encoding="utf8"))
            if not isinstance(ids, list) or any(not isinstance(k, str) for k in ids):
                raise ValueError("撤销清单无效")
            sources.update(ids)
    return sources


def directory(root, revision):
    if (
        not isinstance(revision, str)
        or not re.fullmatch("[a-z0-9][a-z0-9_-]{0,63}", revision)
        or revision.startswith("sample")
    ):
        raise ValueError("正式修订号无效")
    path = root / revision
    if path.resolve() != path:
        raise ValueError("修订目录不可重定向")
    return path


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def media_file(folder, name):
    if not re.fullmatch(
        r"[a-f0-9]{64}\.(png|jpg|jpeg|webp|wav|mp3|ogg|m4a|flac)", name
    ):
        raise ValueError("媒体名称无效")
    path = folder / "media" / name
    if path.resolve() != path or not path.is_file():
        raise ValueError("媒体路径无效")
    return path


def published(root, revision):
    folder = directory(root, revision)
    report = json.loads((folder / "report.json").read_text(encoding="utf8"))
    path = folder / "catalog.db"
    if path.resolve() != path or report["sha256"] != digest(path):
        raise ValueError("快照校验失败")
    rev, versions, cards = read_db(path)
    if (
        rev != revision
        or report["revision"] != rev
        or not versions
        or not cards
        or any(v.simulated is not False for v in versions)
        or any(c["status"] != "published" or c["revoked"] is not False for c in cards)
    ):
        raise ValueError("非正式快照")
    prefix = f"/api/v1/media/{rev}/"
    for v in versions:
        for url in [v.photo, v.recording] + (
            [v.curve] if v.category == "switch" else []
        ):
            name = url.removeprefix(prefix)
            if (
                url != prefix + name
                or digest(media_file(folder, name)) != name.split(".")[0]
            ):
                raise ValueError(f"{v.versionId} 媒体校验失败")
    revoked = revoked_sources(root)
    for card in cards:
        if card["sourceId"] in revoked:
            card["revoked"] = True
    return rev, versions, cards


def snapshot():
    root = release_root()
    if root is None:
        return read_db(LOCAL / "sample.db")
    pointer = json.loads((root / "current.json").read_text(encoding="utf8"))
    return published(root, pointer["current"])


def read_db(path):
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db:
        (revision,) = db.execute("select revision from snapshot").fetchone()
        versions = []
        for key, category, data in db.execute(
            "select id, category, data from versions order by rowid"
        ):
            fields = json.loads(data)
            offers = tuple(
                OfficialOffer(**json.loads(row[0]))
                for row in db.execute("select data from offers where version=?", (key,))
            )
            versions.append(Version(key, category, offers=offers, **fields))
        cards = [json.loads(row[0]) for row in db.execute("select data from passages")]
    return revision, versions, cards


def feedback(submissionId, versionId, kind, detail):
    with sqlite3.connect(LOCAL / "feedback.db") as db:
        db.execute(
            "create table if not exists pending(id text primary key,version text,kind text,detail text)"
        )
        db.execute(
            "insert or ignore into pending values(?,?,?,?)",
            (submissionId, versionId, kind, detail),
        )
        if db.execute(
            "select version,kind,detail from pending where id=?", (submissionId,)
        ).fetchone() != (versionId, kind, detail):
            raise ValueError("工单编号冲突")
    return {"submissionId": submissionId, "status": "pending"}

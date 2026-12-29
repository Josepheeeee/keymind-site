"""顺序写入单个 JSONL 快照，崩溃时只能看到上一版或完整的新版本。"""

import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from .preflight import encoded


def digest(obj):
    return hashlib.sha256(encoded(obj)).hexdigest()


def atomic_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(dir=path.parent, delete=False)
    tmp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def single_writer(path):
    """锁由操作系统在进程退出时释放，避免两个续跑进程重复消费。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class Journal:
    def __init__(self, path, run_hash, order, resume):
        self.path = path
        self.run_hash = run_hash
        self.rows = []
        self._snapshot = b""
        if not path.exists():
            if resume:
                raise ValueError("未找到可续跑的检查点")
            return
        if not resume:
            raise ValueError("已有检查点，请用 --resume 或新输出目录")
        self._snapshot = path.read_bytes()
        if not self._snapshot.endswith(b"\n"):
            raise ValueError("检查点为空或被截断，拒绝重新计费")
        for index, line in enumerate(self._snapshot.splitlines()):
            row = json.loads(line)
            if not isinstance(row, dict) or row.pop("checksum", None) != digest(row):
                raise ValueError("检查点记录损坏")
            if (row["runHash"] != run_hash or index >= len(order)
                    or row["id"] != order[index]["id"]):
                raise ValueError("检查点与当前评测不匹配")
            self.rows.append(row)

    def append(self, row):
        row = dict(row, runHash=self.run_hash)
        data = self._snapshot + encoded(dict(row, checksum=digest(row))) + b"\n"
        atomic_write(self.path, data)
        self._snapshot = data
        self.rows.append(row)

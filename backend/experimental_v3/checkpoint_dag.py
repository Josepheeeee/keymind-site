"""V3 离线批处理台账。每个批次独立使用一个 SQLite 文件。

先用 register 为每个版本登记完整 DAG，再逐阶段 claim，事务外生成制品并
complete 或 fail。执行器重启且旧进程已停止后，显式调用 recover_interrupted。
制品写入应可幂等重放，文件写入与 SQLite 提交之间可能发生进程退出。
"""

import json
import math
import sqlite3
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from graphlib import TopologicalSorter
from pathlib import Path
from uuid import uuid4

from backend.domain.ports import Clock


@dataclass(frozen=True)
class Attempt:
    task_key: str
    stage: str
    input_hash: str
    attempts: int
    claim_id: str


def _require_text(*values: str) -> None:
    if not all(isinstance(v, str) and v.strip() for v in values):
        raise ValueError("任务、阶段、摘要与错误码必须是非空文本")


class CheckpointDAG:
    def __init__(self, path: str | Path, *, max_attempts: int = 3,
                 base_delay_s: float = 1.0, clock: Clock = time.time):
        if type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("最大尝试次数必须为正整数")
        if (type(base_delay_s) not in (int, float)
                or not math.isfinite(base_delay_s) or base_delay_s <= 0):
            raise ValueError("初始退避时间必须为正的有限秒数")
        self.max_attempts = max_attempts
        self.base_delay_s = base_delay_s
        self.clock = clock
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS checkpoints (
                task_key TEXT NOT NULL, stage TEXT NOT NULL, input_hash TEXT NOT NULL,
                dependencies TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK(status IN ('pending','running','retry','done','dead_letter')),
                attempts INTEGER NOT NULL DEFAULT 0,
                next_retry_at REAL, artifact_sha TEXT, error_code TEXT, claim_id TEXT,
                PRIMARY KEY(task_key, stage)
            )
        """)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self) -> None:
        self._db.close()

    def _rows(self, task_key: str) -> dict[str, sqlite3.Row]:
        rows = self._db.execute("SELECT * FROM checkpoints WHERE task_key=?", (task_key,))
        return {row["stage"]: row for row in rows}

    def register(self, task_key: str, inputs: Mapping[str, str], *,
                 dependencies: Mapping[str, Iterable[str]] | None = None) -> None:
        """按拓扑序重置输入或依赖有变的节点及其下游，保留其他阶段的进度。"""
        _require_text(task_key, *inputs, *inputs.values())
        dependencies = dependencies or {}
        if not inputs or dependencies.keys() - inputs.keys():
            raise ValueError("任务为空或指定了不存在的阶段")
        graph = {}
        for stage in inputs:
            parents = dependencies.get(stage, ())
            if isinstance(parents, str):
                raise ValueError("依赖必须是阶段名集合")
            unique_parents = set(parents)
            if unique_parents - inputs.keys():
                raise ValueError("依赖阶段未登记")
            graph[stage] = sorted(unique_parents)
        order = tuple(TopologicalSorter(graph).static_order())
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            old = self._rows(task_key)
            if old.keys() - inputs.keys():
                raise ValueError("不能在同一批次移除已登记阶段")
            changed = set()
            for stage in order:
                parents = json.dumps(graph[stage])
                row = old.get(stage)
                if (row and row["input_hash"] == inputs[stage] and row["dependencies"] == parents
                        and changed.isdisjoint(graph[stage])):
                    continue
                if row and row["status"] == "running":
                    raise RuntimeError("运行期间不能替换输入或上游阶段")
                changed.add(stage)
                self._db.execute("""
                    INSERT OR REPLACE INTO checkpoints(task_key, stage, input_hash, dependencies)
                    VALUES (?, ?, ?, ?)
                """, (task_key, stage, inputs[stage], parents))

    def claim(self, task_key: str, stage: str) -> Attempt | None:
        """仅领取就绪阶段。未到重试时间、上游未完成、已领取或终态时返回 None。"""
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            rows = self._rows(task_key)
            row = rows[stage]
            if row["status"] not in ("pending", "retry"):
                return None
            if row["next_retry_at"] is not None and self.clock() < row["next_retry_at"]:
                return None
            if any(rows[p]["status"] != "done" for p in json.loads(row["dependencies"])):
                return None
            claim_id = uuid4().hex
            self._db.execute("""
                UPDATE checkpoints
                SET status='running', attempts=attempts+1, next_retry_at=NULL, claim_id=?
                WHERE task_key=? AND stage=?
            """, (claim_id, task_key, stage))
            return Attempt(task_key, stage, row["input_hash"], row["attempts"] + 1, claim_id)

    def _finish(self, attempt: Attempt, *, artifact_sha: str | None = None,
                error_code: str | None = None) -> None:
        status, retry_at = "done", None
        if error_code is not None:
            status = "dead_letter"
            if attempt.attempts < self.max_attempts:
                status = "retry"
                retry_at = self.clock() + self.base_delay_s * 2 ** (attempt.attempts - 1)
        # 领取凭证阻止旧执行器在恢复后覆盖新一轮制品，即使输入曾改回旧值。
        changed = self._db.execute("""
            UPDATE checkpoints
            SET status=?, next_retry_at=?, artifact_sha=?, error_code=?, claim_id=NULL
            WHERE task_key=? AND stage=? AND input_hash=? AND attempts=?
              AND status='running' AND claim_id=?
        """, (status, retry_at, artifact_sha, error_code, attempt.task_key, attempt.stage,
              attempt.input_hash, attempt.attempts, attempt.claim_id))
        if changed.rowcount != 1:
            raise RuntimeError("领取凭证无效或阶段已结束")

    def complete(self, attempt: Attempt, artifact_sha: str) -> None:
        _require_text(artifact_sha)
        with self._db:
            self._finish(attempt, artifact_sha=artifact_sha)

    def fail(self, attempt: Attempt, error_code: str) -> None:
        _require_text(error_code)
        with self._db:
            self._finish(attempt, error_code=error_code)

    def recover_interrupted(self) -> int:
        """旧执行器全部停止后调用。已领取的中断任务也消耗一次尝试。"""
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            running = self._db.execute("""
                SELECT task_key, stage, input_hash, attempts, claim_id
                FROM checkpoints WHERE status='running' ORDER BY task_key, stage
            """).fetchall()
            for row in running:
                self._finish(Attempt(**row), error_code="interrupted")
            return len(running)

    def export_run_manifest(self) -> dict:
        """只报告已登记批次的完整性，V09 仍需与冻结清单核对并验证制品内容。"""
        rows = self._db.execute("""
            SELECT task_key, stage, input_hash, dependencies, status, attempts,
                   next_retry_at, artifact_sha, error_code
            FROM checkpoints ORDER BY task_key, stage
        """)
        stages = [dict(row, dependencies=json.loads(row["dependencies"])) for row in rows]
        return {"allDone": bool(stages) and all(s["status"] == "done" for s in stages),
                "stages": stages}
